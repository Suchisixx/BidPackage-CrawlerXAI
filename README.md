# BidPackage-CrawlerXAI (ETC AI Tender Intelligence – South Edition)

Hệ thống tự động thu thập, phân loại, chấm điểm và tổng hợp các gói thầu **tư vấn môi trường** (ĐTM, GPMT, môi trường nước, không khí, biến đổi khí hậu, tư vấn môi trường tổng hợp) tại khu vực **Miền Nam Việt Nam** cho Công ty ETC.

## Cài đặt nhanh

1. Tạo và kích hoạt môi trường ảo Python (`>= 3.11`), cài đặt thư viện:
   ```powershell
   python -m venv .venv
   .venv\Scripts\pip.exe install -r requirements.txt
   .venv\Scripts\playwright.exe install chromium
   ```
2. Sao chép `.env.example` thành `.env` và điền thông tin cấu hình:
   ```powershell
   copy .env.example .env
   ```
3. Chạy giao diện Streamlit hoặc CLI:
   ```powershell
   .venv\Scripts\streamlit.exe run app\ui.py
   # Hoặc chạy CLI:
   .venv\Scripts\python.exe -m app.main
   ```

## Kiểm thử & Đánh giá

```powershell
.venv\Scripts\python.exe -m pytest -v tests/
```

## Lưu ý bảo mật (Google Apps Script)

- Không commit file `.env` hoặc đưa URL Web App / API key thật vào `.env.example`.
- Nếu URL Google Apps Script Web App trước đây từng bị lộ trong lịch sử cấu hình, bạn **bắt buộc phải vào Extensions → Apps Script → Deploy → Manage deployments → tạo New deployment** (hoặc Archive deployment cũ và deploy bản mới) để vô hiệu hóa URL cũ và cập nhật URL mới vào `.env`.
