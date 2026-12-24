@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0measure_wsl.ps1" %*
pause
