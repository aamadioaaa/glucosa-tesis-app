@echo off
cd /d "%~dp0"
set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"
if not exist "%ADB%" set "ADB=adb"
set "LOG=diagnostico_libre.txt"
echo === %date% %time% === > "%LOG%"
echo --- adb usado: %ADB% >> "%LOG%"
echo --- adb devices >> "%LOG%"
"%ADB%" devices -l >> "%LOG%" 2>&1
echo --- apps relacionadas (juggluco / libre / xdrip) >> "%LOG%"
"%ADB%" shell pm list packages 2>&1 | findstr /i "juggluco libre xdrip abbott" >> "%LOG%"
echo --- forward 17580 >> "%LOG%"
"%ADB%" forward tcp:17580 tcp:17580 >> "%LOG%" 2>&1
echo --- prueba servidor Juggluco (sgv.json) >> "%LOG%"
curl -s -m 10 "http://127.0.0.1:17580/sgv.json?count=3" >> "%LOG%" 2>&1
echo. >> "%LOG%"
echo --- python >> "%LOG%"
set "PY=python"
where python >nul 2>&1 || set "PY=%USERPROFILE%\anaconda3\python.exe"
"%PY%" --version >> "%LOG%" 2>&1
type "%LOG%"
echo.
echo ===== Iniciando captura (cerrar la ventana para detener) =====
"%PY%" capturar_libre.py
pause
