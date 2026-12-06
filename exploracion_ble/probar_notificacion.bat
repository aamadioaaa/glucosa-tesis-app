@echo off
cd /d "%~dp0"
set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"
if not exist "%ADB%" set "ADB=adb"
echo Leyendo el celular, espera unos segundos...
"%ADB%" devices -l > diag_notif_devices.txt 2>&1
"%ADB%" shell pm list packages > diag_notif_paquetes.txt 2>&1
"%ADB%" shell dumpsys notification --noredact > diag_notif_dump.txt 2>&1
type diag_notif_devices.txt
findstr /i "libre abbott" diag_notif_paquetes.txt
echo.
echo Listo.
pause
