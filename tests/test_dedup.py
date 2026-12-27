from app.models.tender import TenderMasterRecord
from app.validator.dedup import compute_fingerprint, deduplicate_records


def test_fingerprint_ignores_accents_case_and_punctuation():
    fp1 = compute_fingerprint(
        "Tư vấn lập ĐTM - Dự án KCN Tân Phú!",
        "Ban QLDA ĐTXD Tỉnh Đồng Nai",
    )
    fp2 = compute_fingerprint(
        "tu van lap dtm du an kcn tan phu",
        "ban qlda dtxd tinh dong nai",
    )
    assert fp1 == fp2


def test_dedup_keeps_higher_priority_and_merges_urls():
    fp = compute_fingerprint("Gói thầu ĐTM", "Sở NN&MT")
    rec_agg = TenderMasterRecord(
        fingerprint_hash=fp,
        source_id="SRC_AGG_DAUTHAU",
        source_name="DauThau.asia",
        source_priority=2,
        region="Miền Nam",
        tender_name="Gói thầu ĐTM",
        investor="Sở NN&MT",
        source_url="https://dauthau.asia/123",
        document_urls=["https://dauthau.asia/doc1.pdf"],
    )
    rec_official = TenderMasterRecord(
        fingerprint_hash=fp,
        source_id="SRC_HCM_SNNMT",
        source_name="Sở NN&MT TP.HCM",
        source_priority=1,
        region="TP.HCM",
        tender_name="Gói thầu ĐTM",
        investor="Sở NN&MT",
        source_url="https://sonnmt.hochiminhcity.gov.vn/123",
        document_urls=["https://sonnmt.hochiminhcity.gov.vn/file.pdf"],
    )
    merged, count = deduplicate_records([rec_agg, rec_official])
    assert count == 1
    assert len(merged) == 1
    assert merged[0].source_priority == 1
    assert merged[0].source_url == "https://sonnmt.hochiminhcity.gov.vn/123"
    assert "https://dauthau.asia/123" in merged[0].additional_urls
    assert len(merged[0].document_urls) == 2


def test_dedup_by_notify_no_updates_newer_version():
    fp1 = compute_fingerprint("Gói thầu ĐTM v0", "Chủ đầu tư A", notify_no="IB2600612727")
    fp2 = compute_fingerprint("Gói thầu ĐTM (điều chỉnh)", "Chủ đầu tư A", notify_no="IB2600612727-01")
    assert fp1 == fp2

    rec_v0 = TenderMasterRecord(
        fingerprint_hash=fp1,
        source_id="SRC_NAT_MSC",
        source_name="MSC",
        source_priority=1,
        region="TP.HCM",
        tender_name="Gói thầu ĐTM v0",
        closing_date="2026-12-01T14:00:00",
        source_url="https://muasamcong.mof.gov.vn/v0",
        notify_no="IB2600612727",
        notify_version="00",
    )
    rec_v1 = TenderMasterRecord(
        fingerprint_hash=fp2,
        source_id="SRC_NAT_MSC",
        source_name="MSC",
        source_priority=1,
        region="TP.HCM",
        tender_name="Gói thầu ĐTM (điều chỉnh)",
        closing_date="2026-12-10T14:00:00",
        source_url="https://muasamcong.mof.gov.vn/v1",
        notify_no="IB2600612727",
        notify_version="01",
    )
    merged, count = deduplicate_records([rec_v0, rec_v1])
    assert count == 1
    assert merged[0].notify_version == "01"
    assert merged[0].closing_date == "2026-12-10T14:00:00"
