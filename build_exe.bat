@echo off
setlocal
title SHADOWBAN - Build Local AI Manager
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install Python 3.10+ and enable Add Python to PATH.
    pause
    exit /b 1
)

set /p VER=<VERSION
set APPNAME=SHADOWBAN Local AI Manager
set ZIPNAME=SHADOWBAN_Local_AI_Manager_v%VER%_Windows.zip

echo.
echo === 1/4  Running the automated tests ===
python -m unittest discover -s tests
if errorlevel 1 (
    echo.
    echo Tests FAILED. Build stopped - nothing was built.
    pause
    exit /b 1
)

echo.
echo === 2/4  Installing PyInstaller (build tool only) ===
python -m pip install --upgrade -r requirements-build.txt
if errorlevel 1 (
    echo Could not install PyInstaller.
    pause
    exit /b 1
)

echo.
echo === 3/4  Building "%APPNAME%" v%VER% ===
python -m PyInstaller --noconfirm --clean --windowed ^
    --name "%APPNAME%" ^
    --icon "assets\icon.ico" ^
    --add-data "assets\icon.png;assets" ^
    --add-data "assets\icon.ico;assets" ^
    --add-data "assets\logo_small.png;assets" ^
    app.py
if errorlevel 1 (
    echo Build FAILED.
    pause
    exit /b 1
)

echo.
echo === 4/4  Zipping for release ===
powershell -NoProfile -Command "Compress-Archive -Path 'dist\%APPNAME%' -DestinationPath 'dist\%ZIPNAME%' -Force"
if errorlevel 1 (
    echo Could not create the zip.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo  Done!
echo  App:  dist\%APPNAME%\%APPNAME%.exe
echo  Zip:  dist\%ZIPNAME%
echo.
echo  SHA-256 of the zip (paste this into the release notes):
certutil -hashfile "dist\%ZIPNAME%" SHA256 | findstr /v ":"
echo ============================================================
pause
