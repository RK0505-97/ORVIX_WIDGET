@echo off
cd /d "%~dp0"
python -c "import websockets" >nul 2>nul
if errorlevel 1 (
    echo Installing the WebSocket client dependency...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Could not install requirements. Check Python and internet access.
        pause
        exit /b 1
    )
)
python main.py
