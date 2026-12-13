import json
import logging
from typing import Optional

from app.ai.prompts import SYSTEM_PROMPT
from app.models.tender import RawArticle, TenderAIResult

logger = logging.getLogger(__name__)


class GeminiExtractor:
    """Trích xuất thông tin gói thầu có cấu trúc từ HTML text bằng Google Gemini."""

    def __init__(self, api_key: str, model_name: str = "gemini-2.5-flash") -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY chưa được cấu hình.")
        from google import genai

        self.client = genai.Client(api_key=api_key)
        self.model_name = model_name
        self.last_error: Optional[str] = None

    def extract(self, article: RawArticle) -> Optional[TenderAIResult]:
        from google.genai import types

        self.last_error = None

        user_prompt = (
            f"Nguồn: {article.source_name} (Khu vực nguồn: {article.region})\n"
            f"URL bài viết: {article.url}\n"
            f"Ngày đăng (thô từ HTML): {article.published_date_raw or 'Không rõ'}\n"
            f"Tiêu đề: {article.title}\n"
            f"Danh sách URL tài liệu đính kèm: {json.dumps(article.document_urls, ensure_ascii=False)}\n\n"
            f"=== NỘI DUNG HTML ===\n{article.html_text}"
        )

        try:
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    response_schema=TenderAIResult,
                    temperature=0.1,
                ),
            )
            raw_json = response.text
            if not raw_json:
                return None

            result = TenderAIResult.model_validate_json(raw_json)
            # Đảm bảo giữ nguyên URL gốc và danh sách tài liệu đính kèm đã thu thập
            result.source_url = article.url
            if article.document_urls and not result.document_urls:
                result.document_urls = article.document_urls
            # Tính lại tổng điểm từ breakdown để đảm bảo nhất quán
            result.relevance_score = result.score_breakdown.total()
            return result
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            logger.error("Gemini extraction lỗi tại %s: %s", article.url, self.last_error)
            return None
