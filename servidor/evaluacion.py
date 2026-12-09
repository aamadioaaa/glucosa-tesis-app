"""
Evaluacion del pronostico de glucosa contra lo que paso de verdad.

Lee el registro de pronosticos de langevin_1min (langevin1_pronosticos.csv: cada minuto se
guarda lo que se pronostico para +15, +30, +60 y +120 min) y la glucosa real de LinkUp, y
calcula el error absoluto medio (mg/dL) de:
  * pronostico   : el modelo con la S que estima la red ("sim")
  * S = 0        : el mismo modelo sin forzamiento a futuro ("sim_s0")
  * copiar       : suponer que la glucosa se queda en el valor actual (persistencia)
para las ultimas 24 h y para todo el registro. Se recalcula a lo sumo cada 5 min.
"""
import os, time
import numpy as np
import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
R_PRON = os.path.join(AQUI, "langevin1_pronosticos.csv")
R_GLU = os.path.join(AQUI, "linkup_actual.csv")
HORIZ = (15, 30, 60, 120)
DESDE = pd.Timestamp("2026-12-07T00:00:00Z")      # antes de esto el modelo era otra version
_cache = {"t": 0.0, "v": None}


def _glucosa():
    g = pd.read_csv(R_GLU, parse_dates=["utc"]).dropna(subset=["mg_dl"])
    s = g.drop_duplicates("utc").set_index("utc")["mg_dl"].astype(float).sort_index()
    s.index = s.index.floor("min")
    return s[~s.index.duplicated(keep="last")]


def _tabla(d):
    filas = []
    for h in HORIZ:
        x = d[d.horizonte_min == h]
        sim, s0 = x[x.s_futuro == "sim"], x[x.s_futuro == "sim_s0"]
        if len(sim) < 10:
            continue
        mae = lambda y: round(float(np.mean(np.abs(y.p50 - y.real))), 1) if len(y) else None
        cop = round(float(np.mean(np.abs(sim.g0 - sim.real))), 1)
        p = mae(sim)
        filas.append({"h": h, "n": int(len(sim)), "pronostico": p, "s0": mae(s0), "copiar": cop,
                      "mejora_pct": round(100 * (cop - p) / cop, 0) if cop else None})
    return filas


def calcular():
    if not (os.path.isfile(R_PRON) and os.path.isfile(R_GLU)):
        return {}
    d = pd.read_csv(R_PRON, parse_dates=["hecho_utc", "objetivo_utc"])
    d = d[d.hecho_utc >= DESDE]
    g = _glucosa()
    d["real"] = g.reindex(d.objetivo_utc.dt.floor("min")).to_numpy()
    d["g0"] = g.reindex(d.hecho_utc.dt.floor("min")).to_numpy()
    d = d.dropna(subset=["real", "g0", "p50"])
    if d.empty:
        return {}
    ult = d[d.hecho_utc >= d.hecho_utc.max() - pd.Timedelta(hours=24)]
    return {"desde": d.hecho_utc.min().isoformat(), "ultimas_24h": _tabla(ult), "todo": _tabla(d),
            "calculado": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")}


def resumen(max_edad_s=300):
    if _cache["v"] is None or time.time() - _cache["t"] > max_edad_s:
        try:
            _cache["v"] = calcular()
        except Exception as e:
            _cache["v"] = {"error": str(e)}
        _cache["t"] = time.time()
    return _cache["v"]


if __name__ == "__main__":
    import json
    print(json.dumps(calcular(), indent=1))
