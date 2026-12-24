"""Saltos cortos del sensor que no son glucosa real (ducha caliente, presion, movimiento).

Un artefacto es un pico (o pozo) de al menos SALTO mg/dL que aparece en <= SUBIDA_MAX min y
vuelve a menos de VUELTA mg/dL de la base en <= VUELTA_MAX min, sin ninguna comida registrada
en la hora anterior. Las lecturas de esos minutos se marcan como dudosas: el aprendizaje
interpola por encima de ellas. Lista en artefactos.csv para revisarla."""
import csv, os
import numpy as np
import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
R_GLU = os.path.join(AQUI, "linkup_actual.csv")
R_COM = os.path.join(AQUI, "comidas.csv")
R_ART = os.path.join(AQUI, "artefactos.csv")
SALTO = 25           # mg/dL
SUBIDA_MAX = 8       # min
VUELTA = 8           # mg/dL
VUELTA_MAX = 12      # min despues del extremo
SIN_COMIDA = 240     # min antes del salto (una comida mueve la glucosa ~4 h)
SIN_EJERCICIO = 30   # min antes/despues (las pesas suben la glucosa de verdad)


def _ejercicios():
    try:
        e = pd.read_csv(os.path.join(AQUI, "ejercicios.csv"), header=None, usecols=[0, 1])
        ini = pd.to_datetime(e[0], utc=True, format="mixed", errors="coerce")
        dur = pd.to_numeric(e[1], errors="coerce").fillna(0)
        m = ini.notna()
        return list(zip(ini[m], ini[m] + pd.to_timedelta(dur[m], unit="m")))
    except Exception:
        return []


def _comidas():
    try:
        c = pd.read_csv(R_COM, usecols=["hora_comida_utc"])
        return pd.to_datetime(c.hora_comida_utc, utc=True, format="mixed").sort_values().to_numpy()
    except Exception:
        return np.array([], dtype="datetime64[ns]")


def detectar(s=None):
    """s: serie de glucosa (indice utc). Devuelve lista de (inicio, fin, base, extremo)."""
    if s is None:
        d = pd.read_csv(R_GLU, usecols=["utc", "mg_dl"]).dropna()
        d["utc"] = pd.to_datetime(d.utc, utc=True, format="mixed").dt.floor("min")
        s = d.drop_duplicates("utc").set_index("utc")["mg_dl"].astype(float).sort_index()
    comidas = _comidas(); ejer = _ejercicios()
    t = s.index.to_numpy(); v = s.to_numpy(); n = len(v); out = []; i = 1
    while i < n:
        base = v[i - 1]
        # buscar un extremo dentro de SUBIDA_MAX min
        j = i; mejor = None
        while j < n and (t[j] - t[i - 1]) <= np.timedelta64(SUBIDA_MAX, "m"):
            if abs(v[j] - base) >= SALTO and (mejor is None or abs(v[j] - base) > abs(v[mejor] - base)):
                mejor = j
            j += 1
        if mejor is None:
            i += 1; continue
        k = mejor + 1; fin = None
        while k < n and (t[k] - t[mejor]) <= np.timedelta64(VUELTA_MAX, "m"):
            if abs(v[k] - base) <= VUELTA:
                fin = k; break
            k += 1
        if fin is None:
            i += 1; continue
        hay = ((comidas >= t[i - 1] - np.timedelta64(SIN_COMIDA, "m")) & (comidas <= t[fin])).any() if len(comidas) else False
        if not hay:
            a0, a1 = pd.Timestamp(t[i - 1]), pd.Timestamp(t[fin])
            hay = any(a0 <= b + pd.Timedelta(minutes=SIN_EJERCICIO) and a1 >= a - pd.Timedelta(minutes=SIN_EJERCICIO) for a, b in ejer)
        if not hay:
            out.append((pd.Timestamp(t[i]), pd.Timestamp(t[fin - 1]), float(base), float(v[mejor])))
            i = fin + 1
        else:
            i += 1
    return out


def guardar():
    a = detectar()
    with open(R_ART, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["inicio_utc", "fin_utc", "base_mg_dl", "extremo_mg_dl"])
        for x in a:
            w.writerow([x[0].isoformat(), x[1].isoformat(), round(x[2]), round(x[3])])
    return a


def limpiar(ts, g):
    """ts en segundos epoch, g valores: quita las lecturas dentro de artefactos."""
    try:
        a = detectar(pd.Series(g, index=pd.to_datetime(ts, unit="s", utc=True).floor("min")).groupby(level=0).last())
    except Exception:
        return ts, g
    if not a:
        return ts, g
    malo = np.zeros(len(ts), bool)
    for ini, fin, _, _ in a:
        malo |= (ts >= ini.timestamp()) & (ts <= fin.timestamp())
    return ts[~malo], g[~malo]


if __name__ == "__main__":
    for x in guardar():
        print(x[0].tz_convert("America/Argentina/Buenos_Aires").strftime("%d/%m %H:%M"), "->",
              x[1].tz_convert("America/Argentina/Buenos_Aires").strftime("%H:%M"), "base", round(x[2]), "extremo", round(x[3]))
