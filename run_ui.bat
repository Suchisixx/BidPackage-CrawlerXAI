@echo off
cd /d "%~dp0"

REM Nếu Streamlit đã chạy sẵn ở cổng 8501 thì chỉ cần mở trình duyệt
netstat -ano | findstr ":8501 " | findstr "LISTENING" >nul
if %errorlevel%==0 (
    start "" "http://localhost:8501"
    exit /b 0
)

if exist ".venv\Scripts\activate.bat" (
    call ".venv\Scripts\activate.bat"
)
streamlit run app\ui.py --server.port 8501
pause
