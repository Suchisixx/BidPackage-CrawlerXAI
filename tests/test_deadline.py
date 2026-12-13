from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.validator.deadline import evaluate_deadline

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def test_deadline_4_days_23_hours_is_urgent():
    now = datetime(2026, 11, 16, 10, 0, 0, tzinfo=VN_TZ)
    closing = (now + timedelta(days=4, hours=23)).isoformat()
    days, status = evaluate_deadline(closing, now=now)
    assert days == 4.95
    assert status == "Khẩn cấp"


def test_deadline_exact_5_days_is_eligible():
    now = datetime(2026, 11, 16, 10, 0, 0, tzinfo=VN_TZ)
    closing = (now + timedelta(days=5)).isoformat()
    days, status = evaluate_deadline(closing, now=now)
    assert days == 5.0
    assert status == "Đạt tiêu chí"


def test_deadline_over_7_days_is_high_priority():
    now = datetime(2026, 11, 16, 10, 0, 0, tzinfo=VN_TZ)
    closing = (now + timedelta(days=7, hours=2)).isoformat()
    days, status = evaluate_deadline(closing, now=now)
    assert days == 7.08
    assert status == "Ưu tiên cao"


def test_deadline_expired():
    now = datetime(2026, 11, 16, 10, 0, 0, tzinfo=VN_TZ)
    closing = (now - timedelta(hours=1)).isoformat()
    days, status = evaluate_deadline(closing, now=now)
    assert days == 0.0
    assert status == "Hết hạn"


def test_deadline_missing_or_invalid():
    assert evaluate_deadline(None) == (None, "Chưa xác minh")
    assert evaluate_deadline("không rõ") == (None, "Chưa xác minh")
