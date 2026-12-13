from datetime import datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import httpx

from app.models.tender import TenderMasterRecord
from app.validator.deadline import parse_iso_vn

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")

GSHEET_HEADERS = [
    "STT",
    "Tên dự án",
    "Nhà thầu",
    "Thời gian đăng",
    "Thời hạn nộp hồ sơ thầu",
    "Link chi tiết bài đăng",
    "Trạng thái",
    "Thời gian quét",
]


def _clean_cell_text(val: Optional[str], max_len: int = 500) -> str:
    txt = " ".join((val or "").split()).strip()
    if len(txt) > max_len:
        return txt[: max_len - 3] + "..."
    return txt


def _format_date_only_str(date_str: Optional[str]) -> str:
    """Chỉ giữ ngày YYYY-MM-DD (không để giờ), tương thích mọi locale trên Google Sheets."""
    dt = parse_iso_vn(date_str)
    if dt is not None:
        return dt.strftime("%Y-%m-%d")
    return ""


def _compute_date_status(closing_date: Optional[str]) -> str:
    """Trả về 'Cũ' nếu ngày hết hạn < ngày hôm nay, ngược lại 'Mới'."""
    dt = parse_iso_vn(closing_date)
    if dt is None:
        return "Mới"
    today_vn = datetime.now(VN_TZ).date()
    return "Cũ" if dt.date() < today_vn else "Mới"


def build_gsheet_rows(records: list[TenderMasterRecord]) -> list[list[object]]:
    """Chuyển danh sách bản ghi thành ma trận 8 cột (chỉ ngày, không giờ, không lỗi #ERROR!)."""
    rows: list[list[object]] = [GSHEET_HEADERS]
    for stt, rec in enumerate(records, start=1):
        rows.append(
            [
                stt,
                _clean_cell_text(rec.tender_name),
                _clean_cell_text(rec.investor or rec.source_name, max_len=250),
                _format_date_only_str(rec.published_date),
                _format_date_only_str(rec.closing_date),
                (rec.source_url or "").strip(),
                _compute_date_status(rec.closing_date),
                _format_date_only_str(rec.scraped_at),
            ]
        )
    return rows


def sync_to_google_sheets(
    records: list[TenderMasterRecord],
    sheet_id: str,
    apps_script_url: str = "",
    service_account_file: str = "",
) -> str:
    """
    Đẩy bảng 8 cột lên Google Sheets.
    Ưu tiên dùng Apps Script Webhook nếu có, hoặc Service Account (gspread).
    """
    rows = build_gsheet_rows(records)

    if apps_script_url.strip():
        resp = httpx.post(
            apps_script_url.strip(),
            json={"sheet_id": sheet_id, "rows": rows},
            follow_redirects=True,
            timeout=30,
        )
        if resp.status_code == 403:
            raise PermissionError(
                "403 Forbidden từ Google Apps Script: Bạn cần vào Apps Script -> "
                "Deploy -> Manage deployments -> biểu tượng Sửa (Edit) -> "
                "mục 'Who has access' (Người có quyền truy cập) đổi thành 'Anyone' (Bất kỳ ai) rồi Deploy lại."
            )
        resp.raise_for_status()
        try:
            data = resp.json()
            if isinstance(data, dict) and data.get("ok") is False:
                raise RuntimeError(f"Apps Script báo lỗi: {data.get('error')}")
        except ValueError:
            pass
        return f"Đã đẩy {len(records)} dòng lên Google Sheets qua Apps Script Webhook."

    if service_account_file.strip():
        sa_path = Path(service_account_file.strip())
        if not sa_path.exists():
            raise FileNotFoundError(f"Không tìm thấy file Service Account: {sa_path}")
        import gspread

        gc = gspread.service_account(filename=str(sa_path))
        sh = gc.open_by_key(sheet_id)
        ws = sh.sheet1
        ws.clear()
        ws.update(values=rows, range_name="A1", value_input_option="USER_ENTERED")
        return f"Đã đẩy {len(records)} dòng lên Google Sheets qua Service Account."

    raise ValueError(
        "Chưa cấu hình GOOGLE_APPS_SCRIPT_URL hoặc GOOGLE_SERVICE_ACCOUNT_FILE trong .env."
    )
