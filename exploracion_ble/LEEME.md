# Exploración: leer el sensor sin la nube

Primeros intentos para obtener la señal del Libre 2 Plus directamente del celular. Quedan como registro.

- `capturar_libre.py` + `iniciar_captura_libre.bat`: lectura vía el servidor web local de Juggluco (puerto 17580) por `adb forward`.
- `probar_notificacion.bat`: vuelca las notificaciones del celular para ver si LibreLink publica el valor.
- `bajar_log_bluetooth.bat`: activa el registro *Bluetooth HCI snoop*, graba 12 min y saca un `bugreport` con el log `btsnoop_hci.log`.

## Lo que se vio por Bluetooth (Libre 2 Plus, protocolo "Gen2")
- Servicio de Abbott 0xFDE3. Al conectar hay un intercambio desafío-respuesta (autenticación de sesión).
- Cada minuto llegan 3 notificaciones (20 + 18 + 8 bytes = 46 bytes).
- Los 2 primeros bytes (little-endian) son un contador en claro: **minutos desde el inicio del sensor**.
- El resto está cifrado. El protocolo Gen2 no está documentado públicamente, así que la glucosa se tomó de LibreLinkUp (ver `servidor/capturar_linkup.py`).

> El bugreport y los registros contienen datos privados del celular: no se suben al repositorio.
