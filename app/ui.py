import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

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
        max-width: 1440px;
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


def _fmt_display_date_only(iso_str: str | None) -> str:
    dt = parse_iso_vn(iso_str)
    if dt is not None:
        return dt.strftime("%d/%m/%Y")
    return (iso_str or "")[:10] or "—"


# --- HEADER & ACTION BUTTONS ---
head_left, b_push, b_open, b_dl = st.columns([3.2, 1.1, 1.1, 1.0], vertical_alignment="center")
with head_left:
    st.markdown("### 🌿 ETC Tender Intelligence")
    st.caption("Quản lý theo từng lần quét • Kiểm soát chi tiết gói thầu • Đồng bộ Excel & Google Sheets")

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

# --- LOAD LỊCH SỬ CÁC LẦN QUÉT ---
all_master_records = storage.load_existing_records()
run_history = storage.load_run_history()

if push_gs_btn:
    if not all_master_records:
        st.warning("Chưa có dữ liệu để đẩy lên Google Sheet.")
    else:
        try:
            msg = sync_to_google_sheets(
                all_master_records,
                sheet_id=env.google_sheet_id,
                apps_script_url=env.google_apps_script_url,
                service_account_file=env.google_service_account_file,
            )
            st.success(msg)
        except Exception as exc:
            st.error(f"Không thể đẩy lên Google Sheet: {exc}")

# --- TABS ---
tab_runs, tab_sources = st.tabs(["🕒 Theo từng lần quét", "🗂️ Nguồn & Nhật ký"])

with tab_runs:
    # Tạo danh sách lựa chọn các phiên quét
    run_options: list[str] = []
    run_labels: dict[str, str] = {}

    for h in run_history:
        run_options.append(h.run_id)
        cnt_total = len(h.record_fingerprints)
        run_labels[h.run_id] = (
            f"🕒 Lần quét {h.started_at} — {cnt_total} gói "
            f"(+{h.new_records} mới, {h.merged_duplicates} trùng)"
        )

    legacy_records = storage.get_records_for_run("LEGACY")
    if legacy_records:
        run_options.append("LEGACY")
        run_labels["LEGACY"] = f"📦 Dữ liệu trước đây (chưa chia phiên) — {len(legacy_records)} gói"

    run_options.append("ALL")
    run_labels["ALL"] = f"🌐 Tất cả các lần quét (Master) — {len(all_master_records)} gói"

    selected_run_id = st.selectbox(
        "Chọn lần quét để xem & kiểm soát các gói tin thu được",
        options=run_options,
        index=0,
        format_func=lambda rid: run_labels.get(rid, rid),
    )

    session_records = storage.get_records_for_run(selected_run_id)
    selected_entry = next((h for h in run_history if h.run_id == selected_run_id), None)

    # KPI Cards cho đúng lần quét đang chọn
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Gói trong phiên", len(session_records))
    k2.metric("Đã DUYỆT", sum(1 for r in session_records if r.approval_decision == "DUYỆT"))
    k3.metric("XEM XÉT", sum(1 for r in session_records if r.approval_decision == "XEM XÉT"))
    k4.metric("Mới (Còn hạn)", sum(1 for r in session_records if get_simple_status(r.closing_date) == "Mới"))

    if selected_entry is not None:
        st.caption(
            f"Quét **{selected_entry.sources_scanned}** nguồn • "
            f"Thu **{selected_entry.articles_fetched}** bài HTML • "
            f"Đạt pre-filter **{selected_entry.articles_passed_prefilter}** bài • "
            f"Hoàn tất lúc `{selected_entry.finished_at}`"
        )

    # Bộ lọc trong phiên quét
    f1, f2, f3 = st.columns([2.2, 1.8, 1.0], vertical_alignment="bottom")
    with f1:
        search_text = st.text_input(
            "Tìm trong lần quét",
            placeholder="Tìm theo tên dự án, nhà thầu, địa điểm...",
            label_visibility="collapsed",
        )
    with f2:
        decision_filter = st.pills(
            "Quyết định",
            options=["DUYỆT", "XEM XÉT", "THIẾU DỮ LIỆU", "LOẠI"],
            default=["DUYỆT", "XEM XÉT", "THIẾU DỮ LIỆU", "LOẠI"],
            selection_mode="multi",
            label_visibility="collapsed",
        )
    with f3:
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
        for r in session_records
        if r.approval_decision in (decision_filter or [])
        and get_simple_status(r.closing_date) in (status_filter or [])
        and (
            not q
            or q in (r.tender_name or "").lower()
            or q in (r.investor or r.source_name).lower()
            or q in (r.location or "").lower()
        )
    ]

    if filtered:
        df = pd.DataFrame(
            [
                {
                    "STT": idx,
                    "Quyết định": r.approval_decision,
                    "Điểm": r.relevance_score,
                    "Tên dự án": r.tender_name or "",
                    "Nhà thầu": r.investor or r.source_name,
                    "Thời gian đăng": _fmt_display_date_only(r.published_date),
                    "Hạn nộp": _fmt_display_date_only(r.closing_date),
                    "Trạng thái": get_simple_status(r.closing_date),
                    "Link": r.source_url,
                }
                for idx, r in enumerate(filtered, start=1)
            ]
        )

        event = st.dataframe(
            df,
            use_container_width=True,
            hide_index=True,
            height=380,
            on_select="rerun",
            selection_mode="single-row",
            column_config={
                "STT": st.column_config.NumberColumn("STT", width="small"),
                "Quyết định": st.column_config.TextColumn("Quyết định", width="small"),
                "Điểm": st.column_config.ProgressColumn(
                    "Điểm", min_value=0, max_value=100, format="%d", width="small"
                ),
                "Tên dự án": st.column_config.TextColumn("Tên dự án", width="large"),
                "Trạng thái": st.column_config.TextColumn("Trạng thái", width="small"),
                "Link": st.column_config.LinkColumn("Link", display_text="Mở bài", width="small"),
            },
        )

        # Khung kiểm soát chi tiết gói thầu khi click vào dòng
        selected_rows = event.selection.rows if event and event.selection else []
        detail_idx = selected_rows[0] if selected_rows else 0
        item = filtered[detail_idx]

        st.markdown("---")
        st.markdown(f"#### 🔍 Kiểm soát chi tiết gói #{detail_idx + 1}: {item.tender_name}")
        c_left, c_right = st.columns([1.8, 1.2])
        with c_left:
            st.markdown(
                f"**Quyết định:** `{item.approval_decision}` • "
                f"**Điểm:** `{item.relevance_score}/100` • "
                f"**Lĩnh vực:** `{', '.join(item.category) or 'Chưa rõ'}`"
            )
            bd = item.score_breakdown
            st.caption(
                f"Chi tiết điểm — Lĩnh vực: **{bd.domain_fit}/30** | "
                f"Kỹ thuật: **{bd.technical_fit}/25** | "
                f"Năng lực: **{bd.capacity_fit}/20** | "
                f"Khả thi: **{bd.feasibility}/15** | "
                f"Độ tin cậy: **{bd.data_reliability}/10**"
            )
            if item.exclusion_reason:
                st.error(f"**Lý do loại:** {item.exclusion_reason}")
            if item.rule_notes:
                st.info(f"**Ghi chú quy tắc:** {item.rule_notes}")
            if item.ai_explanation:
                st.markdown(f"**Nhận xét hệ thống:** {item.ai_explanation}")
            if item.evidence:
                st.markdown("**Bằng chứng trích từ bài viết:**")
                for ev in item.evidence:
                    st.markdown(f"> {ev}")
        with c_right:
            st.markdown(f"**Nhà thầu / CĐT:** {item.investor or item.source_name}")
            st.markdown(f"**Địa điểm:** {item.location or 'Chưa rõ'}")
            st.markdown(f"**Ngân sách:** {item.budget or 'Chưa công bố'}")
            st.markdown(f"**Mã TBMT:** {item.notify_no or '—'} (v{item.notify_version or '00'})")
            st.markdown(f"**Nguồn:** {item.source_name}")
            st.markdown(f"🔗 [Mở đúng bài đăng chi tiết]({item.source_url})")
            if item.document_urls:
                st.markdown("**Tài liệu đính kèm:**")
                for d_url in item.document_urls:
                    st.markdown(f"- [{Path(d_url).name or 'Tài liệu'}]({d_url})")
    else:
        st.info(
            "Không có gói nào trong phiên quét này (hoặc không khớp bộ lọc). "
            "Nhấn **🚀 Chạy Quét Ngay** ở thanh bên trái để tạo một lần quét mới."
        )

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
        st.markdown("#### Nhật ký phiên quét vừa chạy")
        st.code("\n".join(st.session_state["last_logs"]), language="text")
