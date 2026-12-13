import json
import logging
import time
from datetime import datetime
from urllib.parse import urlencode, urljoin, urlparse

from bs4 import BeautifulSoup

from app.config import GlobalCrawlerSettings, SourceConfig
from app.crawler.static_crawler import (
    ATTACHMENT_EXTENSIONS,
    clean_html_text,
    extract_document_urls,
    extract_published_date,
    is_probable_detail_url,
    looks_like_listing_page,
    pick_best_title,
)
from app.models.tender import RawArticle

logger = logging.getLogger(__name__)

SOUTH_PROVINCES = (
    "hồ chí minh",
    "bình dương",
    "đồng nai",
    "bà rịa",
    "vũng tàu",
    "tây ninh",
    "bình phước",
    "long an",
    "tiền giang",
    "bến tre",
    "trà vinh",
    "vĩnh long",
    "đồng tháp",
    "an giang",
    "kiên giang",
    "cần thơ",
    "hậu giang",
    "sóc trăng",
    "bạc liêu",
    "cà mau",
)


def is_south_or_unknown_location(locations: list | None) -> bool:
    """Giữ các gói thuộc Miền Nam hoặc chưa ghi rõ tỉnh (loại bỏ các tỉnh chắc chắn thuộc Bắc/Trung)."""
    if not locations:
        return True
    prov_names = [
        str(loc.get("provName") or "").lower()
        for loc in locations
        if isinstance(loc, dict) and loc.get("provName")
    ]
    if not prov_names:
        return True
    return any(
        any(south in prov for south in SOUTH_PROVINCES)
        for prov in prov_names
    )


def _fmt_msc_iso(iso_str: str | None) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.split(".")[0])
        return dt.strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return iso_str


def build_muasamcong_detail_url(item: dict) -> str:
    """Tạo URL chi tiết trỏ thẳng tới đúng 1 gói thầu trên muasamcong.mof.gov.vn."""
    params = {
        "p_p_id": "egpportalcontractorselectionv2_WAR_egpportalcontractorselectionv2",
        "p_p_lifecycle": "0",
        "p_p_state": "normal",
        "p_p_mode": "view",
        "_egpportalcontractorselectionv2_WAR_egpportalcontractorselectionv2_render": "detail-v2",
        "type": item.get("type") or "es-notify-contractor",
        "stepCode": item.get("stepCode") or "notify-contractor-step-1-tbmt",
        "id": item.get("id") or "",
        "notifyId": item.get("notifyId") or item.get("id") or "",
        "processApply": item.get("processApply") or "",
        "bidMode": item.get("bidMode") or "",
        "notifyNo": item.get("notifyNo") or "",
        "planNo": item.get("planNo") or "",
        "step": "tbmt",
        "isInternet": item.get("isInternet", 1),
        "bidForm": item.get("bidForm") or "",
    }
    return f"https://muasamcong.mof.gov.vn/web/guest/contractor-selection?{urlencode(params)}"


def parse_muasamcong_item(item: dict, source: SourceConfig) -> RawArticle | None:
    """Chuyển 1 bản ghi JSON từ API smart/search của muasamcong.mof.gov.vn thành RawArticle."""
    bid_names = item.get("bidName") or []
    title = bid_names[0] if isinstance(bid_names, list) and bid_names else str(bid_names or "")
    title = title.strip()
    if not title:
        return None

    investor = (
        item.get("investorName")
        or item.get("procuringEntityName")
        or source.name
    )
    locations = item.get("locations") or []
    loc_parts = [
        f"{loc.get('districtName', '')} {loc.get('provName', '')}".strip()
        for loc in locations
        if isinstance(loc, dict)
    ]
    loc_str = ", ".join(p for p in loc_parts if p) or source.region

    prices = item.get("bidPrice") or []
    price_val = prices[0] if isinstance(prices, list) and prices else prices
    price_str = f"{float(price_val):,.0f} đồng" if price_val else "Chưa công bố"

    pub_fmt = _fmt_msc_iso(item.get("publicDate"))
    close_fmt = _fmt_msc_iso(item.get("bidCloseDate"))
    detail_url = build_muasamcong_detail_url(item)

    html_text = (
        f"Tên gói thầu: {title}\n"
        f"Mã TBMT: {item.get('notifyNoStand') or item.get('notifyNo') or ''}\n"
        f"Chủ đầu tư: {investor}\n"
        f"Địa điểm: {loc_str}\n"
        f"Giá gói thầu: {price_str}\n"
        f"Ngày đăng tải: {pub_fmt}\n"
        f"Thời hạn nộp hồ sơ thầu trước {close_fmt}\n"
        f"Thông báo mời thầu / Hình thức: {item.get('bidForm') or ''}"
    )

    return RawArticle(
        source_id=source.id,
        source_name=source.name,
        priority=source.priority,
        region=loc_str,
        title=title,
        url=detail_url,
        published_date_raw=pub_fmt or None,
        html_text=html_text,
        document_urls=[],
    )


class PlaywrightCrawler:
    """Crawler dùng Playwright cho các trang render JS (playwright_dom & playwright_api)."""

    def __init__(self, global_cfg: GlobalCrawlerSettings) -> None:
        self.global_cfg = global_cfg

    def _crawl_muasamcong_api(
        self, source: SourceConfig, max_articles: int = 30
    ) -> list[RawArticle]:
        from playwright.sync_api import sync_playwright

        articles: list[RawArticle] = []
        seen_ids: set[str] = set()
        captured_items: list[dict] = []
        keywords = source.search_keywords or ["đánh giá tác động môi trường", "giấy phép môi trường", "môi trường"]

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=self.global_cfg.user_agent,
                viewport={"width": 1440, "height": 900},
            )
            page = context.new_page()
            page.set_default_timeout(self.global_cfg.request_timeout * 1000)

            current_kw = {"value": keywords[0]}

            def _handle_route(route) -> None:
                req = route.request
                if req.method == "POST" and req.post_data:
                    try:
                        body = json.loads(req.post_data)
                        if isinstance(body, list) and body:
                            body[0]["pageSize"] = 50
                            if body[0].get("query"):
                                body[0]["query"][0]["keyWord"] = current_kw["value"]
                            route.continue_(post_data=json.dumps(body, ensure_ascii=False))
                            return
                    except Exception:
                        pass
                route.continue_()

            def _on_response(resp) -> None:
                if "/services/smart/search" in resp.url and resp.status == 200:
                    try:
                        payload = resp.json()
                        items = (payload.get("page") or {}).get("content") or []
                        captured_items.extend(items)
                    except Exception:
                        pass

            page.route("**/services/smart/search**", _handle_route)
            page.on("response", _on_response)
            try:
                target_url = (
                    source.target_urls[0]
                    if source.target_urls
                    else "https://muasamcong.mof.gov.vn/web/guest/contractor-selection?render=index"
                )
                for kw in keywords:
                    current_kw["value"] = kw
                    try:
                        page.goto(target_url, wait_until="networkidle")
                        page.wait_for_timeout(1800)
                    except Exception as exc:
                        logger.warning("MSC lỗi quét từ khóa '%s': %s", kw, exc)
                    south_count = sum(
                        1 for it in captured_items if is_south_or_unknown_location(it.get("locations"))
                    )
                    if south_count >= max_articles * 2:
                        break
            finally:
                browser.close()

        for item in captured_items:
            if not is_south_or_unknown_location(item.get("locations")):
                continue
            uid = str(item.get("notifyId") or item.get("id") or "")
            if uid and uid in seen_ids:
                continue
            if uid:
                seen_ids.add(uid)
            art = parse_muasamcong_item(item, source)
            if art is not None:
                articles.append(art)
            if len(articles) >= max_articles:
                break

        return articles

    def crawl_source(self, source: SourceConfig, max_articles: int = 25) -> list[RawArticle]:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            logger.error("Chưa cài đặt playwright: %s", exc)
            return []

        if source.fetcher_type == "playwright_api":
            return self._crawl_muasamcong_api(source, max_articles=max_articles)

        articles: list[RawArticle] = []
        seen_urls: set[str] = set()
        base_netloc = urlparse(source.base_url).netloc

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=self.global_cfg.user_agent,
                ignore_https_errors=True,
            )
            page = context.new_page()
            page.set_default_timeout(self.global_cfg.request_timeout * 1000)

            try:
                for target_url in source.target_urls[: self.global_cfg.max_pages_per_source]:
                    try:
                        page.goto(target_url, wait_until="domcontentloaded")
                        page.wait_for_timeout(3500)
                        list_html = page.content()
                    except Exception as exc:
                        logger.warning("Playwright lỗi tải %s: %s", target_url, exc)
                        continue

                    list_soup = BeautifulSoup(list_html, "lxml")
                    candidates = list_soup.select(source.selectors.item_list)
                    if not candidates:
                        candidates = list_soup.find_all("a", href=True)

                    links: list[tuple[str, str]] = []
                    for a_tag in candidates:
                        href = (a_tag.get("href") or "").strip()
                        if not href or href.startswith(("#", "javascript:", "mailto:")):
                            continue
                        abs_url = urljoin(target_url, href)
                        parsed = urlparse(abs_url)
                        if parsed.netloc and base_netloc and base_netloc not in parsed.netloc:
                            continue
                        if any(
                            parsed.path.lower().endswith(ext)
                            for ext in ATTACHMENT_EXTENSIONS
                        ):
                            continue
                        if not is_probable_detail_url(abs_url, source.target_urls):
                            continue
                        title = a_tag.get_text(" ", strip=True)
                        if len(title) < 15:
                            continue
                        if abs_url not in seen_urls and abs_url != target_url:
                            seen_urls.add(abs_url)
                            links.append((abs_url, title))

                    for article_url, link_title in links:
                        if len(articles) >= max_articles:
                            return articles
                        time.sleep(self.global_cfg.delay_between_requests)
                        try:
                            page.goto(article_url, wait_until="domcontentloaded")
                            page.wait_for_timeout(1500)
                            detail_html = page.content()
                        except Exception as exc:
                            logger.debug("Playwright lỗi bài %s: %s", article_url, exc)
                            continue

                        detail_soup = BeautifulSoup(detail_html, "lxml")
                        if looks_like_listing_page(detail_soup, source.selectors.content):
                            logger.debug("Bỏ qua trang danh sách nhiều bài: %s", article_url)
                            continue
                        title = pick_best_title(
                            detail_soup, source.selectors.title, link_title
                        )
                        pub_date = extract_published_date(
                            detail_soup, source.selectors.published_date
                        )
                        doc_urls = extract_document_urls(detail_soup, article_url)
                        html_text = clean_html_text(
                            detail_soup, source.selectors.content
                        )
                        if not html_text:
                            continue

                        articles.append(
                            RawArticle(
                                source_id=source.id,
                                source_name=source.name,
                                priority=source.priority,
                                region=source.region,
                                title=title,
                                url=article_url,
                                published_date_raw=pub_date or None,
                                html_text=html_text[:15000],
                                document_urls=doc_urls,
                            )
                        )
            finally:
                browser.close()

        return articles
