@echo off
cd /d "%~dp0"
py -m pip install --upgrade pyinstaller
py -m PyInstaller --noconfirm --onefile --windowed --name Blink --add-data "qrcode.min.js;." blink.pyw
echo.
if exist dist\Blink.exe (echo Done. Blink.exe is in the dist folder.) else (echo Build failed. Screenshot this window.)
pause
