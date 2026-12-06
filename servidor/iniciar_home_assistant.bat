@echo off
cd /d "%~dp0"
set "PY=python"
where python >nul 2>&1 || set "PY=%USERPROFILE%\anaconda3\python.exe"
"%PY%" enviar_home_assistant.py
pause
