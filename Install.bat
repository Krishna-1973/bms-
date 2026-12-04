@echo off
rem Installs everything Building Value Discovery needs (Python, Ollama, the AI models, the app) and starts it.
rem Safe to run again to repair or update. Options are passed through, e.g.
rem   Install.bat -Model qwen3.5:9b -SkipOcr -EnableDemo
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\install.ps1" %*
echo.
pause
