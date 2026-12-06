"""
Aprendizaje de la respuesta glucemica a cada comida.

Cada comida registrada en comidas.csv se convierte en un EPISODIO cuando pasan
VENTANA_MIN minutos (2 h por defecto) desde la hora de la comida:

    entrada x  : carbohidratos, proteinas, grasas, fibra, calorias, hora del dia
                 (sen/cos), glucosa al comer G0, pendiente de G en los 30 min previos,
                 S(t) al comer, pasos en los 30 min previos, pasos y MET-minutos de
                 ejercicio en las 2 h siguientes, horas despierto (segun el horario de sueno)
    salida  y  : dG(t) = G(t) - G0 en t = 0, 5, ..., 120 min (25 puntos)

Prediccion = A PRIORI generico + CORRECCION aprendida:
  * a priori : curva gamma dG(t) = A (t/tp) e^(1 - t/tp), con A ~ 1,5 mg/dL por g de
               carbohidrato neto y tp mayor con grasas y proteinas. Es una referencia
               poblacional gruesa: solo sirve para arrancar.
  * red profunda : conjunto (ensemble) de N_RED perceptrones multicapa que aprenden el
               RESIDUO (lo que tu curva real difiere del a priori). Con pocos episodios el
               residuo aprendido es chico y manda el a priori; a medida que se acumulan
               comidas, manda lo aprendido. La dispersion entre las redes + el error
               observado dan la banda de incertidumbre.
  * comidas parecidas : las K comidas pasadas mas cercanas en macronutrientes, con sus
               curvas reales.

Archivos (en esta carpeta):
  episodios.csv                    un episodio por comida (x e y)
  modelos/aprendizaje_red.pt       pesos del ensemble
  modelos/aprendizaje_estado.json  resumen (n episodios, error, fecha)
"""
import csv, json, os, time
from datetime import datetime, timezone, timedelta
import numpy as np
import actividad

AQUI = os.path.dirname(os.path.abspath(__file__))
R_COMIDAS = os.path.join(AQUI, "comidas.csv")
R_GLU = os.path.join(AQUI, "linkup_actual.csv")
R_S = os.path.join(AQUI, "s_actual.csv")
R_EP = os.path.join(AQUI, "episodios.csv")
DIR_MOD = os.path.join(AQUI, "modelos")
R_RED = os.path.join(DIR_MOD, "aprendizaje_red.pt")
R_EST = os.path.join(DIR_MOD, "aprendizaje_estado.json")

VENTANA_MIN = 120
PASO_MIN = 1
T = np.arange(0, VENTANA_MIN + 1, PASO_MIN)            # 121 puntos (cada minuto)
COBERTURA_MIN = 0.7                                    # fraccion de la ventana con datos
N_RED = 5
K_PARECIDAS = 3
FEATS = ["carbohidratos_g", "proteinas_g", "grasas_g", "fibra_g", "calorias_kcal",
         "hora_sen", "hora_cos", "g0", "pendiente_pre", "s0",
         "pasos_pre", "pasos_post", "met_min_post", "horas_despierto"]
ESCALA = np.array([50, 25, 20, 8, 500, 1, 1, 50, 1, 0.3, 1000, 2000, 60, 5], dtype=np.float32)
CENTRO = np.array([40, 20, 15, 4, 450, 0, 0, 130, 0, 0, 0, 1500, 30, 8], dtype=np.float32)
PASOS_POR_MIN_CAMINATA = 100
MET_CAMINATA = actividad.ACTIVIDADES["caminar a paso ligero"]
ZONA = timedelta(hours=-3)                             # America/Argentina/Buenos_Aires


# ---------------------------------------------------------------- utilidades
def _f(x, defecto=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return defecto


def _t(s):
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _leer(ruta):
    if not os.path.isfile(ruta):
        return []
    with open(ruta, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def serie_glucosa():
    filas = [(r["utc"], r["mg_dl"]) for r in _leer(R_GLU) if r.get("mg_dl")]
    if not filas:
        return np.array([]), np.array([])
    ts = np.array([_t(u).timestamp() for u, _ in filas])
    g = np.array([float(v) for _, v in filas])
    o = np.argsort(ts)
    return ts[o], g[o]


def s_en(t0):
    filas = [(r["utc"], r["S"]) for r in _leer(R_S) if r.get("S")]
    if not filas:
        return 0.0
    ts = np.array([_t(u).timestamp() for u, _ in filas])
    i = int(np.argmin(np.abs(ts - t0)))
    return float(filas[i][1]) if abs(ts[i] - t0) < 3600 else 0.0


def caracteristicas(macros, t0, ts, g, futuro=False):
    """Vector x para una comida a la hora t0 (epoch s) dada la serie de glucosa.
    futuro=True (prediccion antes de comer): la actividad de las 2 h siguientes sale del
    ejercicio habitual/registrado y de la caminata que se quiera simular (macros["caminata_min"])."""
    pre = (ts >= t0 - 30 * 60) & (ts <= t0)
    if pre.sum() >= 2:
        g0 = float(np.interp(t0, ts[pre], g[pre]))
        pend = float(np.polyfit((ts[pre] - t0) / 60, g[pre], 1)[0])
    elif len(ts):
        g0 = float(g[np.argmin(np.abs(ts - t0))])
        pend = 0.0
    else:
        g0, pend = 120.0, 0.0
    h = (datetime.fromtimestamp(t0, timezone.utc) + ZONA)
    ang = 2 * np.pi * (h.hour + h.minute / 60) / 24
    x = dict(carbohidratos_g=_f(macros.get("carbohidratos_g")), proteinas_g=_f(macros.get("proteinas_g")),
             grasas_g=_f(macros.get("grasas_g")), fibra_g=_f(macros.get("fibra_g")),
             calorias_kcal=_f(macros.get("calorias_kcal")), hora_sen=float(np.sin(ang)),
             hora_cos=float(np.cos(ang)), g0=g0, pendiente_pre=pend, s0=s_en(t0))
    t1 = t0 + VENTANA_MIN * 60
    x["pasos_pre"] = float(actividad.pasos_en(t0 - 1800, t0))
    x["met_min_post"] = float(actividad.met_minutos(t0, t1))
    x["horas_despierto"] = float(actividad.horas_despierto(t0))
    if futuro:
        cam = _f(macros.get("caminata_min"))
        x["pasos_post"] = cam * PASOS_POR_MIN_CAMINATA
        x["met_min_post"] += cam * (MET_CAMINATA - 1)
    else:
        x["pasos_post"] = float(actividad.pasos_en(t0, t1))
        x["met_min_post"] = max(x["met_min_post"], x["pasos_post"] / PASOS_POR_MIN_CAMINATA * (MET_CAMINATA - 1))
    if not x["calorias_kcal"]:
        x["calorias_kcal"] = 4 * x["carbohidratos_g"] + 4 * x["proteinas_g"] + 9 * x["grasas_g"]
    return x


def vec(x):
    return (np.array([x[k] for k in FEATS], dtype=np.float32) - CENTRO) / ESCALA


# ---------------------------------------------------------------- a priori
def a_priori(x):
    hc = max(0.0, x["carbohidratos_g"] - x["fibra_g"])
    # moverse despues de comer achica el pico (referencia generica: ~20 % con 15 min de caminata)
    a = 1.5 * hc * float(np.exp(-x.get("met_min_post", 0.0) / 200.0))
    tp = float(np.clip(40 + 0.6 * x["grasas_g"] + 0.3 * x["proteinas_g"], 35, 95))
    tt = T / tp
    return a * tt * np.exp(1 - tt)


# ---------------------------------------------------------------- episodios
def construir_episodios():
    """Agrega a episodios.csv las comidas cuya ventana de 2 h ya termino."""
    hechos = {r["id"] for r in _leer(R_EP)}
    ts, g = serie_glucosa()
    ahora = time.time()
    nuevos = []
    for c in _leer(R_COMIDAS):
        if c["id"] in hechos or not c.get("hora_comida_utc"):
            continue
        t0 = _t(c["hora_comida_utc"]).timestamp()
        if ahora < t0 + VENTANA_MIN * 60 + 120:
            continue                                   # todavia esperando las 2 h
        ven = (ts >= t0 - 30 * 60) & (ts <= t0 + VENTANA_MIN * 60 + 60)
        dentro = (ts >= t0) & (ts <= t0 + VENTANA_MIN * 60)
        if dentro.sum() < COBERTURA_MIN * VENTANA_MIN or ven.sum() < 3:
            estado = "sin datos suficientes"
            y = np.full(len(T), np.nan)
        else:
            estado = "ok"
            curva = np.interp(t0 + T * 60, ts[ven], g[ven])
            x0 = caracteristicas(c, t0, ts, g)
            y = curva - x0["g0"]
        x = caracteristicas(c, t0, ts, g)
        fila = {"id": c["id"], "hora_comida_utc": c["hora_comida_utc"], "descripcion": c.get("descripcion", ""),
                "estado": estado, **{k: round(v, 4) for k, v in x.items()},
                **{f"dg_{int(t)}": ("" if np.isnan(v) else round(float(v), 2)) for t, v in zip(T, y)}}
        nuevos.append(fila)
    if nuevos:
        campos = ["id", "hora_comida_utc", "descripcion", "estado"] + FEATS + [f"dg_{int(t)}" for t in T]
        nuevo_arch = not os.path.isfile(R_EP)
        with open(R_EP, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=campos)
            if nuevo_arch:
                w.writeheader()
            w.writerows(nuevos)
    return nuevos


def episodios_validos():
    eps = [r for r in _leer(R_EP) if r.get("estado") == "ok"]
    if not eps:
        return [], np.zeros((0, len(FEATS)), np.float32), np.zeros((0, len(T)), np.float32)
    X = np.array([[_f(r.get(k)) for k in FEATS] for r in eps], dtype=np.float32)
    Y = np.array([[float(r[f"dg_{int(t)}"]) for t in T] for r in eps], dtype=np.float32)
    return eps, X, Y


# ---------------------------------------------------------------- red profunda
def _red():
    import torch.nn as nn
    return nn.Sequential(nn.Linear(len(FEATS), 64), nn.GELU(), nn.Dropout(0.1),
                         nn.Linear(64, 64), nn.GELU(), nn.Dropout(0.1),
                         nn.Linear(64, len(T)))


def entrenar():
    """Reentrena el ensemble sobre el residuo (y - a priori). Devuelve el estado."""
    import torch
    eps, X, Y = episodios_validos()
    n = len(eps)
    est = {"n_episodios": n, "actualizado": datetime.now().isoformat(timespec="seconds"),
           "ventana_min": VENTANA_MIN}
    if n == 0:
        est.update(modo="solo a priori", rmse_a_priori=None, rmse_loo=None)
        json.dump(est, open(R_EST, "w"), indent=2)
        return est
    P = np.array([a_priori(dict(zip(FEATS, x))) for x in X], dtype=np.float32)
    R = Y - P
    Xn = np.array([vec(dict(zip(FEATS, x))) for x in X], dtype=np.float32)
    est["rmse_a_priori"] = round(float(np.sqrt(np.mean(R ** 2))), 1)
    # regularizacion fuerte con pocos datos: el residuo se encoge hacia 0 (= a priori)
    wd = 1e-2 * max(1.0, 20.0 / n)
    epocas = 400
    estados = []
    for k in range(N_RED):
        torch.manual_seed(1000 + k)
        red = _red()
        opt = torch.optim.AdamW(red.parameters(), lr=3e-3, weight_decay=wd)
        idx = np.random.default_rng(k).integers(0, n, n) if n >= 4 else np.arange(n)  # bootstrap
        xt, rt = torch.tensor(Xn[idx]), torch.tensor(R[idx] / 30.0)
        for _ in range(epocas):
            opt.zero_grad()
            perdida = ((red(xt) - rt) ** 2).mean() + 0.02 * (red(xt) ** 2).mean() * (20.0 / max(n, 1))
            perdida.backward()
            opt.step()
        estados.append(red.state_dict())
    torch.save(estados, R_RED)
    # error dejando una comida afuera (solo si hay suficientes, es caro pero n es chico)
    if 4 <= n <= 300:
        errs = []
        for i in range(n):
            m = np.arange(n) != i
            torch.manual_seed(7)
            red = _red()
            opt = torch.optim.AdamW(red.parameters(), lr=3e-3, weight_decay=wd)
            xt, rt = torch.tensor(Xn[m]), torch.tensor(R[m] / 30.0)
            for _ in range(200):
                opt.zero_grad()
                ((red(xt) - rt) ** 2).mean().backward()
                opt.step()
            red.eval()
            with torch.no_grad():
                pr = red(torch.tensor(Xn[i:i + 1]))[0].numpy() * 30.0
            errs.append(np.mean((pr - R[i]) ** 2))
        est["rmse_loo"] = round(float(np.sqrt(np.mean(errs))), 1)
    else:
        est["rmse_loo"] = None
    est["modo"] = "a priori + red" if n >= 3 else "a priori + comidas parecidas"
    est["sigma_t"] = [round(float(v), 2) for v in np.sqrt(np.mean(R ** 2, axis=0))]
    json.dump(est, open(R_EST, "w"), indent=2)
    return est


def estado():
    if os.path.isfile(R_EST):
        return json.load(open(R_EST))
    return {"n_episodios": 0, "modo": "solo a priori"}


# ---------------------------------------------------------------- prediccion
def predecir(macros, t0=None):
    """Curva esperada para una comida (antes de comer). macros: dict con *_g y calorias."""
    t0 = time.time() if t0 is None else t0
    ts, g = serie_glucosa()
    x = caracteristicas(macros, t0, ts, g, futuro=True)
    pri = a_priori(x)
    est = estado()
    n = est.get("n_episodios", 0)
    corr = np.zeros(len(T))
    disp = np.zeros(len(T))
    if n >= 3 and os.path.isfile(R_RED):
        import torch
        preds = []
        for sd in torch.load(R_RED, weights_only=True):
            red = _red()
            red.load_state_dict(sd)
            red.eval()
            with torch.no_grad():
                preds.append(red(torch.tensor(vec(x)[None]))[0].numpy() * 30.0)
        preds = np.array(preds)
        corr, disp = preds.mean(0), preds.std(0)
    dg = pri + corr
    sig_base = np.array(est["sigma_t"]) if est.get("sigma_t") and n >= 3 else 8 + 0.25 * T
    sig = np.sqrt(sig_base ** 2 + disp ** 2)
    # comidas parecidas
    eps, X, Y = episodios_validos()
    parecidas = []
    if len(eps):
        m = np.array([0, 1, 2, 3])
        d = np.sqrt((((X[:, m] - np.array([x[FEATS[j]] for j in m])) / ESCALA[m]) ** 2).sum(1))
        for i in np.argsort(d)[:K_PARECIDAS]:
            parecidas.append({"descripcion": eps[i]["descripcion"], "hora": eps[i]["hora_comida_utc"],
                              "distancia": round(float(d[i]), 2),
                              "carbohidratos_g": float(X[i, 0]), "proteinas_g": float(X[i, 1]),
                              "grasas_g": float(X[i, 2]), "g0": float(X[i, 7]),
                              "dg": [round(float(v), 1) for v in Y[i]]})
    g0 = x["g0"]
    curva = g0 + dg
    i_pico = int(np.argmax(curva))
    return {"t_min": T.tolist(), "g0": round(g0, 1), "pendiente_pre": round(x["pendiente_pre"], 2),
            "g": [round(float(v), 1) for v in curva],
            "lo": [round(float(v), 1) for v in curva - 1.28 * sig],
            "hi": [round(float(v), 1) for v in curva + 1.28 * sig],
            "a_priori": [round(float(g0 + v), 1) for v in pri],
            "pico_mg_dl": round(float(curva[i_pico]), 0), "pico_min": int(T[i_pico]),
            "min_sobre_180": int(PASO_MIN * np.sum(curva > 180)),
            "n_episodios": n, "modo": est.get("modo", "solo a priori"),
            "caminata_min": _f(macros.get("caminata_min")), "met_min_post": round(x["met_min_post"], 1),
            "horas_despierto": round(x["horas_despierto"], 1),
            "confianza": "baja" if n < 10 else ("media" if n < 40 else "alta"),
            "parecidas": parecidas}


def actualizar():
    """Llamada periodica: arma episodios nuevos y, si hay, reentrena."""
    nuevos = construir_episodios()
    if nuevos or not os.path.isfile(R_EST):
        return entrenar(), nuevos
    return estado(), []
