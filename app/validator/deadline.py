from datetime import datetime
from typing import Optional, Tuple
from zoneinfo import ZoneInfo

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def parse_iso_vn(date_str: Optional[str]) -> Optional[datetime]:
    """Parse chuỗi ISO 8601 sang datetime theo múi giờ Asia/Ho_Chi_Minh."""
    if not date_str:
        return None
    try:
        dt = datetime.fromisoformat(str(date_str).strip())
        if dt.tzinfo is None:
            return dt.replace(tzinfo=VN_TZ)
        return dt.astimezone(VN_TZ)
    except ValueError:
        return None


def evaluate_deadline(
    closing_date_str: Optional[str],
    now: Optional[datetime] = None,
) -> Tuple[Optional[float], str]:
    """
    Trả về: (số_ngày_còn_lại_chính_xác, nhãn_trạng_thái)
    Quy tắc: 4 ngày 23 giờ (~4.95 ngày) -> Dưới 5 ngày -> Khẩn cấp (không làm tròn lên).
    """
    closing_dt = parse_iso_vn(closing_date_str)
    if closing_dt is None:
        return None, "Chưa xác minh"

    now_vn = now.astimezone(VN_TZ) if now else datetime.now(VN_TZ)
    delta_seconds = (closing_dt - now_vn).total_seconds()

    if delta_seconds <= 0:
        return 0.0, "Hết hạn"

    exact_days = delta_seconds / 86400.0
    # Cắt phần dư giữ 2 chữ số thập phân (floor), không làm tròn lên
    floored_days = int(exact_days * 100) / 100.0

    if exact_days > 7.0:
        return floored_days, "Ưu tiên cao"
    if exact_days >= 5.0:
        return floored_days, "Đạt tiêu chí"
    return floored_days, "Khẩn cấp"
