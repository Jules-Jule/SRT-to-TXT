@echo off
cd /d "%~dp0"
where python >nul 2>&1
if %errorlevel%==0 (
    python srt_cleaner_gui_v3.py
) else (
    py -3 srt_cleaner_gui_v3.py
)
if %errorlevel% neq 0 (
    echo.
    echo [ERROR] Khong the khoi dong ung dung. Vui long kiem tra Python 3 da duoc cai dat.
    pause
)
