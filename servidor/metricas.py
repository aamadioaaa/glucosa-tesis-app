"""
Tiempo en rango (TIR) y metricas clinicas, con las mismas definiciones que la tesis
(glucosa.sdde.metricas_clinicas): sobre la serie de 15 min,
    TBR54 = % < 54     TBR = % < 70     TIR = % en [70, 180]     TAR = % > 180
Se agrega TAR250 (% > 250) y la media / CV, habituales en los reportes de MCG.

La serie de 15 min junta la historia de LibreView, el historial de LinkUp y las lecturas
de 1 min promediadas cada 15 min (sin duplicar intervalos).
"""
import os
import numpy as np
import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
ZONA = "America/Argentina/Buenos_Aires"


def serie_15min():
    partes = []
    for f in ("libreview_sensor.csv", "linkup_grafico.csv", "linkup_actual.csv"):
        p = os.path.join(AQUI, f)
        if os.path.isfile(p):
            d = pd.read_csv(p, usecols=["utc", "mg_dl"])
            d["utc"] = pd.to_datetime(d["utc"], utc=True, format="mixed")
            partes.append(d)
    if not partes:
        return pd.Series(dtype=float)
    d = pd.concat(partes).dropna()
    return d.set_index("utc")["mg_dl"].astype(float).sort_index().resample("15min").mean().dropna()


def metricas(g):
    g = np.asarray(g, float)
    n = len(g)
    if n == 0:
        return None
    return {"n": int(n), "horas": round(n / 4, 1),
            "TBR54": round(100 * np.mean(g < 54), 1), "TBR": round(100 * np.mean(g < 70), 1),
            "TIR": round(100 * np.mean((g >= 70) & (g <= 180)), 1),
            "TAR": round(100 * np.mean(g > 180), 1), "TAR250": round(100 * np.mean(g > 250), 1),
            "media": round(float(g.mean()), 0), "cv": round(float(100 * g.std() / g.mean()), 1)}


def resumen():
    """TIR para hoy (desde las 00:00 local), ultimas 24 h, ultimos 7 dias y todo el sensor."""
    s = serie_15min()
    if s.empty:
        return {}
    ahora = s.index[-1]
    hoy = pd.Timestamp.now(tz=ZONA).normalize().tz_convert("UTC")
    return {"hoy": metricas(s[s.index >= hoy]),
            "24h": metricas(s[s.index > ahora - pd.Timedelta(hours=24)]),
            "7d": metricas(s[s.index > ahora - pd.Timedelta(days=7)]),
            "sensor": metricas(s), "desde": s.index[0].isoformat()}
