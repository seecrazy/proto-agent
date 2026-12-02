@echo off
rem 免执行策略垫片：实际逻辑在 start-console.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-console.ps1" %*
exit /b %ERRORLEVEL%
