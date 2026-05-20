@echo off
title LAN Chat Server
echo ==========================================
echo   Starting LAN Chat Server...
echo ==========================================
cd /d "%~dp0server"
python server.py %*
pause
