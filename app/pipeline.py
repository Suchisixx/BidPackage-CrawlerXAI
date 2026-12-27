import logging
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from app.ai.extractor import GeminiExtractor
from app.ai.rule_extractor import RuleBasedExtractor
from app.config import (
    BASE_DIR,
    load_env_settings,
    load_keywords_config,
    load_sources_config,
)
from app.crawler.playwright_crawler import PlaywrightCrawler
from app.crawler.prefilter import should_process_article
from app.crawler.static_crawler import StaticHTMLCrawler
from app.models.tender import RawArticle, RunSummary, TenderMasterRecord
from app.storage.excel_master import ExcelMasterStorage
from app.validator.business_rules import evaluate_business_rules
from app.validator.deadline import evaluate_deadline
from app.validator.dedup import compute_fingerprint, deduplicate_records

logger = logging.getLogger(__name__)


class TenderPipeline:
    """Điều phối toàn bộ luồng Crawl HTML -> Pre-Filter -> Gemini -> Rules -> Deadline -> Dedup -> Excel."""

    def __init__(
        self,
        master_path: Optional[Path | str] = None,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.env = load_env_settings()
        self.sources_cfg = load_sources_config()
        self.keywords_cfg = load_keywords_config()
        excel_target = Path(master_path or self.env.master_excel_path)
        if not excel_target.is_absolute():
            excel_target = BASE_DIR / excel_target
        self.storage = ExcelMasterStorage(excel_target)
        self.progress_cb = progress_cb or (lambda msg: logger.info(msg))

    def _emit(self, msg: str) -> None:
        self.progress_cb(msg)

    def run(
        self,
        source_ids: Optional[list[str]] = None,
        max_articles_per_source: int = 25,
        use_ai: bool = False,
    ) -> tuple[RunSummary, list[TenderMasterRecord]]:
        now_dt = datetime.now()
        started_at = now_dt.strftime("%Y-%m-%d %H:%M:%S")
        run_id = now_dt.strftime("%Y-%m-%d_%H-%M-%S")
        summary = RunSummary(started_at=started_at, finished_at=started_at)

        selected_sources = [
            s
            for s in self.sources_cfg.sources
            if (s.id in source_ids if source_ids else s.enabled)
        ]
        summary.sources_scanned = len(selected_sources)

        static_crawler = StaticHTMLCrawler(self.sources_cfg.global_settings)
        pw_crawler = PlaywrightCrawler(self.sources_cfg.global_settings)
        known_urls, known_notify_versions = self.storage.get_known_keys()

        raw_articles: list[RawArticle] = []
        for src in selected_sources:
            self._emit(f"Đang quét nguồn [{src.id}] {src.name}...")
            try:
                if src.fetcher_type == "static_html":
                    items = static_crawler.crawl_source(
                        src,
                        max_articles=max_articles_per_source,
                        known_urls=known_urls,
                    )
                else:
                    items = pw_crawler.crawl_source(
                        src,
                        max_articles=max_articles_per_source,
                        known_urls=known_urls,
                        known_notify_versions=known_notify_versions,
                    )
                self._emit(f"  -> Thu được {len(items)} bài HTML từ {src.id}.")
                raw_articles.extend(items)
            except Exception as exc:
                err_msg = f"Lỗi crawl {src.id}: {exc}"
                logger.exception(err_msg)
                summary.errors.append(err_msg)

        summary.articles_fetched = len(raw_articles)

        # Pre-filter cấp 1
        src_skip_map = {
            s.id: (s.skip_tender_signal or s.fetcher_type == "playwright_api")
            for s in selected_sources
        }
        filtered_articles: list[RawArticle] = []
        for art in raw_articles:
            pf = should_process_article(
                art.title,
                art.html_text,
                self.keywords_cfg,
                skip_tender_signal=src_skip_map.get(art.source_id, False),
            )
            if pf.passed:
                filtered_articles.append(art)

        summary.articles_passed_prefilter = len(filtered_articles)
        self._emit(
            f"Pre-filter: {len(filtered_articles)}/{len(raw_articles)} bài đạt điều kiện gửi AI."
        )

        processed_records: list[TenderMasterRecord] = []
        if filtered_articles:
            rule_extractor = RuleBasedExtractor(self.keywords_cfg)
            ai_extractor: Optional[GeminiExtractor] = None
            if use_ai:
                if not self.env.gemini_api_key:
                    err = "Thiếu GEMINI_API_KEY trong .env, tự động chuyển sang chế độ Quy tắc."
                    summary.errors.append(err)
                    self._emit(err)
                else:
                    ai_extractor = GeminiExtractor(
                        api_key=self.env.gemini_api_key,
                        model_name=self.env.gemini_model,
                    )

            for idx, art in enumerate(filtered_articles, start=1):
                mode_label = "AI + Quy tắc" if ai_extractor else "Quy tắc"
                self._emit(
                    f"Phân tích [{mode_label}] ({idx}/{len(filtered_articles)}): {art.title[:70]}..."
                )
                ai_res = None
                if ai_extractor is not None:
                    ai_res = ai_extractor.extract(art)
                    if ai_res is None:
                        err_detail = ai_extractor.last_error or "Không rõ nguyên nhân"
                        summary.errors.append(
                            f"Gemini lỗi tại {art.url} ({err_detail}) -> đã dùng Quy tắc thay thế."
                        )
                        ai_res = rule_extractor.extract(art)
                else:
                    ai_res = rule_extractor.extract(art)

                summary.ai_processed += 1

                # Post-AI Business Rules
                outcome = evaluate_business_rules(
                    ai_res, source_region=art.region, raw_text=art.html_text
                )
                days_rem, dl_status = evaluate_deadline(ai_res.closing_date)
                fp = compute_fingerprint(
                    ai_res.tender_name or art.title,
                    ai_res.investor,
                    notify_no=art.notify_no,
                )

                processed_records.append(
                    TenderMasterRecord(
                        fingerprint_hash=fp,
                        source_id=art.source_id,
                        source_name=art.source_name,
                        source_priority=art.priority,
                        region=art.region,
                        tender_name=ai_res.tender_name or art.title,
                        project_name=ai_res.project_name,
                        category=list(ai_res.category),
                        opportunity_type=ai_res.opportunity_type,
                        investor=ai_res.investor,
                        location=ai_res.location,
                        budget=ai_res.budget,
                        published_date=ai_res.published_date,
                        closing_date=ai_res.closing_date,
                        days_remaining=days_rem,
                        deadline_status=dl_status,
                        relevance_score=ai_res.relevance_score,
                        score_breakdown=ai_res.score_breakdown,
                        approval_decision=outcome.approval_decision,
                        verification_status=outcome.verification_status,
                        is_excluded=outcome.is_excluded,
                        exclusion_reason=outcome.exclusion_reason,
                        rule_notes=" | ".join(outcome.notes),
                        ai_explanation=ai_res.ai_explanation,
                        evidence=ai_res.evidence,
                        source_url=ai_res.source_url,
                        document_urls=ai_res.document_urls,
                        notify_no=art.notify_no,
                        notify_version=art.notify_version,
                        run_id=run_id,
                    )
                )

        deduped_records, internal_merged = deduplicate_records(processed_records)
        summary.finished_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        all_records, new_cnt, excel_merged = self.storage.save_records(
            deduped_records, run_summary=summary, run_id=run_id
        )
        summary.new_records = new_cnt
        summary.merged_duplicates = internal_merged + excel_merged
        self._emit(
            f"Hoàn tất! Tổng trong Excel Master: {len(all_records)} gói "
            f"(+{new_cnt} mới, {summary.merged_duplicates} trùng đã gộp)."
        )
        return summary, all_records
