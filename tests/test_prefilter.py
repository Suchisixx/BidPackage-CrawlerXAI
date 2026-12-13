from app.config import load_keywords_config
from app.crawler.prefilter import should_process_article


def test_prefilter_hard_exclude_title():
    cfg = load_keywords_config()
    res = should_process_article(
        "Thông báo mời chào giá tư vấn định giá đất dự án A",
        "Hồ sơ mời chào giá tư vấn bảo vệ môi trường",
        cfg,
    )
    assert res.passed is False
    assert "Loại cứng" in res.reason


def test_prefilter_requires_both_signal_and_domain():
    cfg = load_keywords_config()
    only_signal = should_process_article(
        "Thông báo mời chào giá mua sắm thiết bị văn phòng",
        "Nộp báo giá trước 17h00",
        cfg,
    )
    assert only_signal.passed is False

    only_domain = should_process_article(
        "Hội thảo về đánh giá tác động môi trường năm 2026",
        "Sở NN&MT tổ chức tập huấn",
        cfg,
    )
    assert only_domain.passed is False


def test_prefilter_passes_valid_tender_and_keeps_monitoring():
    cfg = load_keywords_config()
    res = should_process_article(
        "Thông báo mời chào giá tư vấn lập giấy phép môi trường và quan trắc môi trường",
        "Nộp hồ sơ báo giá trước ngày 30/11/2026",
        cfg,
    )
    assert res.passed is True
    assert "GPMT" in res.matched_domains
    assert "ENV_GENERAL" in res.matched_domains
