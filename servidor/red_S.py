"""
Red profunda que estima S(t) donde todavia no se conoce: los ultimos 75 min (borde
provisional de la ventana centrada) y los proximos 120 min. Todo a 1 MINUTO.

Aprendizaje AUTO-SUPERVISADO: cada minuto pasado del registro es un ejemplo. Con lo
que se sabia en ese momento -> que S(t) consolidado vino despues. No necesita comidas,
aunque las usa si estan anotadas.

  entrada (en el minuto t):
    * G de las ultimas 2 h, minuto a minuto, relativa a G(t), y G(t)
    * S consolidado conocido hasta t-75 min (la ultima hora, minuto a minuto)
    * hora del dia (sen/cos), en horario de sueno o no
    * pasos de los ultimos 15 y 60 min
    * carbohidratos/proteinas/grasas anotados en las ultimas 3 h (pesados por cercania)
    * la curva que predijo la app de comidas: subida atribuida a lo comido y cuanto
      espera que cambie G en +15, +30, +60 y +120 min (solo comidas ya registradas)
    * lo mismo para el ejercicio registrado (caminata y pesas por separado, curva generica
      de aprendizaje_ejercicio; una caminata en curso cuenta desde que se inicio)
  salida: S(t) en t-74, t-73, ..., t+120 min (195 valores)

S(t) es el de langevin_1min.py (forzamiento de la tesis escalado a 1 min) sobre el
mismo buffer, asi la escala coincide con la que usa el pronostico de la SDDE.
Modelo: conjunto de 5 perceptrones multicapa (128-128, GELU), salida en unidades de
desvio de S; banda = dispersion del conjunto + error de validacion.
Validacion: ultimo 20 % del registro (en el tiempo), comparada con dos referencias:
"cero" (S futuro = 0) y "persistencia" (ultimo S conocido).

Salidas: s_red.csv (estimacion actual), modelos/red_S.pt, modelos/red_S_estado.json
"""
import json, os, time, traceback
from datetime import datetime, timezone
import numpy as np
import pandas as pd

import langevin_1min as L1
import actividad

AQUI = os.path.dirname(os.path.abspath(__file__))
R_SAL = os.path.join(AQUI, "s_red.csv")
R_RED = os.path.join(AQUI, "modelos", "red_S.pt")
R_EST = os.path.join(AQUI, "modelos", "red_S_estado.json")
R_COM = os.path.join(AQUI, "comidas.csv")
LAT = 75          # min de S provisional al final
FUT = 120         # min hacia adelante (todo el horizonte del pronostico de Langevin)
HIST_G = 120
HIST_S = 60
SALIDAS = np.arange(-LAT + 1, FUT + 1)                # -74 ... +120  (195)
PASO_ANCLA = 1    # un ejemplo por minuto
N_RED = 5
MIN_EJEMPLOS = 200
MAX_EJEMPLOS = 6000
REENTRENAR_S = 3600
EPOCAS = 250


def comidas():
    if not os.path.isfile(R_COM):
        return []
    d = pd.read_csv(R_COM)
    out = []
    for _, r in d.iterrows():
        try:
            t = pd.Timestamp(r["hora_comida_utc"]).timestamp()
        except Exception:
            continue
        f = lambda k: float(r[k]) if k in r and pd.notna(r[k]) and str(r[k]) != "" else 0.0
        out.append((t, f("carbohidratos_g"), f("proteinas_g"), f("grasas_g")))
    return out


HORIZ_COM = (15, 30, 60, 120)   # min: cuanto espera la app de comidas que cambie G desde ahora


def curvas_comidas():
    """(t_comida, t_registro, efecto) con efecto[m] = subida esperada a los m min de comer (mg/dL),
    tomada de la prediccion que hizo la app al registrar la comida (sin mirar lo que paso despues).
    Despues de 120 min el efecto se apaga linealmente en 60 min."""
    if not os.path.isfile(R_COM):
        return []
    d = pd.read_csv(R_COM)
    out = []
    for _, r in d.iterrows():
        try:
            tc = pd.Timestamp(r["hora_comida_utc"]).timestamp()
            tr = pd.Timestamp(r["registrada_utc"]).timestamp() if pd.notna(r.get("registrada_utc")) else tc
            g = np.array(json.loads(r["prediccion"])["g"], dtype=float)
        except Exception:
            continue
        e = np.convolve(np.pad(g, 7, mode="edge"), np.ones(15) / 15, mode="valid")   # media movil 15 min
        e = e - e[0]
        cola = e[-1] * np.linspace(1, 0, 61)[1:]
        out.append((tc, max(tc, tr), np.concatenate([e, cola, [0.0]])))
    return out


def efecto_comidas(t):
    """Por minuto: subida que la app atribuye a las comidas ya registradas, y cuanto mas
    espera que cambie G en +15, +30 y +60 min. Solo usa comidas registradas hasta ese minuto."""
    n = len(t)
    ahora = np.zeros(n)
    dif = np.zeros((n, len(HORIZ_COM)))
    for tc, tr, e in curvas_comidas():
        m = np.round((t - tc) / 60).astype(int)
        ok = (t >= tr) & (m >= 0) & (m < len(e))
        if not ok.any():
            continue
        ultimo = len(e) - 1
        ea = e[np.clip(m, 0, ultimo)]
        ahora += np.where(ok, ea, 0.0)
        for j, k in enumerate(HORIZ_COM):
            dif[:, j] += np.where(ok, e[np.clip(m + k, 0, ultimo)] - ea, 0.0)
    return np.column_stack([ahora / 30, dif / 30])


def efecto_ejercicio(t):
    """Por minuto: efecto esperado (mg/dL) del ejercicio ya registrado que empezo antes de ese
    minuto, y cuanto mas espera que cambie G en +15, +30 y +60 min. Caminata y pesas por
    separado. Usa la curva GENERICA de aprendizaje_ejercicio (no la aprendida, que salio de
    estos mismos datos). Una caminata en curso (boton iniciado) cuenta desde su inicio."""
    import aprendizaje_ejercicio as E
    sin_aprender = {"tipos": {}}
    n = len(t)
    cols = {tp: (np.zeros(n), np.zeros((n, len(HORIZ_COM)))) for tp in ("caminata", "pesas")}
    ses = [(a, m, met, tp) for a, m, met, act, tp, _ in E.sesiones() if tp in cols]
    try:
        import caminatas
        c = caminatas.en_curso()
        if c and c.get("inicio_utc"):
            a = pd.Timestamp(c["inicio_utc"]).timestamp()
            ses.append((a, max(1.0, (time.time() - a) / 60), 4.3, "caminata"))
    except Exception:
        pass
    for a, m, met, tp in ses:
        rel = (t - a) / 60
        ok = rel >= 0
        if not ok.any():
            continue
        ahora, dif = cols[tp]
        e0 = E.efecto(tp, m, met, 0.0, rel, sin_aprender)
        ahora += np.where(ok, e0, 0.0)
        for j, k in enumerate(HORIZ_COM):
            dif[:, j] += np.where(ok, E.efecto(tp, m, met, 0.0, rel + k, sin_aprender) - e0, 0.0)
    return np.column_stack([cols["caminata"][0] / 30, cols["caminata"][1] / 30,
                            cols["pesas"][0] / 30, cols["pesas"][1] / 30])


def contexto(t):
    """Variables por minuto precalculadas para toda la serie (rapido: sin leer CSV por ejemplo)."""
    n = len(t)
    loc = pd.to_datetime(t, unit="s", utc=True) + pd.Timedelta(hours=-3)
    ang = 2 * np.pi * (loc.hour + loc.minute / 60) / 24
    dorm = np.array([actividad.dormido(x) for x in t[::15]], dtype=np.float32).repeat(15)[:n]
    pasos = np.zeros(n)
    if os.path.isfile(actividad.R_PASOS):
        p = pd.read_csv(actividad.R_PASOS, parse_dates=["utc"])
        if len(p):
            idx = ((p["utc"].astype("int64") // 10**9 - int(t[0])) // 60).to_numpy().astype(np.int64)
            ok = (idx >= 0) & (idx < n)
            np.add.at(pasos, idx[ok], p["pasos"].to_numpy()[ok])
    cs = np.concatenate([[0], np.cumsum(pasos)])
    i = np.arange(n)
    p15 = cs[i + 1] - cs[np.maximum(0, i - 14)]
    p60 = cs[i + 1] - cs[np.maximum(0, i - 59)]
    mac = np.zeros((n, 3))
    for tm, c, pr, gr in comidas():
        dt = (t - tm) / 60
        w = np.where((dt >= 0) & (dt <= 180), np.exp(-np.clip(dt, 0, None) / 60), 0.0)
        mac += np.outer(w, [c, pr, gr])
    return np.column_stack([np.sin(ang), np.cos(ang), dorm, p15 / 1000, p60 / 3000,
                            mac[:, 0] / 50, mac[:, 1] / 30, mac[:, 2] / 20,
                            efecto_comidas(t), efecto_ejercicio(t)]).astype(np.float32)


def features(g, s, ctx, i):
    gh = g[i - HIST_G:i + 1] - g[i]
    sh = s[i - LAT - HIST_S + 1:i - LAT + 1]
    return np.concatenate([gh / 30, [(g[i] - 130) / 50], sh, ctx[i]]).astype(np.float32)


def armar(serie):
    g = serie.to_numpy()
    s = L1.s_1min(g, serie.index)
    t = (serie.index.astype("int64").to_numpy() // 10**9).astype(float)
    ctx = contexto(t)
    ini = HIST_G + LAT + HIST_S
    fin = len(g) - 1 - FUT - LAT          # objetivos dentro de la zona consolidada
    anclas = np.arange(ini, fin + 1, PASO_ANCLA)[-MAX_EJEMPLOS:]
    X = np.array([features(g, s, ctx, i) for i in anclas]) if len(anclas) else np.zeros((0, 1))
    Y = np.array([s[i + SALIDAS] for i in anclas]) if len(anclas) else np.zeros((0, 1))
    return g, s, t, ctx, X, Y


def _red(n_in, n_out):
    import torch.nn as nn
    return nn.Sequential(nn.Linear(n_in, 128), nn.GELU(), nn.Dropout(0.1),
                         nn.Linear(128, 128), nn.GELU(), nn.Dropout(0.1), nn.Linear(128, n_out))


def entrenar(X, Y, escala, semillas=range(N_RED)):
    import torch
    redes = []
    for k in semillas:
        torch.manual_seed(100 + k)
        red = _red(X.shape[1], Y.shape[1])
        opt = torch.optim.AdamW(red.parameters(), lr=2e-3, weight_decay=1e-2 * max(1.0, 1000 / len(X)))
        idx = np.random.default_rng(k).integers(0, len(X), len(X))
        xt, yt = torch.tensor(X[idx]), torch.tensor(Y[idx] / escala, dtype=torch.float32)
        for _ in range(EPOCAS):
            for lote in torch.split(torch.randperm(len(xt)), 512):
                opt.zero_grad()
                ((red(xt[lote]) - yt[lote]) ** 2).mean().backward()
                opt.step()
        red.eval()
        redes.append(red)
    return redes


def predecir(redes, X, escala):
    import torch
    with torch.no_grad():
        p = np.array([r(torch.tensor(X)).numpy() * escala for r in redes])
    return p.mean(0), p.std(0)


HUECO_RED = 30    # min: para la red, los cortes de LinkUp de hasta 30 min se interpolan


def tramos():
    """La serie de 1 min de los ultimos dias partida en tramos: los huecos de hasta HUECO_RED min
    se interpolan; uno mas largo empieza otro tramo. Asi un corte de LinkUp no borra lo aprendido."""
    d = pd.read_csv(L1.R_GLU, parse_dates=["utc"]).dropna(subset=["mg_dl"])
    s = d.drop_duplicates("utc").set_index("utc")["mg_dl"].astype(float).sort_index()
    s.index = s.index.floor("min")
    s = s[~s.index.duplicated(keep="last")]
    s = s[s.index >= s.index[-1] - pd.Timedelta(minutes=L1.N_MAX)]
    grupo = (s.index.to_series().diff() > pd.Timedelta(minutes=HUECO_RED)).cumsum().to_numpy()
    out = []
    for k in np.unique(grupo):
        ss = s[grupo == k]
        if len(ss) < 2:
            continue
        grilla = pd.date_range(ss.index[0], ss.index[-1], freq="1min")
        out.append(L1.filtro_sensor_nuevo(
            ss.reindex(ss.index.union(grilla)).interpolate("time").reindex(grilla)))
    return out


def ciclo(estado):
    import torch
    partes = []
    for tr in tramos():
        if len(tr) < HIST_G + LAT + HIST_S + FUT + LAT + 2:
            continue                                   # tramo corto: no alcanza para un ejemplo
        try:
            partes.append(armar(tr))
        except Exception:
            continue
    X = np.concatenate([p[4] for p in partes]) if partes else np.zeros((0, 1))
    Y = np.concatenate([p[5] for p in partes]) if partes else np.zeros((0, 1))
    X, Y = X[-MAX_EJEMPLOS:], Y[-MAX_EJEMPLOS:]
    n = len(X)
    if n < MIN_EJEMPLOS:
        print(f"[{datetime.now():%H:%M}] {n} ejemplos en {len(partes)} tramo(s) (minimo {MIN_EJEMPLOS}): "
              f"faltan ~{MIN_EJEMPLOS - n} min de registro")
        return
    serie = tramos()[-1]                               # para estimar ahora: el tramo en curso
    try:
        g, s, t, ctx, _, _ = armar(serie)
    except Exception:
        g = []
    if len(g) < HIST_G + LAT + HIST_S + 1:
        g, s, t, ctx = None, np.concatenate([p[1] for p in partes]), None, None
    escala = float(np.std(Y)) + 1e-6
    if estado["redes"] is None or time.time() - estado["t"] > REENTRENAR_S:
        t0 = time.time()
        corte = int(n * 0.8)
        val = {}
        hueco = LAT + FUT                              # evita que validacion comparta objetivos con entrenamiento
        if n - corte >= 30 and corte - hueco > MIN_EJEMPLOS // 2:
            rv = entrenar(X[:corte - hueco], Y[:corte - hueco], escala, range(2))
            pv, _ = predecir(rv, X[corte:], escala)
            yv = Y[corte:]
            ult = X[corte:, (HIST_G + 1) + HIST_S][:, None]          # ultimo S conocido (t-75)
            val = {"rmse_red": float(np.sqrt(np.mean((pv - yv) ** 2))),
                   "rmse_cero": float(np.sqrt(np.mean(yv ** 2))),
                   "rmse_persistencia": float(np.sqrt(np.mean((ult - yv) ** 2))),
                   "rmse_red_por_horizonte": [round(float(v), 4) for v in np.sqrt(np.mean((pv - yv) ** 2, axis=0))]}
        estado["redes"] = entrenar(X, Y, escala)
        estado["t"] = time.time()
        estado["sigma"] = np.array(val.get("rmse_red_por_horizonte", [escala] * len(SALIDAS)))
        torch.save([r.state_dict() for r in estado["redes"]], R_RED)
        info = {"actualizado": datetime.now().isoformat(timespec="seconds"), "n_ejemplos": n,
                "minutos_registro": int(sum(len(p[0]) for p in partes)), "tramos": len(partes), "escala_S": escala, "segundos_entrenamiento": round(time.time() - t0, 1),
                **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in val.items()}}
        json.dump(info, open(R_EST, "w"), indent=2)
        print(f"[{datetime.now():%H:%M}] red S entrenada con {n} ejemplos en {info['segundos_entrenamiento']} s  " +
              (f"RMSE red {val['rmse_red']:.3f} | cero {val['rmse_cero']:.3f} | persistencia {val['rmse_persistencia']:.3f}" if val else ""))
    if g is None:
        print(f"[{datetime.now():%H:%M}] red lista ({n} ejemplos); el tramo actual es corto "
              f"({len(serie)} min) para estimar: hace falta {HIST_G + LAT + HIST_S + 1} min seguidos")
        return
    i = len(g) - 1
    x = features(g, s, ctx, i)[None]
    m, sd = predecir(estado["redes"], x, escala)
    band = np.sqrt(sd[0] ** 2 + estado["sigma"] ** 2)
    tiempos = serie.index[-1] + pd.to_timedelta(SALIDAS, unit="min")
    pd.DataFrame({"utc": tiempos, "s_hat": m[0], "lo": m[0] - 1.28 * band, "hi": m[0] + 1.28 * band,
                  "tipo": np.where(SALIDAS <= 0, "borde", "futuro")}).to_csv(R_SAL, index=False)


def main():
    estado = {"redes": None, "t": 0.0, "sigma": None}
    codigo = os.path.getmtime(os.path.abspath(__file__))
    print("Red que estima S(t) a 1 min: borde de 75 min + 120 min hacia adelante (cerrar para detener)")
    while True:
        try:
            ciclo(estado)
        except Exception:
            traceback.print_exc()
        time.sleep(60)
        if os.path.getmtime(os.path.abspath(__file__)) != codigo:
            print("cambio red_S.py: me reinicio para usar la version nueva")
            raise SystemExit(0)


if __name__ == "__main__":
    main()
