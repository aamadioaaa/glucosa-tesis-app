"""
Genera datos de glucosa SINTETICOS con el mismo formato que la captura real, para probar
el sistema sin sensor ni cuenta de LibreLinkUp. No contiene datos de ninguna persona.

    python generar_datos_sinteticos.py              -> 3 dias que terminan ahora, en ../servidor
    python generar_datos_sinteticos.py --dias 5 --destino .  --semilla 7

Archivos que escribe (los mismos que lee el resto del sistema):
    libreview_sensor.csv   historial de 15 min (como la exportacion de LibreView)
    linkup_grafico.csv     ultimas 12 h cada 15 min (como el grafico de LibreLinkUp)
    linkup_actual.csv      ultimas 6 h cada 1 min (como la lectura "actual" de LibreLinkUp)

Modelo: nivel basal + efecto alba (madrugada) + comidas con respuesta gamma + caminatas que
bajan la glucosa + ruido correlacionado; el historial de 15 min es la media centrada de 15
lecturas de 1 min (como se observo en el sensor real). Valores redondeados a mg/dL enteros.
"""
import argparse, csv, os
from datetime import datetime, timedelta, timezone
import numpy as np

SN = "SINTETICO01"
ZONA = timezone(timedelta(hours=-3))


def serie(minutos, inicio, rng):
    t = np.arange(minutos)
    hora = np.array([(inicio + timedelta(minutes=int(k))).astimezone(ZONA).hour +
                     (inicio + timedelta(minutes=int(k))).astimezone(ZONA).minute / 60 for k in t])
    g = np.full(minutos, 118.0)
    g += 22 * np.exp(-0.5 * ((hora - 6.5) / 1.5) ** 2)                      # alba
    def gamma(k, pico, tp):
        x = np.clip(t - k, 0, None)
        return pico * (x / tp) ** 2 * np.exp(2 * (1 - x / tp)) * (t >= k)
    dia0 = inicio.astimezone(ZONA).replace(hour=0, minute=0, second=0, microsecond=0)
    for d in range(minutos // 1440 + 2):
        base = dia0 + timedelta(days=d)
        for h, pico, tp in ((8.5, 45, 50), (13.5, 85, 65), (21.0, 70, 70)):
            k = int(((base + timedelta(hours=h + rng.normal(0, .4))) - inicio).total_seconds() // 60)
            if -300 < k < minutos:
                g += gamma(k, pico * rng.uniform(.7, 1.3), tp * rng.uniform(.8, 1.2))
        k = int(((base + timedelta(hours=18.5)) - inicio).total_seconds() // 60)   # caminata
        if 0 < k < minutos and rng.random() < .6:
            dur = int(rng.uniform(25, 45))
            caida = np.clip(t - k, 0, dur) / dur * rng.uniform(15, 30)
            g -= caida * np.exp(-np.clip(t - k - dur, 0, None) / 90)
    ar = np.zeros(minutos)
    e = rng.normal(0, .6, minutos)
    for i in range(1, minutos):
        ar[i] = .985 * ar[i - 1] + e[i]
    return np.clip(g + ar, 45, 380)


def flecha(d):          # pendiente en mg/dL/min -> TrendArrow de LibreLinkUp
    return 1 if d < -2 else 2 if d < -1 else 3 if d <= 1 else 4 if d <= 2 else 5


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias", type=float, default=3)
    ap.add_argument("--destino", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "servidor"))
    ap.add_argument("--semilla", type=int, default=42)
    a = ap.parse_args()
    rng = np.random.default_rng(a.semilla)
    fin = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    n = int(a.dias * 1440)
    ini = fin - timedelta(minutes=n - 1)
    g = serie(n, ini, rng)
    caja = np.convolve(np.pad(g, 7, mode="edge"), np.ones(15) / 15, mode="valid")
    os.makedirs(a.destino, exist_ok=True)
    iso = lambda d: d.isoformat(timespec="seconds")
    t15 = [k for k in range(7, n - 7, 15)]
    with open(os.path.join(a.destino, "libreview_sensor.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(["utc", "mg_dl", "sensor_sn", "tipo"])
        for k in t15:
            if k < n - 12 * 60:
                w.writerow([iso(ini + timedelta(minutes=k)), int(round(caja[k])), SN, "libreview"])
    campos = ["utc", "hora_local", "min_sensor", "mg_dl", "tendencia", "sensor_sn", "tipo"]
    def fila(k, v, tipo):
        d = ini + timedelta(minutes=k)
        return [iso(d), d.astimezone(ZONA).strftime("%m/%d/%Y %I:%M:%S %p"), 4000 + k, int(round(v)),
                flecha((g[k] - g[max(0, k - 5)]) / 5), SN, tipo]
    with open(os.path.join(a.destino, "linkup_grafico.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(campos)
        for k in t15:
            if k >= n - 12 * 60:
                w.writerow(fila(k, caja[k], "historial"))
    with open(os.path.join(a.destino, "linkup_actual.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(campos)
        for k in range(n - 6 * 60, n):
            w.writerow(fila(k, g[k], "actual"))
    print(f"Listo: {a.dias:g} dias sinteticos hasta {fin:%Y-%m-%d %H:%M} UTC en {os.path.abspath(a.destino)}")
    print(f"media {g.mean():.0f} mg/dL, min {g.min():.0f}, max {g.max():.0f}")


if __name__ == "__main__":
    main()
