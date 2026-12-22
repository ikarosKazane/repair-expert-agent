@echo off
chcp 65001 >nul
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0launcher\Start-Repair.ps1" %*
set "REPAIR_EXIT=%ERRORLEVEL%"
echo.
if not "%REPAIR_EXIT%"=="0" echo 电脑维修专家未启动或异常退出（退出码 %REPAIR_EXIT%）。
if not "%REPAIR_NO_PAUSE%"=="1" pause
exit /b %REPAIR_EXIT%