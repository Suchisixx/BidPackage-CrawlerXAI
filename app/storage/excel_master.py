import json
import logging
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.models.tender import RunHistoryEntry, RunSummary, ScoreBreakdown, TenderMasterRecord
from app.validator.deadline import evaluate_deadline, parse_iso_vn
from app.validator.dedup import merge_two_records

logger = logging.getLogger(__name__)

# 8 cột hiển thị chính + 2 cột ẩn (Fingerprint, MetaJSON) ở cuối để reload/dedup
TENDER_HEADERS = [
    "STT",                      # A (1)
    "Tên dự án",                # B (2)
    "Nhà thầu",                 # C (3)
    "Thời gian đăng",           # D (4)
    "Thời hạn nộp hồ sơ thầu",  # E (5) - Excel DateTime
    "Link chi tiết bài đăng",   # F (6)
    "Trạng thái",               # G (7) - Công thức Excel NOW(): "Cũ" / "Mới"
    "Thời gian quét",           # H (8) - Chỉ tính ngày (yyyy-mm-dd)
    "Fingerprint",              # I (9) - Ẩn
    "MetaJSON",                 # J (10) - Ẩn
]

RUN_LOG_HEADERS = [
    "Bắt đầu",
    "Kết thúc",
    "Số nguồn quét",
    "Bài viết thu được",
    "Đạt Pre-filter",
    "AI/Rule xử lý",
    "Gói mới",
    "Gói trùng đã gộp",
    "Lỗi",
]


def _to_naive_vn_dt(iso_str: Optional[str]) -> Optional[datetime]:
    dt = parse_iso_vn(iso_str)
    if dt is None:
        return None
    return dt.replace(tzinfo=None)


def get_simple_status(closing_date: Optional[str]) -> str:
    """Trả về 'Cũ' nếu thời hạn nộp thầu < thời gian hiện tại, ngược lại 'Mới'."""
    _, dl_status = evaluate_deadline(closing_date)
    return "Cũ" if dl_status == "Hết hạn" else "Mới"


class ExcelMasterStorage:
    """Quản lý đọc/ghi an toàn (Atomic Write + Backup) cho ETC_Tender_Master.xlsx."""

    def __init__(self, master_path: Path | str) -> None:
        self.master_path = Path(master_path)
        self.backup_dir = self.master_path.parent / "backups"
        self.history_path = self.master_path.parent / "run_history.json"
        self.temp_path = self.master_path.with_name(
            f"{self.master_path.stem}_temp{self.master_path.suffix}"
        )

    def load_run_history(self) -> list[RunHistoryEntry]:
        """Đọc danh sách các phiên quét (mới nhất lên đầu)."""
        if not self.history_path.exists():
            return []
        try:
            with open(self.history_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            entries = [RunHistoryEntry.model_validate(item) for item in raw]
            return list(reversed(entries))
        except Exception as exc:
            logger.warning("Không đọc được run_history.json: %s", exc)
            return []

    def _append_run_history(self, entry: RunHistoryEntry) -> None:
        self.master_path.parent.mkdir(parents=True, exist_ok=True)
        existing: list[dict] = []
        if self.history_path.exists():
            try:
                with open(self.history_path, "r", encoding="utf-8") as f:
                    existing = json.load(f)
            except Exception:
                existing = []
        existing.append(entry.model_dump())
        tmp_hist = self.history_path.with_suffix(".tmp")
        with open(tmp_hist, "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)
        os.replace(tmp_hist, self.history_path)

    def get_records_for_run(self, run_id: str) -> list[TenderMasterRecord]:
        """Lấy đúng danh sách gói thầu thuộc một phiên quét cụ thể."""
        all_records = self.load_existing_records()
        if run_id == "ALL":
            return all_records
        if run_id == "LEGACY":
            history = self.load_run_history()
            known_fps = {fp for h in history for fp in h.record_fingerprints}
            return [r for r in all_records if r.fingerprint_hash not in known_fps]

        history = self.load_run_history()
        target_entry = next((h for h in history if h.run_id == run_id), None)
        if not target_entry:
            return [r for r in all_records if r.run_id == run_id]
        fp_set = set(target_entry.record_fingerprints)
        return [
            r for r in all_records if r.fingerprint_hash in fp_set or r.run_id == run_id
        ]

    def get_known_keys(self) -> tuple[set[str], dict[str, str]]:
        """Trả về tập URL đã lưu và dict {notify_no: notify_version} để chạy gia tăng."""
        records = self.load_existing_records()
        known_urls: set[str] = set()
        known_notify_versions: dict[str, str] = {}
        for r in records:
            if r.source_url:
                known_urls.add(r.source_url.strip())
            for u in r.additional_urls:
                if u:
                    known_urls.add(u.strip())
            if r.notify_no:
                known_notify_versions[r.notify_no.strip().upper()] = str(
                    r.notify_version or "00"
                )
        return known_urls, known_notify_versions

    def load_existing_records(self) -> list[TenderMasterRecord]:
        """Đọc các bản ghi hiện có và cập nhật lại trạng thái theo thời điểm hiện tại."""
        if not self.master_path.exists():
            return []

        wb = load_workbook(self.master_path, data_only=False)
        if "Tenders" not in wb.sheetnames:
            return []

        ws = wb["Tenders"]
        records: list[TenderMasterRecord] = []
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row:
                continue

            # Hỗ trợ đọc cấu trúc 8+2 cột mới (index 9), 7+2 cột (index 8), hoặc cấu trúc cũ (index 25)
            meta_raw = None
            if len(row) >= 10 and row[9] and str(row[9]).startswith("{"):
                meta_raw = row[9]
            elif len(row) >= 9 and row[8] and str(row[8]).startswith("{"):
                meta_raw = row[8]
            elif len(row) >= 26 and row[25] and str(row[25]).startswith("{"):
                meta_raw = row[25]

            if meta_raw:
                try:
                    rec = TenderMasterRecord.model_validate_json(str(meta_raw))
                    days_rem, dl_status = evaluate_deadline(rec.closing_date)
                    rec.days_remaining = days_rem
                    rec.deadline_status = dl_status
                    records.append(rec)
                    continue
                except Exception as exc:
                    logger.warning("Không parse được MetaJSON: %s", exc)

            # Fallback đọc trực tiếp từ 7 cột hiển thị nếu không có MetaJSON
            if len(row) >= 7 and row[1]:
                closing_val = row[4]
                closing_iso = (
                    closing_val.strftime("%Y-%m-%dT%H:%M:%S")
                    if isinstance(closing_val, datetime)
                    else (str(closing_val) if closing_val else None)
                )
                days_rem, dl_status = evaluate_deadline(closing_iso)
                fp = str(row[7] or row[1]) if len(row) > 7 else str(row[1])
                records.append(
                    TenderMasterRecord(
                        fingerprint_hash=fp,
                        source_id="LEGACY",
                        source_name=str(row[2] or ""),
                        source_priority=1,
                        region="Miền Nam",
                        tender_name=str(row[1] or ""),
                        investor=str(row[2] or "") or None,
                        published_date=str(row[3] or "") or None,
                        closing_date=closing_iso,
                        days_remaining=days_rem,
                        deadline_status=dl_status,
                        source_url=str(row[5] or ""),
                        score_breakdown=ScoreBreakdown(),
                    )
                )
        return records

    def _create_backup(self) -> Optional[Path]:
        if not self.master_path.exists():
            return None
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_file = self.backup_dir / f"backup_{stamp}.xlsx"
        shutil.copy2(self.master_path, backup_file)
        return backup_file

    def _apply_conditional_formatting(self, ws, max_row: int) -> None:
        if max_row < 2:
            return
        cell_range = f"G2:G{max_row}"
        styles = [
            ('"Mới"', "C6EFCE", "006100"),
            ('"Cũ"', "E2E8F0", "475569"),
        ]
        for formula_val, bg, fg in styles:
            ws.conditional_formatting.add(
                cell_range,
                CellIsRule(
                    operator="equal",
                    formula=[formula_val],
                    fill=PatternFill(start_color=bg, end_color=bg, fill_type="solid"),
                    font=Font(color=fg, bold=True),
                ),
            )

    def save_records(
        self,
        incoming_records: list[TenderMasterRecord],
        run_summary: Optional[RunSummary] = None,
        run_id: Optional[str] = None,
    ) -> tuple[list[TenderMasterRecord], int, int]:
        """Gộp bản ghi cũ + mới, tạo backup và ghi đè an toàn (Atomic Write) theo 7 cột chuẩn."""
        self.master_path.parent.mkdir(parents=True, exist_ok=True)
        existing = self.load_existing_records()
        by_fp: dict[str, TenderMasterRecord] = {r.fingerprint_hash: r for r in existing}

        new_count = 0
        merged_count = 0
        for rec in incoming_records:
            if rec.fingerprint_hash in by_fp:
                by_fp[rec.fingerprint_hash] = merge_two_records(
                    by_fp[rec.fingerprint_hash], rec
                )
                merged_count += 1
            else:
                by_fp[rec.fingerprint_hash] = rec
                new_count += 1

        all_records = sorted(
            by_fp.values(),
            key=lambda r: (
                r.deadline_status == "Hết hạn",
                r.days_remaining if r.days_remaining is not None else 9999.0,
                -(r.relevance_score or 0),
            ),
        )

        existing_logs: list[tuple] = []
        if self.master_path.exists():
            try:
                old_wb = load_workbook(self.master_path, read_only=True)
                if "Run_Logs" in old_wb.sheetnames:
                    for r in old_wb["Run_Logs"].iter_rows(min_row=2, values_only=True):
                        if any(r):
                            existing_logs.append(r)
                old_wb.close()
            except Exception as exc:
                logger.warning("Không đọc được Run_Logs cũ: %s", exc)

        wb = Workbook()
        ws = wb.active
        ws.title = "Tenders"

        header_fill = PatternFill(
            start_color="1E3A5F", end_color="1E3A5F", fill_type="solid"
        )
        header_font = Font(color="FFFFFF", bold=True)
        ws.append(TENDER_HEADERS)
        for col_idx in range(1, len(TENDER_HEADERS) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        for stt, rec in enumerate(all_records, start=1):
            row_idx = stt + 1
            pub_dt = _to_naive_vn_dt(rec.published_date)
            closing_dt = _to_naive_vn_dt(rec.closing_date)
            scraped_dt_full = _to_naive_vn_dt(rec.scraped_at)

            pub_date_only = pub_dt.date() if pub_dt is not None else ""
            closing_date_only = closing_dt.date() if closing_dt is not None else ""
            scraped_date_only = scraped_dt_full.date() if scraped_dt_full is not None else ""

            # Công thức động so sánh Thời hạn nộp hồ sơ thầu (E) với TODAY() (chỉ tính ngày)
            formula_status = f'=IF(E{row_idx}="","Mới",IF(E{row_idx}<TODAY(),"Cũ","Mới"))'

            row_vals = [
                stt,
                rec.tender_name or "",
                rec.investor or rec.source_name,
                pub_date_only if pub_date_only != "" else (rec.published_date or ""),
                closing_date_only,
                rec.source_url,
                formula_status,
                scraped_date_only,
                rec.fingerprint_hash,
                rec.model_dump_json(),
            ]
            ws.append(row_vals)

            if pub_date_only != "":
                ws.cell(row=row_idx, column=4).number_format = "yyyy-mm-dd"
            if closing_date_only != "":
                ws.cell(row=row_idx, column=5).number_format = "yyyy-mm-dd"
            if scraped_date_only != "":
                ws.cell(row=row_idx, column=8).number_format = "yyyy-mm-dd"

            ws.cell(row=row_idx, column=1).alignment = Alignment(
                horizontal="center", vertical="top"
            )
            ws.cell(row=row_idx, column=7).alignment = Alignment(
                horizontal="center", vertical="top"
            )
            ws.cell(row=row_idx, column=8).alignment = Alignment(
                horizontal="center", vertical="top"
            )
            for c_idx in (2, 3, 4, 5, 6):
                ws.cell(row=row_idx, column=c_idx).alignment = Alignment(
                    vertical="top", wrap_text=True
                )

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:H{max(1, len(all_records) + 1)}"
        self._apply_conditional_formatting(ws, len(all_records) + 1)

        col_widths = {1: 8, 2: 50, 3: 32, 4: 20, 5: 24, 6: 48, 7: 14, 8: 16, 9: 12, 10: 10}
        for c_idx, width in col_widths.items():
            ws.column_dimensions[get_column_letter(c_idx)].width = width
        ws.column_dimensions["I"].hidden = True
        ws.column_dimensions["J"].hidden = True

        # Sheet Run_Logs
        ws_log = wb.create_sheet("Run_Logs")
        ws_log.append(RUN_LOG_HEADERS)
        for c_idx in range(1, len(RUN_LOG_HEADERS) + 1):
            cell = ws_log.cell(row=1, column=c_idx)
            cell.fill = header_fill
            cell.font = header_font
        for old_row in existing_logs:
            ws_log.append(list(old_row))
        if run_summary is not None:
            ws_log.append(
                [
                    run_summary.started_at,
                    run_summary.finished_at,
                    run_summary.sources_scanned,
                    run_summary.articles_fetched,
                    run_summary.articles_passed_prefilter,
                    run_summary.ai_processed,
                    new_count,
                    merged_count,
                    "; ".join(run_summary.errors),
                ]
            )

        self._create_backup()
        wb.save(self.temp_path)
        try:
            os.replace(self.temp_path, self.master_path)
        except PermissionError as exc:
            raise PermissionError(
                f"Không thể ghi đè '{self.master_path}' vì file đang được mở. "
                f"Dữ liệu mới đã được giữ an toàn tại '{self.temp_path}'."
            ) from exc

        if run_summary is not None:
            effective_run_id = run_id or datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            self._append_run_history(
                RunHistoryEntry(
                    run_id=effective_run_id,
                    started_at=run_summary.started_at,
                    finished_at=run_summary.finished_at,
                    sources_scanned=run_summary.sources_scanned,
                    articles_fetched=run_summary.articles_fetched,
                    articles_passed_prefilter=run_summary.articles_passed_prefilter,
                    new_records=new_count,
                    merged_duplicates=merged_count,
                    record_fingerprints=[r.fingerprint_hash for r in incoming_records],
                    errors=run_summary.errors,
                )
            )

        return all_records, new_count, merged_count
