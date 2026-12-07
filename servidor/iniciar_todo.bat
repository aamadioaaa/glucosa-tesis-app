@echo off
title Glucosa S(t) - sistema
rem Todo el sistema en esta sola ventana (iniciar_todo_ventanas.bat abre una ventana por parte)
cd /d "%~dp0"
set "PY=python"
where python >nul 2>&1 || set "PY=%USERPROFILE%\anaconda3\python.exe"
"%PY%" sistema.py
pause
