@echo off
cd /d "%~dp0"
set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"
if not exist "%ADB%" set "ADB=adb"
if not exist captura_bt mkdir captura_bt
set "LOG=captura_bt\pasos.txt"
echo === %date% %time% === > "%LOG%"
"%ADB%" devices >> "%LOG%" 2>&1

echo [1/4] Activando el registro Bluetooth HCI en modo completo...
"%ADB%" shell setprop persist.bluetooth.btsnooplogmode full >> "%LOG%" 2>&1
"%ADB%" shell settings put secure bluetooth_hci_log 1 >> "%LOG%" 2>&1
echo modo actual: >> "%LOG%"
"%ADB%" shell getprop persist.bluetooth.btsnooplogmode >> "%LOG%" 2>&1

echo [2/4] Reiniciando el Bluetooth del celular para que empiece a grabar...
"%ADB%" shell cmd bluetooth_manager disable >> "%LOG%" 2>&1
timeout /t 5 /nobreak >nul
"%ADB%" shell cmd bluetooth_manager enable >> "%LOG%" 2>&1
echo inicio grabacion %time% >> "%LOG%"

echo [3/4] Grabando 12 minutos. Deja LibreLink abierto y anota 2 o 3 valores con su hora.
timeout /t 720 /nobreak
echo fin grabacion %time% >> "%LOG%"

echo [4/4] Generando bugreport (1 a 3 minutos)...
"%ADB%" bugreport captura_bt\bugreport.zip >> "%LOG%" 2>&1
dir captura_bt >> "%LOG%"
type "%LOG%"
echo.
echo Listo.
pause
