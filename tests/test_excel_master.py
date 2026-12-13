from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from openpyxl import load_workbook

from app.models.tender import RunSummary, TenderMasterRecord
from app.storage.excel_master import ExcelMasterStorage, TENDER_HEADERS
from app.validator.dedup import compute_fingerprint

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def test_excel_master_writes_7_columns_and_old_new_formula(tmp_path):
    excel_file = tmp_path / "ETC_Tender_Master.xlsx"
    storage = ExcelMasterStorage(excel_file)

    now = datetime.now(VN_TZ)
    future_iso = (now + timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%S")
    past_iso = (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S")

    rec_open = TenderMasterRecord(
        fingerprint_hash=compute_fingerprint("Gói mở", "Chủ đầu tư A"),
        source_id="SRC_1",
        source_name="Nguồn 1",
        source_priority=1,
        region="TP.HCM",
        tender_name="Gói mở",
        investor="Chủ đầu tư A",
        published_date=now.strftime("%Y-%m-%dT08:00:00"),
        closing_date=future_iso,
        days_remaining=10.0,
        deadline_status="Ưu tiên cao",
        source_url="https://example.com/bai-viet-chi-tiet-123",
    )
    rec_expired = TenderMasterRecord(
        fingerprint_hash=compute_fingerprint("Gói đã hết hạn", "Chủ đầu tư B"),
        source_id="SRC_1",
        source_name="Nguồn 1",
        source_priority=1,
        region="TP.HCM",
        tender_name="Gói đã hết hạn",
        investor="Chủ đầu tư B",
        published_date=past_iso,
        closing_date=past_iso,
        days_remaining=5.0,
        deadline_status="Đạt tiêu chí",
        source_url="https://example.com/bai-viet-chi-tiet-456",
    )

    summary = RunSummary(started_at="2026-11-17 00:00:00", finished_at="2026-11-17 00:01:00")
    all_recs, new_cnt, merged_cnt = storage.save_records([rec_open, rec_expired], summary)
    assert len(all_recs) == 2
    assert new_cnt == 2
    assert merged_cnt == 0
    assert excel_file.exists()

    wb = load_workbook(excel_file, data_only=False)
    ws = wb["Tenders"]
    headers = [ws.cell(row=1, column=i).value for i in range(1, 9)]
    assert headers == TENDER_HEADERS[:8]
    assert ws["A2"].value == 1
    assert ws["G2"].value == '=IF(E2="","Mới",IF(E2<TODAY(),"Cũ","Mới"))'
    assert isinstance(ws["E2"].value, (date, datetime))
    assert ws["D2"].number_format == "yyyy-mm-dd"
    assert ws["E2"].number_format == "yyyy-mm-dd"
    assert ws["H2"].number_format == "yyyy-mm-dd"

    # Lần load lại sau: gói quá hạn phải được giữ nguyên và cập nhật trạng thái
    reloaded = storage.load_existing_records()
    assert len(reloaded) == 2
    expired_item = next(r for r in reloaded if r.tender_name == "Gói đã hết hạn")
    assert expired_item.deadline_status == "Hết hạn"
    assert expired_item.days_remaining == 0.0

    storage.save_records([], summary)
    backups = list((tmp_path / "backups").glob("backup_*.xlsx"))
    assert len(backups) == 1
