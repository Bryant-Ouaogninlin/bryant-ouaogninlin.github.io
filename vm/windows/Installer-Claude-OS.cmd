@echo off
rem Double-clique ce fichier pour installer Claude OS sur Windows.
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer.ps1" %*
echo.
pause
