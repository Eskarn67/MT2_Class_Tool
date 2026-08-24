@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
    echo Python 3 was not found.
    echo Install 64-bit Python from https://www.python.org/downloads/windows/
    echo Enable "Add Python to PATH", then run this file again.
    pause
    exit /b 1
)

echo Installing build dependencies...
py -3 -m pip install --upgrade Pillow PyInstaller
if errorlevel 1 goto :failed

echo Building standalone Windows executable...
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name MT2ClassTool ^
  --collect-all PIL ^
  --hidden-import tkinter ^
  --add-data "mt2_core.py;." ^
  --add-data "icon_assets.py;." ^
  --add-data "MT2_Icon_Catalog.csv;." ^
  --add-data "LLM_GUIDE.md;." ^
  MT2ClassTool.pyw
if errorlevel 1 goto :failed

echo Building standalone icon tagger...
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name MT2IconTagger ^
  --collect-all PIL ^
  --hidden-import tkinter ^
  --add-data "mt2_core.py;." ^
  --add-data "icon_assets.py;." ^
  --add-data "MT2_Icon_Catalog.csv;." ^
  MT2IconTagger.pyw
if errorlevel 1 goto :failed

echo.
echo Build complete:
echo %CD%\dist\MT2ClassTool.exe
echo %CD%\dist\MT2IconTagger.exe
pause
exit /b 0

:failed
echo.
echo Build failed. Review the error above.
pause
exit /b 1
