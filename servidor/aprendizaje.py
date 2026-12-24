"""
Aprendizaje de la respuesta glucemica a cada comida.

Cada comida registrada en comidas.csv se convierte en un EPISODIO cuando pasan
VENTANA_MIN minutos (2 h por defecto) desde la hora de la comida:

    entrada x  : carbohidratos, proteinas, grasas, fibra, calorias, hora del dia
                 (sen/cos), glucosa al comer G0, pendiente de G en los 30 min previos,
                 S(t) al comer, pasos en los 30 min previos, pasos y MET-minutos de
                 ejercicio en las 2 h siguientes, horas despierto (segun el horario de sueno)
    salida  y  : dG(t) = G(t) - G0 en t = 0, 5, ..., 120 min (25 puntos)

Eventos que se mezclan: si en las 2 h hay otras comidas (antes, todavia en digestion, o
despues), ejercicio o el fenomeno del alba, el episodio queda marcado como "mezclada" con su
contexto. El a priori de cada episodio suma por superposicion la curva de las otras comidas
(corridas en el tiempo) y la red recibe sus carbohidratos (hc_otras_pre / hc_otras_post), asi
no se le atribuye a una comida la subida de otra. Al predecir se suman las comidas previas
todavia activas y se arman escenarios (sin moverse / caminando 15' / 30' / con pesas).
El ejercicio se aprende aparte (aprendizaje_ejercicio.py, caminata y pesas por separado): su
efecto se resta de cada comida antes de aprender y se suma en los escenarios.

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
HUECO_MAX_EP = 20                                      # min: hueco interior mas largo que se interpola
BORDE_MAX_EP = 16                                      # min: falta tolerada al principio y al final (un paso de 15 min)


def ventana_usable(tsv, t0):
    """LinkUp pierde minutos sueltos y cortes de 6-15 min (Bluetooth), y tras un apagado de la PC
    solo devuelve el historial de 15 min. La ventana sirve si ningun hueco pasa de 20 min y hay
    datos cerca de los dos bordes: asi entra tambien una comida cubierta solo cada 15 min."""
    if len(tsv) < 7:                                   # con el historial de 15 min alcanzan ~9 puntos
        return False
    bordes = np.concatenate([[t0], np.sort(tsv), [t0 + VENTANA_MIN * 60]])
    d = np.diff(bordes) / 60
    return d[0] <= BORDE_MAX_EP and d[-1] <= BORDE_MAX_EP and d[1:-1].max(initial=0) <= HUECO_MAX_EP
N_RED = 5
K_PARECIDAS = 3
FEATS = ["carbohidratos_g", "proteinas_g", "grasas_g", "fibra_g", "calorias_kcal",
         "hora_sen", "hora_cos", "g0", "pendiente_pre", "s0",
         "pasos_pre", "pasos_post", "met_caminata_post", "met_pesas_post", "horas_despierto",
         "hc_otras_pre", "hc_otras_post", "met_pesas_pre", "met_caminata_pre"]
ESCALA = np.array([50, 25, 20, 8, 500, 1, 1, 50, 1, 0.3, 1000, 2000, 60, 100, 5, 30, 30, 100, 60], dtype=np.float32)
CENTRO = np.array([40, 20, 15, 4, 450, 0, 0, 130, 0, 0, 0, 1500, 20, 0, 8, 0, 0, 0, 0], dtype=np.float32)
MARCA_FORMATO = "met_pesas_pre"                       # si episodios.csv no la tiene, se rehace
HORAS_PRE_EJ = 3                                       # ejercicio hecho antes de comer que todavia pesa
R_EVENTOS = os.path.join(AQUI, "eventos_registro.csv")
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
    # historial de 15 min de LinkUp: rellena los tramos sin lecturas de 1 min (PC apagada, cortes)
    try:
        h = [(r["utc"], r["mg_dl"]) for r in _leer(os.path.join(AQUI, "linkup_grafico.csv")) if r.get("mg_dl")]
        if h:
            th = np.array([_t(u).timestamp() for u, _ in h])
            gh = np.array([float(v) for _, v in h])
            orden = np.sort(ts)
            pos = np.searchsorted(orden, th)
            cerca = np.minimum(np.abs(th - orden[np.clip(pos - 1, 0, len(orden) - 1)]),
                               np.abs(th - orden[np.clip(pos, 0, len(orden) - 1)]))
            nuevo = cerca > 8 * 60                     # solo donde no hay 1 min a menos de 8 min
            ts = np.concatenate([ts, th[nuevo]])
            g = np.concatenate([g, gh[nuevo]])
    except Exception:
        pass
    o = np.argsort(ts)
    ts, g = ts[o], g[o]
    try:                                               # saltos cortos sin comida ni ejercicio (ducha, presion)
        import artefactos
        ts, g = artefactos.limpiar(ts, g)
    except Exception:
        pass
    return ts, g


def s_en(t0):
    filas = [(r["utc"], r["S"]) for r in _leer(R_S) if r.get("S")]
    if not filas:
        return 0.0
    ts = np.array([_t(u).timestamp() for u, _ in filas])
    i = int(np.argmin(np.abs(ts - t0)))
    return float(filas[i][1]) if abs(ts[i] - t0) < 3600 else 0.0


# ---------------------------------------------------------------- eventos que se mezclan
def otras_comidas(t0, id_excluir=None, hasta=None):
    """Otras comidas registradas que se solapan con la ventana de esta: las de las 2 h previas
    (todavia en digestion) y las de las 2 h siguientes. Devuelve [(dt_min, fila)] con dt
    relativo a t0 (negativo = antes). hasta: no mirar comidas posteriores a ese instante."""
    out = []
    for c in _leer(R_COMIDAS):
        if c["id"] == id_excluir or not c.get("hora_comida_utc"):
            continue
        t = _t(c["hora_comida_utc"]).timestamp()
        if hasta is not None and t > hasta:
            continue
        dt = (t - t0) / 60
        if -VENTANA_MIN < dt <= VENTANA_MIN:
            out.append((dt, c))
    return sorted(out, key=lambda e: e[0])


def _hc_neto(c):
    return max(0.0, _f(c.get("carbohidratos_g")) - _f(c.get("fibra_g")))


def hc_otras(otras):
    """Carbohidratos netos de las otras comidas, pesados por cuanto de su efecto cae en la
    ventana: (previas, posteriores)."""
    pre = sum(_hc_neto(c) * (1 + dt / VENTANA_MIN) for dt, c in otras if dt <= 0)
    post = sum(_hc_neto(c) * (1 - dt / VENTANA_MIN) for dt, c in otras if dt > 0)
    return pre, post


def aporte_otras(otras):
    """Superposicion: lo que las otras comidas suman a dG(t) en esta ventana segun el a priori
    (cada una con su propia curva, corrida en el tiempo)."""
    tot = np.zeros(len(T))
    for dt, c in otras:
        xc = {k: _f(c.get(k)) for k in ("carbohidratos_g", "proteinas_g", "grasas_g", "fibra_g")}
        if dt <= 0:                    # ya estaba en curso: lo que le falta subir/bajar desde t0
            tot += a_priori(xc, T - dt) - a_priori(xc, np.array([-dt]))[0]
        else:                          # empieza despues: se suma desde su hora
            tot += np.where(T >= dt, a_priori(xc, np.clip(T - dt, 0, None)), 0.0)
    return tot


def _hhmm(t):
    return (datetime.fromtimestamp(t, timezone.utc) + ZONA).strftime("%H:%M")


def contexto(t0, otras, futuro=False):
    """Lista legible de lo que se mezcla con esta comida en sus 2 h."""
    txt = []
    for dt, c in otras:
        d = (c.get("descripcion") or "otra comida")[:40]
        hc = _hc_neto(c)
        if dt <= 0:
            txt.append(f"seguía en digestión: {d} (hace {int(round(-dt))}′, {hc:.0f} g HC)")
        else:
            txt.append(f"otra comida a los {int(round(dt))}′: {d} ({hc:.0f} g HC)")
    if not futuro:
        t1 = t0 + VENTANA_MIN * 60
        for a, b, met, act, origen in actividad.ejercicios_en(t0, t1):
            m = (min(b, t1) - max(a, t0)) / 60
            if m >= 3:
                txt.append(f"{act} {int(round(m))}′ (desde el {'inicio' if a <= t0 else str(int(round((a - t0) / 60))) + '′'})")
        for e in _leer(R_EVENTOS):
            if e.get("tipo") == "alba" and e.get("inicio_utc") and e.get("fin_utc"):
                a, b = _t(e["inicio_utc"]).timestamp(), _t(e["fin_utc"]).timestamp()
                if b > t0 and a < t1:
                    txt.append(f"fenómeno del alba ({e.get('categoria', '')})")
                    break
    return txt


def caracteristicas(macros, t0, ts, g, futuro=False, otras=None):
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
    x["horas_despierto"] = float(actividad.horas_despierto(t0))
    x["met_caminata_post"] = x["met_pesas_post"] = 0.0
    # COMBINACION: ejercicio terminado en las HORAS_PRE_EJ h antes de comer (ya se sabe al predecir).
    # Las pesas intensas pueden dejar al higado largando glucosa un buen rato; la caminata, lo contrario.
    x["met_pesas_pre"] = x["met_caminata_pre"] = 0.0
    try:
        import aprendizaje_ejercicio as E
        for a, b, met, act, origen in actividad.ejercicios_en(t0 - HORAS_PRE_EJ * 3600, t0):
            mm = max(0.0, met - 1) * max(0.0, min(b, t0) - max(a, t0 - HORAS_PRE_EJ * 3600)) / 60
            if E.tipo_de(act) == "pesas":
                x["met_pesas_pre"] += mm
            else:
                x["met_caminata_pre"] += mm
    except Exception:
        pass
    if futuro:
        # al predecir, el ejercicio NO entra por la red: se suma aparte su efecto aprendido
        # (aprendizaje_ejercicio), para poder armar escenarios con y sin moverse
        x["pasos_post"] = 0.0
    else:
        import aprendizaje_ejercicio as E
        for a, b, met, act, origen in actividad.ejercicios_en(t0, t1):
            mm = max(0.0, met - 1) * max(0.0, min(b, t1) - max(a, t0)) / 60
            if E.tipo_de(act) == "pesas":
                x["met_pesas_post"] += mm
            else:
                x["met_caminata_post"] += mm
        x["pasos_post"] = float(actividad.pasos_en(t0, t1))
        x["met_caminata_post"] = max(x["met_caminata_post"],
                                     x["pasos_post"] / PASOS_POR_MIN_CAMINATA * (MET_CAMINATA - 1))
    if not x["calorias_kcal"]:
        x["calorias_kcal"] = 4 * x["carbohidratos_g"] + 4 * x["proteinas_g"] + 9 * x["grasas_g"]
    x["hc_otras_pre"], x["hc_otras_post"] = hc_otras(otras or [])
    return x


def vec(x):
    return (np.array([x[k] for k in FEATS], dtype=np.float32) - CENTRO) / ESCALA


# ---------------------------------------------------------------- a priori
def a_priori(x, t=None):
    t = T if t is None else np.asarray(t, dtype=float)
    hc = max(0.0, x.get("carbohidratos_g", 0.0) - x.get("fibra_g", 0.0))
    # el ejercicio no va aca: se suma aparte con su efecto aprendido (aprendizaje_ejercicio)
    a = 1.5 * hc
    tp = float(np.clip(40 + 0.6 * x.get("grasas_g", 0.0) + 0.3 * x.get("proteinas_g", 0.0), 35, 95))
    tt = np.clip(t, 0, None) / tp
    return a * tt * np.exp(1 - tt)


# ---------------------------------------------------------------- episodios
def construir_episodios():
    """Agrega a episodios.csv las comidas cuya ventana de 2 h ya termino."""
    if os.path.isfile(R_EP):                           # formato viejo (sin otras comidas): rehacer
        with open(R_EP, encoding="utf-8") as f:
            cab = f.readline()
        if MARCA_FORMATO not in cab:
            os.replace(R_EP, R_EP.replace(".csv", datetime.now().strftime("_viejo_%Y%m%d_%H%M%S.csv")))
    hechos = {r["id"] for r in _leer(R_EP)}
    ts, g = serie_glucosa()
    ahora = time.time()
    nuevos = []
    for c in _leer(R_COMIDAS):
        if c.get("fuente") == "marca":                 # solo la hora, sin macros: no se aprende como episodio
            continue
        if "excluida" in (c.get("fuente") or ""):       # el usuario la marco como atipica (p. ej. sensor dudoso)
            continue
        if c["id"] in hechos or not c.get("hora_comida_utc"):
            continue
        t0 = _t(c["hora_comida_utc"]).timestamp()
        if ahora < t0 + VENTANA_MIN * 60 + 120:
            continue                                   # todavia esperando las 2 h
        otras = otras_comidas(t0, c["id"])
        ven = (ts >= t0 - 30 * 60) & (ts <= t0 + VENTANA_MIN * 60 + 60)
        dentro = (ts >= t0) & (ts <= t0 + VENTANA_MIN * 60)
        if not ventana_usable(ts[dentro], t0):
            estado = "sin datos suficientes"
            y = np.full(len(T), np.nan)
        else:
            estado = "ok"
            curva = np.interp(t0 + T * 60, ts[ven], g[ven])
            x0 = caracteristicas(c, t0, ts, g, otras=otras)
            y = curva - x0["g0"]
        x = caracteristicas(c, t0, ts, g, otras=otras)
        ctx = contexto(t0, otras)
        fila = {"id": c["id"], "hora_comida_utc": c["hora_comida_utc"], "descripcion": c.get("descripcion", ""),
                "estado": estado, "contexto": " | ".join(ctx), "escenario": "sola" if not ctx else "mezclada",
                **{k: round(v, 4) for k, v in x.items()},
                **{f"dg_{int(t)}": ("" if np.isnan(v) else round(float(v), 2)) for t, v in zip(T, y)}}
        nuevos.append(fila)
    if nuevos:
        campos = ["id", "hora_comida_utc", "descripcion", "estado", "contexto", "escenario"] + FEATS + [f"dg_{int(t)}" for t in T]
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
    # a priori de cada episodio = su comida + lo que aportan las otras comidas mezcladas
    import aprendizaje_ejercicio as E
    est_ej = E.estado()
    P = np.array([a_priori(dict(zip(FEATS, x))) +
                  aporte_otras(otras_comidas(_t(e["hora_comida_utc"]).timestamp(), e["id"])) +
                  E.efecto_real(_t(e["hora_comida_utc"]).timestamp(), T, est_ej)
                  for e, x in zip(eps, X)], dtype=np.float32)
    est["n_mezcladas"] = sum(1 for e in eps if e.get("escenario") == "mezclada")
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
def _corregir(x, est):
    """Correccion aprendida (media y dispersion del ensemble) para un vector x."""
    n = est.get("n_episodios", 0)
    if n >= 3 and os.path.isfile(R_RED):
        import torch
        preds = []
        for sd in torch.load(R_RED, weights_only=True):
            red = _red()
            try:
                red.load_state_dict(sd)
            except RuntimeError:          # red de una version con otras entradas: reentrenar
                return np.zeros(len(T)), np.zeros(len(T))
            red.eval()
            with torch.no_grad():
                preds.append(red(torch.tensor(vec(x)[None]))[0].numpy() * 30.0)
        preds = np.array(preds)
        return preds.mean(0), preds.std(0)
    return np.zeros(len(T)), np.zeros(len(T))


def predecir(macros, t0=None):
    """Curva esperada para una comida (antes de comer). macros: dict con *_g y calorias.
    Tiene en cuenta las comidas registradas en las 2 h previas que siguen en digestion
    y arma escenarios posibles para lo que puede pasar despues (moverse o no)."""
    t0 = time.time() if t0 is None else t0
    ts, g = serie_glucosa()
    otras = otras_comidas(t0, macros.get("id"), hasta=max(t0, time.time()))
    otras = [(dt, c) for dt, c in otras if dt <= 0]      # lo posterior todavia no se sabe
    est = estado()
    n = est.get("n_episodios", 0)
    sig_base = np.array(est["sigma_t"]) if est.get("sigma_t") and n >= 3 else 8 + 0.25 * T

    import aprendizaje_ejercicio as E
    est_ej = E.estado()
    x = caracteristicas(macros, t0, ts, g, futuro=True, otras=otras)
    pri0 = a_priori(x) + aporte_otras(otras)
    corr, disp = _corregir(x, est)
    base = pri0 + corr                                  # sin ejercicio
    sig = np.sqrt(sig_base ** 2 + disp ** 2)
    INICIO_EJ = 10.0                                    # el ejercicio arranca 10' despues de comer

    def efecto_esc(cam, pesas=0.0):
        e = np.zeros(len(T))
        if cam > 0:
            e += E.efecto("caminata", cam, MET_CAMINATA, INICIO_EJ, T, est_ej)
        if pesas > 0:
            e += E.efecto("pesas", pesas, actividad.ACTIVIDADES["pesas intenso"], INICIO_EJ, T, est_ej)
        return e

    elegida = _f(macros.get("caminata_min"))
    pesas_el = _f(macros.get("pesas_min"))
    dg = base + efecto_esc(elegida, pesas_el)
    pri = pri0 + efecto_esc(elegida, pesas_el)
    g0 = x["g0"]
    curva = g0 + dg
    i_pico = int(np.argmax(curva))
    escenarios = []
    opciones = [(c, 0.0) for c in sorted({0.0, 15.0, 30.0, elegida})]
    if est_ej.get("tipos", {}).get("pesas", {}).get("n") or pesas_el:
        opciones.append((0.0, pesas_el or 30.0))
    n_cam = est_ej.get("tipos", {}).get("caminata", {}).get("n", 0)
    for cam, pes in opciones:
        cc = g0 + base + efecto_esc(cam, pes)
        k = int(np.argmax(cc))
        nombre = ("sin moverte" if cam == 0 and pes == 0 else
                  f"con pesas {int(pes)}′ después" if pes else f"caminando {int(cam)}′ después")
        escenarios.append({"nombre": nombre, "caminata_min": cam, "pesas_min": pes,
                           "elegido": cam == elegida and pes == pesas_el,
                           "fuente": ("tus sesiones" if (pes and est_ej["tipos"]["pesas"].get("n")) or
                                      (cam and n_cam) else "genérico") if (cam or pes) else "",
                           "pico_mg_dl": round(float(cc[k]), 0), "pico_min": int(T[k]),
                           "min_sobre_180": int(PASO_MIN * np.sum(cc > 180)),
                           "g": [round(float(v), 1) for v in cc]})
    # comidas parecidas (solo con las que no estuvieron mezcladas, si hay)
    eps, X, Y = episodios_validos()
    parecidas = []
    if len(eps):
        m = np.array([0, 1, 2, 3])
        d = np.sqrt((((X[:, m] - np.array([x[FEATS[j]] for j in m])) / ESCALA[m]) ** 2).sum(1))
        d = d + np.array([0.5 if e.get("escenario") == "mezclada" else 0.0 for e in eps])
        for i in np.argsort(d)[:K_PARECIDAS]:
            parecidas.append({"descripcion": eps[i]["descripcion"], "hora": eps[i]["hora_comida_utc"],
                              "distancia": round(float(d[i]), 2), "contexto": eps[i].get("contexto", ""),
                              "carbohidratos_g": float(X[i, 0]), "proteinas_g": float(X[i, 1]),
                              "grasas_g": float(X[i, 2]), "g0": float(X[i, 7]),
                              "dg": [round(float(v), 1) for v in Y[i]]})
    return {"t_min": T.tolist(), "g0": round(g0, 1), "pendiente_pre": round(x["pendiente_pre"], 2),
            "g": [round(float(v), 1) for v in curva],
            "lo": [round(float(v), 1) for v in curva - 1.28 * sig],
            "hi": [round(float(v), 1) for v in curva + 1.28 * sig],
            "a_priori": [round(float(g0 + v), 1) for v in pri],
            "pico_mg_dl": round(float(curva[i_pico]), 0), "pico_min": int(T[i_pico]),
            "min_sobre_180": int(PASO_MIN * np.sum(curva > 180)),
            "n_episodios": n, "modo": est.get("modo", "solo a priori"),
            "caminata_min": elegida, "pesas_min": pesas_el,
            "horas_despierto": round(x["horas_despierto"], 1),
            "confianza": "baja" if n < 10 else ("media" if n < 40 else "alta"),
            "contexto": contexto(t0, otras, futuro=True), "escenarios": escenarios,
            "parecidas": parecidas}


def actualizar():
    """Llamada periodica: arma episodios nuevos (ejercicio primero) y, si hay, reentrena."""
    import aprendizaje_ejercicio as E
    try:
        _, nuevos_ej = E.actualizar()
    except Exception:
        nuevos_ej = []
    nuevos = construir_episodios()
    if nuevos_ej and not nuevos:                        # cambio lo aprendido del ejercicio
        return entrenar(), []
    if nuevos or not os.path.isfile(R_EST):
        return entrenar(), nuevos
    return estado(), []
