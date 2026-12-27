from app.config import PaginationConfig, SourceConfig
from app.crawler.playwright_crawler import parse_muasamcong_item
from app.crawler.static_crawler import expand_paginated_urls, is_probable_detail_url
from app.models.tender import TenderMasterRecord
from app.storage.gsheets_sync import GSHEET_HEADERS, build_gsheet_rows


def test_detail_url_filter_rejects_listing_pages():
    targets = ["https://snnmt.tayninh.gov.vn/thong-tin-chuyen-nganh"]
    assert not is_probable_detail_url(
        "https://snnmt.tayninh.gov.vn/thong-tin-dau-gia-dau-thau", targets
    )
    assert not is_probable_detail_url(
        "https://snnmt.dongnai.gov.vn/VN/Cocautochuc/Index/5", targets
    )
    assert not is_probable_detail_url(
        "https://dauthau.asia/khlcnt/?page=2", targets
    )
    assert not is_probable_detail_url(
        "https://dauthau.asia/thongbao/moithau/goi-thau-dau-qua-mang/", targets
    )
    assert not is_probable_detail_url(
        "https://biwase.com.vn/thong-bao-moi-thau", targets
    )
    assert is_probable_detail_url(
        "https://dauthau.asia/thongbao/moithau/tu-van-lap-dtm-123456.html", targets
    )
    assert is_probable_detail_url(
        "https://sonnmt.cantho.gov.vn/thong-bao/moi-chao-gia-tu-van-lap-dtm-du-an-a-359552",
        targets,
    )


def test_build_gsheet_rows_has_7_columns_and_formula():
    rec = TenderMasterRecord(
        fingerprint_hash="abc123",
        source_id="SRC_1",
        source_name="Sở NN&MT TP.HCM",
        source_priority=1,
        region="TP.HCM",
        tender_name="Tư vấn lập ĐTM",
        investor="Ban QLDA",
        published_date="2026-11-16T09:00:00",
        closing_date="2026-11-30T17:00:00",
        source_url="https://sonnmt.hochiminhcity.gov.vn/article/123",
        scraped_at="2026-11-23 19:50:12",
    )
    rows = build_gsheet_rows([rec])
    assert rows[0] == GSHEET_HEADERS
    assert len(rows[0]) == 8
    assert rows[1][0] == 1
    assert rows[1][1] == "Tư vấn lập ĐTM"
    assert rows[1][3] == "2026-11-16"
    assert rows[1][4] == "2026-11-30"
    assert rows[1][5] == "https://sonnmt.hochiminhcity.gov.vn/article/123"
    assert rows[1][6] in ("Cũ", "Mới")
    assert rows[1][7] == "2026-11-23"


def test_parse_muasamcong_item_builds_direct_detail_url():
    src = SourceConfig(
        id="SRC_NAT_MSC",
        name="Mạng đấu thầu Quốc gia",
        group="GROUP_1_OFFICIAL",
        priority=1,
        region="Miền Nam",
        base_url="https://muasamcong.mof.gov.vn",
        fetcher_type="playwright_api",
    )
    item = {
        "id": "2c03dfee-37bb-4123-a51c-fb003e8ae62e",
        "notifyId": "2c03dfee-37bb-4123-a51c-fb003e8ae62e",
        "bidName": ["Tư vấn lập báo cáo ĐTM dự án X"],
        "investorName": "Ban QLDA TP.HCM",
        "locations": [{"provName": "Thành phố Hồ Chí Minh", "districtName": "Quận 1"}],
        "bidCloseDate": "2026-11-27T14:00:00",
        "publicDate": "2026-11-17T11:28:38.838",
        "bidPrice": [329130000.0],
        "notifyNo": "IB2600612727",
        "planNo": "PL2600409937",
        "type": "es-notify-contractor",
        "stepCode": "notify-contractor-step-1-tbmt",
        "bidForm": "DTRR",
        "bidMode": "1_MTHS",
    }
    art = parse_muasamcong_item(item, src)
    assert art is not None
    assert art.title == "Tư vấn lập báo cáo ĐTM dự án X"
    assert "detail-v2" in art.url
    assert "notifyNo=IB2600612727" in art.url
    assert "27/11/2026 14:00" in art.html_text


def test_expand_paginated_urls():
    src = SourceConfig(
        id="SRC_TEST",
        name="Test",
        group="GROUP_1_OFFICIAL",
        base_url="https://example.com",
        target_urls=["https://example.com/thong-bao"],
        pagination=PaginationConfig(param="page", start=1, max_pages=3),
    )
    urls = expand_paginated_urls(src, max_pages_global=3)
    assert urls == [
        "https://example.com/thong-bao",
        "https://example.com/thong-bao?page=2",
        "https://example.com/thong-bao?page=3",
    ]
