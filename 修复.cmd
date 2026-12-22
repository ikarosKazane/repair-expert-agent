@echo off
chcp 65001 >nul
setlocal
set "REPAIR_ROOT=%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0app\fix-runner\Invoke-PendingFix.ps1" %*
set "REPAIR_EXIT=%ERRORLEVEL%"
echo.
if not "%REPAIR_EXIT%"=="0" echo 修复未执行或未成功（退出码 %REPAIR_EXIT%）。
pause
exit /b %REPAIR_EXIT%