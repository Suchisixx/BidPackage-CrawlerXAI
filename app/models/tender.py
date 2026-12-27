from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

CategoryCode = Literal["DTM", "GPMT", "WATER", "AIR", "CLIMATE", "ENV_GENERAL"]
OpportunityType = Literal[
    "INVITATION_TO_BID",
    "REQUEST_FOR_QUOTATION",
    "PROCUREMENT_PLAN",
    "OTHER",
]
VerificationStatus = Literal[
    "VERIFIED_OPEN",
    "NEEDS_REVIEW",
    "EXCLUDED",
    "INSUFFICIENT_DATA",
]
ApprovalDecision = Literal["DUYỆT", "XEM XÉT", "LOẠI", "THIẾU DỮ LIỆU"]


class RawArticle(BaseModel):
    """Dữ liệu thô bóc tách từ HTML hoặc API trước khi qua Extractor."""

    source_id: str
    source_name: str
    priority: int
    region: str
    title: str
    url: str
    published_date_raw: Optional[str] = None
    html_text: str
    document_urls: list[str] = Field(default_factory=list)
    # Các trường có cấu trúc (ưu tiên dùng thẳng khi crawl từ API như Mua sắm công)
    closing_date: Optional[str] = None
    published_date: Optional[str] = None
    budget: Optional[str] = None
    investor: Optional[str] = None
    notify_no: Optional[str] = None
    notify_version: Optional[str] = None
    bid_form: Optional[str] = None
    locations: list[str] = Field(default_factory=list)


class ScoreBreakdown(BaseModel):
    """Chi tiết 5 tiêu chí chấm điểm phù hợp (tổng tối đa 100 điểm)."""

    domain_fit: int = Field(ge=0, le=30, default=0)
    technical_fit: int = Field(ge=0, le=25, default=0)
    capacity_fit: int = Field(ge=0, le=20, default=0)
    feasibility: int = Field(ge=0, le=15, default=0)
    data_reliability: int = Field(ge=0, le=10, default=0)

    def total(self) -> int:
        return (
            self.domain_fit
            + self.technical_fit
            + self.capacity_fit
            + self.feasibility
            + self.data_reliability
        )


class TenderAIResult(BaseModel):
    """Kết quả JSON có cấu trúc trả về từ Gemini."""

    tender_name: Optional[str] = None
    project_name: Optional[str] = None
    category: list[CategoryCode] = Field(default_factory=list)
    opportunity_type: OpportunityType = "OTHER"
    investor: Optional[str] = None
    location: Optional[str] = None
    budget: Optional[str] = None
    published_date: Optional[str] = None
    closing_date: Optional[str] = None
    expertise: list[str] = Field(default_factory=list)
    source_url: str
    document_urls: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    is_excluded: bool = False
    exclusion_reason: Optional[str] = None
    score_breakdown: ScoreBreakdown = Field(default_factory=ScoreBreakdown)
    relevance_score: int = Field(ge=0, le=100, default=0)
    ai_explanation: str = ""
    verification_status: VerificationStatus = "NEEDS_REVIEW"


class TenderMasterRecord(BaseModel):
    """Bản ghi hoàn chỉnh sau khi qua Validator, Deadline, Dedup để lưu vào Excel Master."""

    fingerprint_hash: str
    source_id: str
    source_name: str
    source_priority: int
    region: str

    tender_name: Optional[str] = None
    project_name: Optional[str] = None
    category: list[str] = Field(default_factory=list)
    opportunity_type: str = "OTHER"
    investor: Optional[str] = None
    location: Optional[str] = None
    budget: Optional[str] = None
    published_date: Optional[str] = None
    closing_date: Optional[str] = None

    days_remaining: Optional[float] = None
    deadline_status: str = "Chưa xác minh"

    relevance_score: int = 0
    score_breakdown: ScoreBreakdown = Field(default_factory=ScoreBreakdown)
    approval_decision: ApprovalDecision = "XEM XÉT"
    verification_status: str = "NEEDS_REVIEW"
    is_excluded: bool = False
    exclusion_reason: Optional[str] = None
    rule_notes: str = ""
    ai_explanation: str = ""
    evidence: list[str] = Field(default_factory=list)

    source_url: str
    additional_urls: list[str] = Field(default_factory=list)
    document_urls: list[str] = Field(default_factory=list)
    notify_no: Optional[str] = None
    notify_version: Optional[str] = None
    run_id: Optional[str] = None
    etc_notes: str = ""
    scraped_at: str = Field(
        default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )


class RunSummary(BaseModel):
    """Thống kê một phiên chạy pipeline."""

    started_at: str
    finished_at: str
    sources_scanned: int = 0
    articles_fetched: int = 0
    articles_passed_prefilter: int = 0
    ai_processed: int = 0
    new_records: int = 0
    merged_duplicates: int = 0
    errors: list[str] = Field(default_factory=list)


class RunHistoryEntry(BaseModel):
    """Thông tin một phiên quét để hiển thị & lọc theo từng lần quét trên UI."""

    run_id: str
    started_at: str
    finished_at: str
    sources_scanned: int = 0
    articles_fetched: int = 0
    articles_passed_prefilter: int = 0
    new_records: int = 0
    merged_duplicates: int = 0
    record_fingerprints: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
