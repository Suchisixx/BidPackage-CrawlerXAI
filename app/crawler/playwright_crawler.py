import json
import logging
import time
from datetime import datetime
from urllib.parse import urlencode, urljoin, urlparse

from bs4 import BeautifulSoup

from app.config import GlobalCrawlerSettings, SourceConfig
from app.constants.regions import is_south_or_unknown_location
from app.crawler.static_crawler import (
    ATTACHMENT_EXTENSIONS,
    clean_html_text,
    expand_paginated_urls,
    extract_document_urls,
    extract_published_date,
    is_probable_detail_url,
    looks_like_listing_page,
    pick_best_title,
)
from app.models.tender import RawArticle

logger = logging.getLogger(__name__)


def _goto_with_retry(page, url: str, source_id: str, wait_until: str = "domcontentloaded") -> None:
    """Mở trang bằng Playwright có retry exponential backoff tối đa 3 lần."""
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            page.goto(url, wait_until=wait_until)
            return
        except Exception as exc:
            last_exc = exc
            wait_sec = 2 ** attempt
            logger.warning(
                "[%s] Playwright lần thử %d/3 tải %s thất bại (%s). Chờ %ds...",
                source_id,
                attempt + 1,
                url,
                exc,
                wait_sec,
            )
            if attempt < 2:
                time.sleep(wait_sec)
    assert last_exc is not None
    raise last_exc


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


def _normalize_msc_iso(iso_str: str | None) -> str | None:
    if not iso_str:
        return None
    try:
        dt = datetime.fromisoformat(iso_str.split(".")[0])
        return dt.strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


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
    loc_list = [p for p in loc_parts if p]
    loc_str = ", ".join(loc_list) or source.region

    prices = item.get("bidPrice") or []
    price_val = prices[0] if isinstance(prices, list) and prices else prices
    price_str = f"{float(price_val):,.0f} đồng" if price_val else None

    pub_iso = _normalize_msc_iso(item.get("publicDate"))
    close_iso = _normalize_msc_iso(item.get("bidCloseDate"))
    pub_fmt = _fmt_msc_iso(item.get("publicDate"))
    close_fmt = _fmt_msc_iso(item.get("bidCloseDate"))
    detail_url = build_muasamcong_detail_url(item)
    notify_no = str(item.get("notifyNo") or "").strip() or None
    notify_ver = str(item.get("notifyVersion") or "").strip() or None
    bid_form = str(item.get("bidForm") or "").strip() or None

    html_text = (
        f"Tên gói thầu: {title}\n"
        f"Mã TBMT: {item.get('notifyNoStand') or notify_no or ''}\n"
        f"Chủ đầu tư: {investor}\n"
        f"Địa điểm: {loc_str}\n"
        f"Giá gói thầu: {price_str or 'Chưa công bố'}\n"
        f"Ngày đăng tải: {pub_fmt}\n"
        f"Thời hạn nộp hồ sơ thầu trước {close_fmt}\n"
        f"Thông báo mời thầu / Hình thức: {bid_form or ''}"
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
        closing_date=close_iso,
        published_date=pub_iso,
        budget=price_str,
        investor=investor,
        notify_no=notify_no,
        notify_version=notify_ver,
        bid_form=bid_form,
        locations=loc_list,
    )


class PlaywrightCrawler:
    """Crawler dùng Playwright cho các trang render JS (playwright_dom & playwright_api)."""

    def __init__(self, global_cfg: GlobalCrawlerSettings) -> None:
        self.global_cfg = global_cfg

    def _crawl_muasamcong_api(
        self,
        source: SourceConfig,
        max_articles: int = 30,
        known_notify_versions: dict[str, str] | None = None,
    ) -> list[RawArticle]:
        from playwright.sync_api import sync_playwright

        keywords = source.search_keywords or [
            "đánh giá tác động môi trường",
            "giấy phép môi trường",
            "môi trường",
        ]
        per_kw_limit = max(4, max_articles // max(1, len(keywords)))
        max_pages_per_kw = min(2, self.global_cfg.max_pages_per_source)
        page_size = 50

        articles: list[RawArticle] = []
        seen_ids: set[str] = set()
        now_dt = datetime.now()

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=self.global_cfg.user_agent,
                viewport={"width": 1440, "height": 900},
            )
            page = context.new_page()
            page.set_default_timeout(self.global_cfg.request_timeout * 1000)

            state: dict = {"kw": keywords[0], "page_num": 0, "items": []}

            def _handle_route(route) -> None:
                req = route.request
                if req.method == "POST" and "/services/smart/search" in req.url and req.post_data:
                    try:
                        body = json.loads(req.post_data)
                        if isinstance(body, list) and body:
                            body[0]["pageSize"] = page_size
                            body[0]["pageNumber"] = state["page_num"]
                            if body[0].get("query"):
                                body[0]["query"][0]["keyWord"] = state["kw"]
                            new_payload = json.dumps(body, ensure_ascii=False)
                            logger.debug(
                                "MSC API request (kw='%s', page=%d): %s",
                                state["kw"],
                                state["page_num"],
                                new_payload[:400],
                            )
                            route.continue_(post_data=new_payload)
                            return
                    except Exception as exc:
                        logger.debug("MSC lỗi sửa request body: %s", exc)
                route.continue_()

            def _on_response(resp) -> None:
                if "/services/smart/search" in resp.url and resp.status == 200:
                    try:
                        payload = resp.json()
                        items = (payload.get("page") or {}).get("content") or []
                        state["items"] = items
                        if items:
                            logger.debug(
                                "MSC API response (kw='%s', page=%d): %d items, mẫu=%s",
                                state["kw"],
                                state["page_num"],
                                len(items),
                                json.dumps(items[0], ensure_ascii=False)[:350],
                            )
                    except Exception as exc:
                        logger.debug("MSC lỗi đọc response JSON: %s", exc)

            page.route("**/services/smart/search**", _handle_route)
            page.on("response", _on_response)
            try:
                target_url = (
                    source.target_urls[0]
                    if source.target_urls
                    else "https://muasamcong.mof.gov.vn/web/guest/contractor-selection?render=index"
                )
                for kw in keywords:
                    kw_items: list[dict] = []
                    for page_num in range(max_pages_per_kw):
                        state["kw"] = kw
                        state["page_num"] = page_num
                        state["items"] = []
                        try:
                            _goto_with_retry(page, target_url, source.id, wait_until="networkidle")
                            page.wait_for_timeout(1500)
                        except Exception as exc:
                            logger.warning(
                                "[%s] MSC lỗi quét từ khóa '%s' (trang %d): %s",
                                source.id,
                                kw,
                                page_num,
                                exc,
                            )
                            break

                        batch = state["items"]
                        if not batch:
                            break
                        kw_items.extend(batch)
                        if len(batch) < page_size:
                            break

                    # Ưu tiên gói còn hạn và đăng gần đây cho từng từ khóa
                    def _sort_key(it: dict) -> tuple[int, str]:
                        close_str = it.get("bidCloseDate") or ""
                        is_open = 1
                        if close_str:
                            try:
                                if datetime.fromisoformat(close_str.split(".")[0]) >= now_dt:
                                    is_open = 0
                            except ValueError:
                                is_open = 0
                        pub_str = it.get("publicDate") or ""
                        return (is_open, pub_str)

                    kw_items.sort(
                        key=lambda it: (
                            _sort_key(it)[0],
                            -(
                                datetime.fromisoformat(it["publicDate"].split(".")[0]).timestamp()
                                if it.get("publicDate")
                                else 0.0
                            ),
                        )
                    )

                    known_ver_map = known_notify_versions or {}
                    added_for_kw = 0
                    for item in kw_items:
                        if not is_south_or_unknown_location(item.get("locations")):
                            continue
                        uid = str(item.get("notifyId") or item.get("id") or "")
                        if uid and uid in seen_ids:
                            continue
                        notify_no = str(item.get("notifyNo") or "").strip().upper()
                        notify_ver = str(item.get("notifyVersion") or "00").strip()
                        if notify_no and notify_no in known_ver_map and notify_ver <= known_ver_map[notify_no]:
                            continue
                        if uid:
                            seen_ids.add(uid)
                        art = parse_muasamcong_item(item, source)
                        if art is not None:
                            articles.append(art)
                            added_for_kw += 1
                        if added_for_kw >= per_kw_limit or len(articles) >= max_articles:
                            break
                    if len(articles) >= max_articles:
                        break
            finally:
                browser.close()

        return articles

    def crawl_source(
        self,
        source: SourceConfig,
        max_articles: int = 25,
        known_urls: set[str] | None = None,
        known_notify_versions: dict[str, str] | None = None,
    ) -> list[RawArticle]:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            logger.error("Chưa cài đặt playwright: %s", exc)
            return []

        if source.fetcher_type == "playwright_api":
            return self._crawl_muasamcong_api(
                source,
                max_articles=max_articles,
                known_notify_versions=known_notify_versions,
            )

        articles: list[RawArticle] = []
        seen_urls: set[str] = set()
        skip_urls = known_urls or set()
        base_netloc = urlparse(source.base_url).netloc

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=self.global_cfg.user_agent,
                ignore_https_errors=not source.ssl_verify,
            )
            page = context.new_page()
            page.set_default_timeout(self.global_cfg.request_timeout * 1000)

            try:
                for target_url in expand_paginated_urls(
                    source, self.global_cfg.max_pages_per_source
                ):
                    try:
                        _goto_with_retry(page, target_url, source.id, wait_until="domcontentloaded")
                        page.wait_for_timeout(3500)
                        # Nếu là dauthau.asia và có cấu hình search_keywords, thử điền từ khóa đầu tiên nếu thấy ô tìm kiếm
                        if "dauthau.asia" in source.base_url and source.search_keywords:
                            search_box = page.locator(
                                "input[type='search']:visible, input[name='q']:visible, input[placeholder*='Tìm']:visible"
                            )
                            if search_box.count() > 0:
                                try:
                                    search_box.first.fill(source.search_keywords[0])
                                    search_box.first.press("Enter")
                                    page.wait_for_timeout(2500)
                                except Exception:
                                    pass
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
                        if abs_url not in seen_urls and abs_url not in skip_urls and abs_url != target_url:
                            seen_urls.add(abs_url)
                            links.append((abs_url, title))

                    for article_url, link_title in links:
                        if len(articles) >= max_articles:
                            return articles
                        time.sleep(self.global_cfg.delay_between_requests)
                        try:
                            _goto_with_retry(page, article_url, source.id, wait_until="domcontentloaded")
                            page.wait_for_timeout(1500)
                            detail_html = page.content()
                        except Exception as exc:
                            logger.warning("[%s] Playwright lỗi bài %s: %s", source.id, article_url, exc)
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
