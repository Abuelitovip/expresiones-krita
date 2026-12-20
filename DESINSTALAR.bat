@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0herramientas\lanzar.ps1" --desinstalar %*
echo.
pause
