@echo off
rem Starts Building Value Discovery (icon in the notification area) and opens it in its own desktop window.
rem Start.bat -Console shows the server output in this window instead.  Start.bat -Port 8010 uses another port.
if /i "%~1"=="-Console" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\start.ps1" %*
) else (
  start "" powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0installer\start.ps1" %*
)
