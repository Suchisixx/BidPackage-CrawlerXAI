from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class EnvSettings(BaseSettings):
    """Cấu hình từ biến môi trường / file .env."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    master_excel_path: str = "data/master/ETC_Tender_Master.xlsx"
    google_sheet_id: str = "1MYh6FWbc4U1gK_V_Wdw2XQXY6EVmqfMTZednPsf0SdI"
    google_apps_script_url: str = ""
    google_service_account_file: str = ""
    log_level: str = "INFO"


class GlobalCrawlerSettings(BaseModel):
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    )
    request_timeout: int = 30
    delay_between_requests: float = 1.5
    max_pages_per_source: int = 3


class SourceSelectors(BaseModel):
    item_list: str = "a"
    title: str = "h1, .title"
    content: str = "article, main, .content"
    published_date: str = ".date, time"


class PaginationConfig(BaseModel):
    param: str = "page"
    start: int = 1
    max_pages: int = 2


class SourceConfig(BaseModel):
    id: str
    name: str
    group: str
    priority: int = 1
    enabled: bool = True
    region: str = "Miền Nam"
    base_url: str
    target_urls: list[str] = Field(default_factory=list)
    fetcher_type: Literal["static_html", "playwright_dom", "playwright_api"] = (
        "static_html"
    )
    skip_tender_signal: bool = False
    ssl_verify: bool = True
    pagination: Optional[PaginationConfig] = None
    selectors: SourceSelectors = Field(default_factory=SourceSelectors)
    search_keywords: list[str] = Field(default_factory=list)


class SourcesFile(BaseModel):
    global_settings: GlobalCrawlerSettings = Field(default_factory=GlobalCrawlerSettings)
    sources: list[SourceConfig] = Field(default_factory=list)


class KeywordsConfig(BaseModel):
    tender_signals: list[str] = Field(default_factory=list)
    domain_keywords: dict[str, list[str]] = Field(default_factory=dict)
    hard_exclude_title_keywords: list[str] = Field(default_factory=list)
    negative_title_keywords: list[str] = Field(default_factory=list)
    consulting_markers: list[str] = Field(default_factory=list)


def load_env_settings() -> EnvSettings:
    return EnvSettings()


def load_sources_config(path: Optional[Path] = None) -> SourcesFile:
    cfg_path = path or (BASE_DIR / "config" / "sources.yaml")
    with open(cfg_path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return SourcesFile(**raw)


def load_keywords_config(path: Optional[Path] = None) -> KeywordsConfig:
    cfg_path = path or (BASE_DIR / "config" / "keywords.yaml")
    with open(cfg_path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return KeywordsConfig(**raw)
