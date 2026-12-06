"""
Captura continua de lecturas de un FreeStyle Libre 2 Plus via Juggluco,
con el celular conectado por USB a la PC (Windows).

Requisitos en el celular:
  - Juggluco recibiendo el sensor por Bluetooth.
  - Juggluco > Ajustes > Web server activado (puerto 17580, local).
  - Depuracion USB activada y la PC autorizada.

Uso:  python capturar_libre.py
Salida: libre_capturas.csv (se agrega, sin duplicados)
"""
import csv
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

PUERTO = 17580
INTERVALO_S = 60
DIAS_HISTORIAL_INICIAL = 15
CSV_SALIDA = "libre_capturas.csv"
CAMPOS = ["sensor_id", "nr", "unix_time", "fecha_local", "tz",
          "min_desde_inicio", "glucosa", "linea_cruda", "capturado_en"]


def buscar_adb():
    candidato = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                             "Android", "Sdk", "platform-tools", "adb.exe")
    if os.path.isfile(candidato):
        return candidato
    en_path = shutil.which("adb")
    if en_path:
        return en_path
    sys.exit("No encuentro adb. Instala Android SDK Platform-Tools o agregalo al PATH.")


def preparar_forward(adb):
    r = subprocess.run([adb, "devices"], capture_output=True, text=True)
    lineas = [l for l in r.stdout.splitlines()[1:] if l.strip()]
    if not any(l.endswith("\tdevice") for l in lineas):
        sys.exit("No hay celular autorizado:\n" + r.stdout)
    subprocess.run([adb, "forward", f"tcp:{PUERTO}", f"tcp:{PUERTO}"], check=True)


def pedir_historial(desde_unix):
    url = f"http://127.0.0.1:{PUERTO}/x/history?starttime={int(desde_unix)}"
    with urllib.request.urlopen(url, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parsear(texto):
    filas = []
    for linea in texto.splitlines():
        partes = linea.split()
        if len(partes) < 7 or not partes[2].isdigit():
            continue  # encabezados u otras lineas
        filas.append({
            "sensor_id": partes[0], "nr": partes[1], "unix_time": int(partes[2]),
            "fecha_local": partes[3], "tz": partes[4],
            "min_desde_inicio": partes[5], "glucosa": partes[6],
            "linea_cruda": linea.strip(),
            "capturado_en": datetime.now().isoformat(timespec="seconds"),
        })
    return filas


def ultimo_guardado():
    if not os.path.isfile(CSV_SALIDA):
        return None
    ultimo = None
    with open(CSV_SALIDA, newline="", encoding="utf-8") as f:
        for fila in csv.DictReader(f):
            t = int(fila["unix_time"])
            ultimo = t if ultimo is None else max(ultimo, t)
    return ultimo


def guardar(filas):
    nuevo = not os.path.isfile(CSV_SALIDA)
    with open(CSV_SALIDA, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        if nuevo:
            w.writeheader()
        w.writerows(filas)


def main():
    adb = buscar_adb()
    preparar_forward(adb)
    ultimo = ultimo_guardado()
    if ultimo is None:
        ultimo = time.time() - DIAS_HISTORIAL_INICIAL * 86400
    print(f"Capturando desde {datetime.fromtimestamp(ultimo)} -> {CSV_SALIDA}")
    while True:
        try:
            filas = [f for f in parsear(pedir_historial(ultimo + 1))
                     if f["unix_time"] > ultimo]
            if filas:
                guardar(filas)
                ultimo = max(f["unix_time"] for f in filas)
                u = filas[-1]
                print(f"{u['fecha_local']}  {u['glucosa']}  (+{len(filas)})")
        except Exception as e:  # cable desconectado, Juggluco cerrado, etc.
            print(f"[{datetime.now():%H:%M:%S}] error: {e}; reintento forward")
            try:
                preparar_forward(adb)
            except SystemExit as se:
                print(se)
        time.sleep(INTERVALO_S)


if __name__ == "__main__":
    main()
