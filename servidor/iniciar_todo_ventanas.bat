@echo off
cd /d "%~dp0"
rem Version anterior: cada parte en su propia ventana (util para depurar)
start "1 Glucosa LinkUp" cmd /k iniciar_linkup.bat
timeout /t 20 /nobreak >nul
start "2 S(t) y eventos" cmd /k iniciar_S.bat
timeout /t 10 /nobreak >nul
start "3 Modelo Langevin" cmd /k iniciar_langevin.bat
start "3b Langevin 1 min + pronostico" cmd /k iniciar_langevin1.bat
start "3c Red de S(t)" cmd /k iniciar_red_S.bat
start "4 Servidor celular" cmd /k iniciar_app_celular.bat
start "5 Visualizador PC" cmd /k iniciar_visualizador.bat
if exist ha_config.json start "6 Home Assistant" cmd /k iniciar_home_assistant.bat
echo Todo iniciado. Podes cerrar esta ventana.
