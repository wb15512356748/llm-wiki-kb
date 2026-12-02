@echo off
chcp 65001 >nul
setlocal
title LLM KB Kit Installer
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set RC=%ERRORLEVEL%
echo.
if not "%KB_NO_PAUSE%"=="1" pause
endlocal
exit /b %RC%
