@echo off
cd /d "%~dp0"
set "PY=python"
where python >nul 2>&1 || set "PY=%USERPROFILE%\anaconda3\python.exe"
"%PY%" inspeccionar_nutriconsistnet.py
pause
