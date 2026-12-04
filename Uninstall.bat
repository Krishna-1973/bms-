@echo off
rem Removes the shortcuts, Python environment and settings; asks before deleting your data and the AI models.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\uninstall.ps1" %*
pause
