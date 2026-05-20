@echo off
title LAN Chat Client
echo ==========================================
echo   Starting LAN Chat Client...
echo ==========================================
cd /d "%~dp0client"
python gui.py %*
pause
