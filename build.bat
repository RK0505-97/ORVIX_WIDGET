@echo off
setlocal
cd /d "%~dp0"

if not exist ".build-venv\Scripts\python.exe" (
    python -m venv --without-pip .build-venv
    if errorlevel 1 goto :failed
)

python -m pip --python .build-venv install -r requirements.txt pyinstaller
if errorlevel 1 goto :failed

".build-venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm --onefile --windowed --name MarketWidget main.py
if errorlevel 1 goto :failed
copy /Y symbols.json dist\symbols.json >nul
if errorlevel 1 goto :failed

echo.
echo Build complete: dist\MarketWidget.exe
echo Keep dist\symbols.json beside the executable to configure symbols and URLs.
exit /b 0

:failed
echo.
echo Build failed. Check Python installation and internet access, then try again.
pause
exit /b 1
