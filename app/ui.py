import importlib
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import app.storage.excel_master as _excel_mod
import app.storage.gsheets_sync as _gs_mod

importlib.reload(_excel_mod)
importlib.reload(_gs_mod)

from app.config import load_env_settings, load_sources_config
from app.pipeline import TenderPipeline
from app.storage.excel_master import ExcelMasterStorage, get_simple_status
from app.storage.gsheets_sync import sync_to_google_sheets
from app.validator.deadline import parse_iso_vn

st.set_page_config(
    page_title="ETC AI Tender Intelligence",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .block-container {
        padding-top: 3.2rem;
        padding-bottom: 1.5rem;
        max-width: 1400px;
    }
    div[data-testid="stMetric"] {
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(255, 255, 255, 0.09);
        border-radius: 10px;
        padding: 10px 14px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

env = load_env_settings()
sources_cfg = load_sources_config()
excel_path = Path(env.master_excel_path)
if not excel_path.is_absolute():
    excel_path = ROOT_DIR / excel_path
storage = ExcelMasterStorage(excel_path)
gsheet_url = f"https://docs.google.com/spreadsheets/d/{env.google_sheet_id}/edit"

GROUP_LABELS = {
    "GROUP_1_OFFICIAL": "Nhóm 1: Cơ quan Nhà nước",
    "GROUP_2_AGGREGATOR": "Nhóm 2: Cổng tổng hợp",
    "GROUP_3_INVESTOR": "Nhóm 3: Chủ đầu tư / KCN",
}


def _fmt_display_dt(iso_str: str | None) -> str:
    dt = parse_iso_vn(iso_str)
    if dt is not None:
        return dt.strftime("%d/%m/%Y %H:%M")
    return iso_str or "—"


def _fmt_display_date_only(iso_str: str | None) -> str:
    dt = parse_iso_vn(iso_str)
    if dt is not None:
        return dt.strftime("%d/%m/%Y")
    return (iso_str or "")[:10] or "—"


# --- HEADER & ACTION BUTTONS ---
head_left, b_push, b_open, b_dl = st.columns([3.2, 1.1, 1.1, 1.0], vertical_alignment="center")
with head_left:
    st.markdown("### 🌿 ETC Tender Intelligence")
    st.caption("Thu thập gói thầu tư vấn môi trường Miền Nam • Tự động phân loại Cũ / Mới")

with b_push:
    push_gs_btn = st.button("☁️ Đẩy lên Sheet", use_container_width=True)

with b_open:
    st.link_button("📄 Mở Google Sheet", gsheet_url, use_container_width=True)

with b_dl:
    if excel_path.exists():
        with open(excel_path, "rb") as f:
            st.download_button(
                "📥 Tải Excel",
                data=f.read(),
                file_name=excel_path.name,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
    else:
        st.button("📥 Tải Excel", disabled=True, use_container_width=True)

# --- SIDEBAR ---
with st.sidebar:
    st.markdown("#### ⚙️ Điều khiển quét")
    all_sources = sources_cfg.sources
    default_ids = [s.id for s in all_sources if s.enabled]

    scan_mode = st.radio(
        "Nguồn quét",
        options=["Mặc định", "Tất cả", "Tuỳ chọn"],
        horizontal=True,
    )

    if scan_mode == "Mặc định":
        selected_ids = default_ids
        st.caption(f"Đang chọn **{len(selected_ids)}** nguồn mặc định.")
    elif scan_mode == "Tất cả":
        selected_ids = [s.id for s in all_sources]
        st.caption(f"Đang chọn toàn bộ **{len(selected_ids)}** nguồn.")
    else:
        selected_ids = []
        for grp_key, grp_label in GROUP_LABELS.items():
            grp_sources = [s for s in all_sources if s.group == grp_key]
            if not grp_sources:
                continue
            with st.expander(grp_label, expanded=(grp_key == "GROUP_1_OFFICIAL")):
                for s in grp_sources:
                    if st.checkbox(s.name, value=s.enabled, key=f"src_chk_{s.id}"):
                        selected_ids.append(s.id)

    max_articles = st.slider("Số bài tối đa / nguồn", 5, 50, 20, step=5)
    use_ai = st.toggle(
        "Dùng Gemini AI",
        value=False,
        help="Tắt = dùng Quy tắc + Regex (nhanh, ổn định). Bật = dùng Gemini + fallback Quy tắc.",
    )
    auto_push_gs = st.checkbox(
        "Tự động đẩy lên Google Sheet",
        value=bool(env.google_apps_script_url or env.google_service_account_file),
    )
    run_btn = st.button(
        "🚀 Chạy Quét Ngay",
        type="primary",
        use_container_width=True,
        disabled=(len(selected_ids) == 0),
    )

# --- CHẠY QUÉT ---
if run_btn:
    with st.status("Đang quét các nguồn đã chọn...", expanded=True) as status_box:
        log_placeholder = st.empty()
        logs: list[str] = []

        def _on_progress(msg: str) -> None:
            logs.append(msg)
            log_placeholder.code("\n".join(logs[-10:]), language="text")

        pipeline = TenderPipeline(master_path=excel_path, progress_cb=_on_progress)
        summary, synced_records = pipeline.run(
            source_ids=selected_ids,
            max_articles_per_source=max_articles,
            use_ai=use_ai,
        )
        st.session_state["last_logs"] = logs
        status_box.update(
            label=f"Hoàn tất: +{summary.new_records} mới, {summary.merged_duplicates} trùng đã gộp",
            state="complete",
            expanded=False,
        )

    if auto_push_gs and synced_records:
        try:
            msg = sync_to_google_sheets(
                synced_records,
                sheet_id=env.google_sheet_id,
                apps_script_url=env.google_apps_script_url,
                service_account_file=env.google_service_account_file,
            )
            st.success(msg)
        except Exception as exc:
            st.error(f"Lỗi đồng bộ Google Sheets: {exc}")

    if summary.errors:
        with st.expander(f"⚠️ {len(summary.errors)} cảnh báo/lỗi"):
            for err in summary.errors:
                st.warning(err)

# --- LOAD DỮ LIỆU ---
records = storage.load_existing_records()

if push_gs_btn:
    if not records:
        st.warning("Chưa có dữ liệu để đẩy lên Google Sheet.")
    else:
        try:
            msg = sync_to_google_sheets(
                records,
                sheet_id=env.google_sheet_id,
                apps_script_url=env.google_apps_script_url,
                service_account_file=env.google_service_account_file,
            )
            st.success(msg)
        except Exception as exc:
            st.error(f"Không thể đẩy lên Google Sheet: {exc}")
            with st.expander("Hướng dẫn kết nối nhanh Google Sheet (1 phút)", expanded=True):
                st.markdown(
                    f"""
                    1. Bấm nút **📄 Mở Google Sheet** ở góc trên bên phải.
                    2. Vào **Tiện ích mở rộng (Extensions) → Apps Script**, dán nội dung file `scripts/google_apps_script.gs`.
                    3. Nhấn **Deploy → New deployment → Web app** (*Who has access: Anyone*), copy URL dán vào `GOOGLE_APPS_SCRIPT_URL=` trong file `.env`.
                    """
                )

# --- KPI CARDS ---
total_cnt = len(records)
new_cnt = sum(1 for r in records if get_simple_status(r.closing_date) == "Mới")
old_cnt = sum(1 for r in records if get_simple_status(r.closing_date) == "Cũ")

k1, k2, k3, k4 = st.columns(4)
k1.metric("Tổng dự án", total_cnt)
k2.metric("Mới (Còn hạn)", new_cnt)
k3.metric("Cũ (Quá hạn)", old_cnt)
k4.metric("Nguồn đang chọn", len(selected_ids))

st.write("")

# --- TABS ---
tab_list, tab_sources = st.tabs(["📋 Danh sách dự án", "🗂️ Nguồn & Nhật ký"])

with tab_list:
    f1, f2 = st.columns([3.5, 1.2], vertical_alignment="bottom")
    with f1:
        search_text = st.text_input(
            "Tìm nhanh",
            placeholder="Nhập tên dự án hoặc nhà thầu...",
            label_visibility="collapsed",
        )
    with f2:
        status_filter = st.pills(
            "Trạng thái",
            options=["Mới", "Cũ"],
            default=["Mới", "Cũ"],
            selection_mode="multi",
            label_visibility="collapsed",
        )

    q = (search_text or "").strip().lower()
    filtered = [
        r
        for r in records
        if get_simple_status(r.closing_date) in (status_filter or [])
        and (
            not q
            or q in (r.tender_name or "").lower()
            or q in (r.investor or r.source_name).lower()
        )
    ]

    if filtered:
        df = pd.DataFrame(
            [
                {
                    "STT": idx,
                    "Tên dự án": r.tender_name or "",
                    "Nhà thầu": r.investor or r.source_name,
                    "Thời gian đăng": _fmt_display_date_only(r.published_date),
                    "Thời hạn nộp hồ sơ thầu": _fmt_display_date_only(r.closing_date),
                    "Link chi tiết bài đăng": r.source_url,
                    "Trạng thái": get_simple_status(r.closing_date),
                    "Thời gian quét": _fmt_display_date_only(r.scraped_at),
                }
                for idx, r in enumerate(filtered, start=1)
            ]
        )
        st.dataframe(
            df,
            use_container_width=True,
            hide_index=True,
            height=480,
            column_config={
                "STT": st.column_config.NumberColumn("STT", width="small"),
                "Tên dự án": st.column_config.TextColumn("Tên dự án", width="large"),
                "Link chi tiết bài đăng": st.column_config.LinkColumn(
                    "Link chi tiết bài đăng", display_text="Mở bài viết", width="small"
                ),
                "Trạng thái": st.column_config.TextColumn("Trạng thái", width="small"),
                "Thời gian quét": st.column_config.TextColumn("Thời gian quét", width="small"),
            },
        )
    else:
        st.info("Chưa có dữ liệu khớp bộ lọc. Nhấn **🚀 Chạy Quét Ngay** ở thanh bên trái để bắt đầu.")

with tab_sources:
    src_df = pd.DataFrame(
        [
            {
                "Mã": s.id,
                "Tên nguồn": s.name,
                "Nhóm": GROUP_LABELS.get(s.group, s.group),
                "Khu vực": s.region,
                "Kiểu quét": s.fetcher_type,
                "Mặc định": "✅" if s.enabled else "⏸️",
            }
            for s in all_sources
        ]
    )
    st.dataframe(src_df, use_container_width=True, hide_index=True)
    if "last_logs" in st.session_state:
        st.markdown("#### Nhật ký phiên quét gần nhất")
        st.code("\n".join(st.session_state["last_logs"]), language="text")
