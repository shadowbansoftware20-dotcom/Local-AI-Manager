@echo off
title SHADOWBAN - Local AI Manager
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install Python 3.10+ and enable Add Python to PATH.
    pause
    exit /b 1
)
python app.py
if errorlevel 1 pause
