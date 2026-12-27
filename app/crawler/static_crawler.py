import logging
import time
from typing import Iterable
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup

from app.config import GlobalCrawlerSettings, SourceConfig
from app.models.tender import RawArticle

logger = logging.getLogger(__name__)

ATTACHMENT_EXTENSIONS = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".zip", ".rar")

CATEGORY_ENDINGS = (
    "thong-bao",
    "dau-thau",
    "chao-gia",
    "tin-tuc",
    "khlcnt",
    "moithau",
    "thong-tin-dau-gia-dau-thau",
    "thong-tin-chuyen-nganh",
    "trang-chu",
    "moi-thau",
    "du-an",
    "thong-bao-moi-thau",
    "thong-bao-su-kien",
    "goi-thau-dau-qua-mang",
    "goi-thau-truc-tiep",
    "goi-thau-danh-cho-doanh-nghiep-sieu-nho",
)

GENERIC_H1_MARKERS = (
    "cổng thông tin",
    "trang chủ",
    "công ty cp - tổng công ty",
    "sở nông nghiệp và môi trường",
)


def expand_paginated_urls(source: SourceConfig, max_pages_global: int) -> list[str]:
    """Sinh danh sách URL phân trang từ target_urls và cấu hình pagination."""
    base_targets = source.target_urls[:max_pages_global]
    if not source.pagination:
        return base_targets

    pag = source.pagination
    max_p = min(pag.max_pages, max_pages_global)
    expanded: list[str] = []
    seen: set[str] = set()
    for url in base_targets:
        for p_num in range(pag.start, pag.start + max_p):
            if p_num == pag.start:
                cand = url
            else:
                parsed = urlparse(url)
                qs = parse_qs(parsed.query)
                qs[pag.param] = [str(p_num)]
                new_query = urlencode(qs, doseq=True)
                cand = urlunparse(parsed._replace(query=new_query))
            if cand not in seen:
                seen.add(cand)
                expanded.append(cand)
    return expanded


def is_probable_detail_url(url: str, target_urls: list[str]) -> bool:
    """Kiểm tra URL có phải là trang chi tiết của 1 bài đăng cụ thể (không phải trang danh mục)."""
    normalized = url.rstrip("/")
    if normalized in {u.rstrip("/") for u in target_urls}:
        return False

    parsed = urlparse(normalized)
    query_low = parsed.query.lower()
    if any(p in query_low for p in ("page=", "p=", "trang=", "cat=", "category=")):
        return False

    path_low = parsed.path.lower().strip("/")
    if not path_low:
        return False

    segments = [s for s in path_low.split("/") if s]
    last_seg = segments[-1]
    if last_seg in CATEGORY_ENDINGS or "cocautochuc" in path_low:
        return False

    # Với dauthau.asia, bài chi tiết luôn kết thúc bằng -<id>.html
    if "dauthau.asia" in parsed.netloc.lower():
        return last_seg.endswith(".html") and any(ch.isdigit() for ch in last_seg)

    # Dấu hiệu URL bài chi tiết: có ID số, đuôi .html/.aspx hoặc slug tiêu đề dài (>= 3 dấu '-')
    has_digits = any(ch.isdigit() for ch in last_seg)
    has_article_ext = last_seg.endswith((".html", ".htm", ".aspx", ".php"))
    has_long_slug = last_seg.count("-") >= 3
    return has_digits or has_article_ext or has_long_slug


def looks_like_listing_page(soup: BeautifulSoup, content_selector: str) -> bool:
    """Phát hiện trang danh sách chứa nhiều dự án thay vì 1 bài chi tiết."""
    container = None
    for sel in [s.strip() for s in content_selector.split(",") if s.strip()]:
        container = soup.select_one(sel)
        if container:
            break
    target = container or soup.body
    if not target:
        return False

    long_links = [
        a
        for a in target.find_all("a", href=True)
        if len(a.get_text(" ", strip=True)) >= 25
        and not any(
            (a.get("href") or "").lower().endswith(ext) for ext in ATTACHMENT_EXTENSIONS
        )
    ]
    paragraphs = [p for p in target.find_all("p") if len(p.get_text(" ", strip=True)) >= 60]
    return len(long_links) >= 10 and len(paragraphs) <= 2


def extract_document_urls(soup: BeautifulSoup, page_url: str) -> list[str]:
    """Gom các đường dẫn file đính kèm (chỉ lưu link, không tải file)."""
    doc_urls: list[str] = []
    seen: set[str] = set()
    for a_tag in soup.find_all("a", href=True):
        href = (a_tag.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        abs_url = urljoin(page_url, href)
        path_lower = urlparse(abs_url).path.lower()
        if any(path_lower.endswith(ext) for ext in ATTACHMENT_EXTENSIONS):
            if abs_url not in seen:
                seen.add(abs_url)
                doc_urls.append(abs_url)
    return doc_urls


def clean_html_text(soup: BeautifulSoup, content_selector: str) -> str:
    """Trích xuất văn bản sạch từ phần nội dung chính của HTML."""
    container = None
    for sel in [s.strip() for s in content_selector.split(",") if s.strip()]:
        container = soup.select_one(sel)
        if container:
            break

    target = container or soup.body or soup
    for noisy in target.select("script, style, noscript, iframe, nav, footer"):
        noisy.decompose()

    lines = [
        line.strip()
        for line in target.get_text(separator="\n").splitlines()
        if line.strip()
    ]
    return "\n".join(lines)


def extract_first_text(soup: BeautifulSoup, selector: str) -> str:
    for sel in [s.strip() for s in selector.split(",") if s.strip()]:
        el = soup.select_one(sel)
        if el:
            txt = el.get_text(" ", strip=True)
            if txt:
                return txt
    return ""


def pick_best_title(detail_soup: BeautifulSoup, title_selector: str, link_title: str) -> str:
    """Chọn tiêu đề bài viết chính xác, tránh lấy nhầm tên công ty/logo trong thẻ h1."""
    extracted = extract_first_text(detail_soup, title_selector)
    if not extracted:
        return link_title
    ext_low = extracted.lower()
    if any(marker in ext_low for marker in GENERIC_H1_MARKERS) and len(link_title) >= 15:
        return link_title
    if len(extracted) < 15 and len(link_title) > len(extracted):
        return link_title
    return extracted


def extract_published_date(detail_soup: BeautifulSoup, date_selector: str) -> str:
    """Trích xuất ngày đăng từ meta tag, thẻ <time> hoặc CSS selector."""
    for meta_attr, meta_val in [
        ("property", "article:published_time"),
        ("name", "pubdate"),
        ("name", "publish-date"),
        ("itemprop", "datePublished"),
    ]:
        tag = detail_soup.find("meta", attrs={meta_attr: meta_val})
        if tag and tag.get("content"):
            return str(tag["content"]).strip()

    time_tag = detail_soup.find("time", attrs={"datetime": True})
    if time_tag and time_tag.get("datetime"):
        return str(time_tag["datetime"]).strip()

    return extract_first_text(detail_soup, date_selector)


class StaticHTMLCrawler:
    """Crawler dùng httpx + BeautifulSoup4 cho các trang HTML tĩnh."""

    def __init__(self, global_cfg: GlobalCrawlerSettings) -> None:
        self.global_cfg = global_cfg
        self.headers = {"User-Agent": global_cfg.user_agent}

    def _fetch_html(self, client: httpx.Client, url: str, source_id: str) -> str:
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                resp = client.get(url, headers=self.headers, follow_redirects=True)
                resp.raise_for_status()
                return resp.text
            except Exception as exc:
                last_exc = exc
                wait_sec = 2 ** attempt
                logger.warning(
                    "[%s] Lần thử %d/3 tải %s thất bại (%s). Chờ %ds...",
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

    def _discover_article_links(
        self, soup: BeautifulSoup, page_url: str, source: SourceConfig
    ) -> list[tuple[str, str]]:
        """Trả về danh sách (article_url, link_title)."""
        base_netloc = urlparse(source.base_url).netloc
        links: list[tuple[str, str]] = []
        seen: set[str] = set()

        candidates: Iterable = soup.select(source.selectors.item_list)
        if not candidates:
            candidates = soup.find_all("a", href=True)

        for a_tag in candidates:
            href = (a_tag.get("href") or "").strip()
            if not href or href.startswith(("#", "javascript:", "mailto:")):
                continue
            abs_url = urljoin(page_url, href)
            parsed = urlparse(abs_url)
            if parsed.netloc and base_netloc and base_netloc not in parsed.netloc:
                continue
            if any(parsed.path.lower().endswith(ext) for ext in ATTACHMENT_EXTENSIONS):
                continue
            if not is_probable_detail_url(abs_url, source.target_urls):
                continue
            title = a_tag.get_text(" ", strip=True)
            if len(title) < 15:
                continue
            if abs_url not in seen and abs_url != page_url:
                seen.add(abs_url)
                links.append((abs_url, title))
        return links

    def crawl_source(
        self,
        source: SourceConfig,
        max_articles: int = 30,
        known_urls: set[str] | None = None,
    ) -> list[RawArticle]:
        """Quét danh sách bài viết từ một nguồn HTML tĩnh (có retry backoff và bỏ qua URL đã có)."""
        articles: list[RawArticle] = []
        seen_urls: set[str] = set()
        skip_urls = known_urls or set()

        with httpx.Client(
            timeout=self.global_cfg.request_timeout,
            verify=source.ssl_verify,
        ) as client:
            for target_url in expand_paginated_urls(source, self.global_cfg.max_pages_per_source):
                try:
                    list_html = self._fetch_html(client, target_url, source.id)
                except Exception as exc:
                    logger.warning("[%s] Bỏ qua trang danh sách %s: %s", source.id, target_url, exc)
                    continue

                list_soup = BeautifulSoup(list_html, "lxml")
                discovered = self._discover_article_links(list_soup, target_url, source)

                for article_url, link_title in discovered:
                    if len(articles) >= max_articles:
                        return articles
                    if article_url in seen_urls or article_url in skip_urls:
                        continue
                    seen_urls.add(article_url)

                    time.sleep(self.global_cfg.delay_between_requests)
                    try:
                        detail_html = self._fetch_html(client, article_url, source.id)
                    except Exception as exc:
                        logger.warning("[%s] Lỗi tải bài viết %s: %s", source.id, article_url, exc)
                        continue

                    detail_soup = BeautifulSoup(detail_html, "lxml")
                    if looks_like_listing_page(detail_soup, source.selectors.content):
                        logger.debug("Bỏ qua trang danh sách nhiều bài: %s", article_url)
                        continue

                    title = pick_best_title(detail_soup, source.selectors.title, link_title)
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
        return articles
