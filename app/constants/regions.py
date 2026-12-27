"""
Danh sách địa danh khu vực Miền Nam Việt Nam (nguồn duy nhất dùng chung toàn hệ thống).
Đã cập nhật theo phương án sáp nhập tỉnh/TP năm 2025, đồng thời giữ lại tên tỉnh/địa danh cũ
để không bỏ sót các gói thầu hoặc văn bản hành chính còn dùng tên cũ.
"""

# Bản đồ từ khóa -> tên chuẩn (hậu sáp nhập 2025 + alias địa danh cũ)
PROVINCE_MAP: dict[str, str] = {
    # TP.HCM (mở rộng gồm Bình Dương, Bà Rịa - Vũng Tàu)
    "tp.hcm": "TP.HCM",
    "tp hcm": "TP.HCM",
    "hồ chí minh": "TP.HCM",
    "bình dương": "TP.HCM (Bình Dương)",
    "bà rịa": "TP.HCM (Bà Rịa - Vũng Tàu)",
    "vũng tàu": "TP.HCM (Bà Rịa - Vũng Tàu)",
    # Đồng Nai (mở rộng gồm Bình Phước)
    "đồng nai": "Đồng Nai",
    "bình phước": "Đồng Nai (Bình Phước)",
    # Tây Ninh (mở rộng gồm Long An)
    "tây ninh": "Tây Ninh",
    "long an": "Tây Ninh (Long An)",
    # Cần Thơ (mở rộng gồm Sóc Trăng, Hậu Giang)
    "cần thơ": "Cần Thơ",
    "hậu giang": "Cần Thơ (Hậu Giang)",
    "sóc trăng": "Cần Thơ (Sóc Trăng)",
    # Vĩnh Long (mở rộng gồm Bến Tre, Trà Vinh)
    "vĩnh long": "Vĩnh Long",
    "bến tre": "Vĩnh Long (Bến Tre)",
    "trà vinh": "Vĩnh Long (Trà Vinh)",
    # Đồng Tháp (mở rộng gồm Tiền Giang)
    "đồng tháp": "Đồng Tháp",
    "tiền giang": "Đồng Tháp (Tiền Giang)",
    # An Giang (mở rộng gồm Kiên Giang)
    "an giang": "An Giang",
    "kiên giang": "An Giang (Kiên Giang)",
    # Cà Mau (mở rộng gồm Bạc Liêu)
    "cà mau": "Cà Mau",
    "bạc liêu": "Cà Mau (Bạc Liêu)",
}

SOUTH_PROVINCES: tuple[str, ...] = tuple(PROVINCE_MAP.keys())

SOUTH_VIETNAM_KEYWORDS: tuple[str, ...] = (
    *SOUTH_PROVINCES,
    "miền nam",
    "đồng bằng sông cửu long",
    "đbscl",
    "đông nam bộ",
)


def is_south_or_unknown_location(locations: list | None) -> bool:
    """Giữ các gói thuộc Miền Nam hoặc chưa ghi rõ tỉnh (loại bỏ các tỉnh chắc chắn thuộc Bắc/Trung)."""
    if not locations:
        return True
    prov_names = [
        str(loc.get("provName") or loc if isinstance(loc, str) else loc.get("provName") or "").lower()
        for loc in locations
        if (isinstance(loc, dict) and loc.get("provName")) or (isinstance(loc, str) and loc.strip())
    ]
    if not prov_names:
        return True
    return any(
        any(south in prov for south in SOUTH_PROVINCES)
        for prov in prov_names
    )
