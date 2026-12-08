"""
Aprendizaje de la respuesta de la glucosa al EJERCICIO (caminata y pesas por separado).

Cada sesion registrada en ejercicios.csv (boton de caminata, pesas, o cargada a mano) se
convierte en un EPISODIO cuando pasan DESPUES minutos desde que empezo:

    dG(t) = G(t) - G(inicio)      para t = -15 ... +120 min (cada minuto)

A esa curva se le resta lo que aportan las comidas que se mezclan (las de las 2 h previas
todavia en digestion y las que caen durante la ventana), con la misma superposicion que usa
el aprendizaje de comidas. Lo que queda es el EFECTO NETO del ejercicio.

Modelo por tipo (caminata / pesas):
  * generico : caminata baja ~0,35 mg/dL por minuto (a 4,3 MET) mientras dura y despues
               vuelve de a poco; pesas sube ~0,3 mg/dL por minuto (hormonas contrarreguladoras).
  * aprendido: el promedio de lo que tus sesiones difieren del generico (escalado por la
               duracion), encogido hacia 0 cuando hay pocas sesiones.

Lo usan: el aprendizaje de comidas (resta el ejercicio real de cada comida antes de aprender)
y la prediccion (escenarios "caminando 15' despues", "con pesas").

Archivos: episodios_ejercicio.csv, modelos/ejercicio_estado.json
"""
import csv, json, os, time
from datetime import datetime, timezone
import numpy as np
import actividad
import aprendizaje as A

R_EP = os.path.join(A.AQUI, "episodios_ejercicio.csv")
R_EST = os.path.join(A.DIR_MOD, "ejercicio_estado.json")
ANTES, DESPUES = 15, 120
TE = np.arange(-ANTES, DESPUES + 1)
COBERTURA = 0.7
TIPOS = ("caminata", "pesas")
ENCOGER = 2.0                     # con n sesiones lo aprendido pesa n / (n + ENCOGER)
SUAVE = 21                        # min: suavizado del residuo aprendido


def tipo_de(actividad_txt):
    a = (actividad_txt or "").lower()
    if "pesa" in a or "muscul" in a:
        return "pesas"
    if any(k in a for k in ("camin", "correr", "trote", "bici", "spinning", "nadar")):
        return "caminata"
    return "otro"


def sesiones(hasta=None):
    """Ejercicios registrados (no los habituales del perfil): [(t0, minutos, met, actividad, tipo, origen)]."""
    out = []
    for r in actividad._leer(actividad.R_EJ):
        try:
            t0 = A._t(r["inicio_utc"]).timestamp()
            m = float(r["minutos"])
        except (KeyError, ValueError):
            continue
        if hasta is not None and t0 > hasta:
            continue
        out.append((t0, m, A._f(r.get("met"), 4.0), r.get("actividad", ""), tipo_de(r.get("actividad")),
                    r.get("origen", "")))
    return sorted(out)


# ---------------------------------------------------------------- generico
def generico(tipo, minutos, met=None, t=TE):
    """Efecto generico (mg/dL respecto del inicio) en los minutos t relativos al inicio."""
    t = np.asarray(t, dtype=float)
    if tipo == "pesas":
        tasa, tau = 0.3 * ((met or 6.0) - 1) / 5.0, 45.0
    elif tipo == "caminata":
        tasa, tau = -0.35 * ((met or 4.3) - 1) / 3.3, 60.0
    else:
        return np.zeros_like(t)
    d = max(1.0, float(minutos))
    durante = tasa * np.clip(t, 0, d)
    despues = np.where(t > d, np.exp(-(t - d) / tau), 1.0)
    return durante * despues


# ---------------------------------------------------------------- comidas mezcladas
def aporte_comidas(t0, t=TE):
    """Lo que suman las comidas de alrededor a dG(t) (respecto del instante t0), por superposicion."""
    tot = np.zeros(len(t))
    for c in A._leer(A.R_COMIDAS):
        if not c.get("hora_comida_utc"):
            continue
        dt = (A._t(c["hora_comida_utc"]).timestamp() - t0) / 60
        if not (-A.VENTANA_MIN < dt <= DESPUES):
            continue
        xc = {k: A._f(c.get(k)) for k in ("carbohidratos_g", "proteinas_g", "grasas_g", "fibra_g")}
        tot += A.a_priori(xc, np.asarray(t, float) - dt) - A.a_priori(xc, np.array([-dt]))[0]
    return tot


def comidas_cerca(t0):
    txt = []
    for c in A._leer(A.R_COMIDAS):
        if not c.get("hora_comida_utc"):
            continue
        dt = (A._t(c["hora_comida_utc"]).timestamp() - t0) / 60
        if -A.VENTANA_MIN < dt <= DESPUES:
            d = (c.get("descripcion") or "comida")[:40]
            txt.append(f"{d} ({'hace ' + str(int(round(-dt))) if dt <= 0 else 'a los ' + str(int(round(dt)))}′, "
                       f"{A._hc_neto(c):.0f} g HC)")
    return txt


# ---------------------------------------------------------------- episodios
def construir():
    hechos = {r["id"] for r in A._leer(R_EP)}
    ts, g = A.serie_glucosa()
    ahora = time.time()
    nuevos = []
    for t0, m, met, act, tp, origen in sesiones():
        id_ = datetime.fromtimestamp(t0, timezone.utc).strftime("%Y%m%d%H%M%S")
        if id_ in hechos or tp == "otro" or ahora < t0 + DESPUES * 60 + 120:
            continue
        ven = (ts >= t0 + TE[0] * 60 - 300) & (ts <= t0 + TE[-1] * 60 + 300)
        estado = "ok"
        if ven.sum() < COBERTURA * len(TE):
            estado = "sin datos suficientes"
            dg = neto = np.full(len(TE), np.nan)
            g0 = pend = np.nan
        else:
            curva = np.interp(t0 + TE * 60, ts[ven], g[ven])
            g0 = float(np.interp(t0, ts[ven], g[ven]))
            pre = (ts >= t0 - 1800) & (ts <= t0)
            pend = float(np.polyfit((ts[pre] - t0) / 60, g[pre], 1)[0]) if pre.sum() >= 2 else 0.0
            dg = curva - g0
            neto = dg - aporte_comidas(t0)
        ctx = comidas_cerca(t0)
        fila = {"id": id_, "inicio_utc": datetime.fromtimestamp(t0, timezone.utc).isoformat(timespec="seconds"),
                "tipo": tp, "actividad": act, "minutos": round(m, 1), "met": met, "origen": origen,
                "estado": estado, "g0": "" if np.isnan(g0) else round(g0, 1),
                "pendiente_pre": "" if np.isnan(pend) else round(pend, 3),
                "contexto": " | ".join(ctx), "escenario": "mezclada" if ctx else "sola",
                **{f"dg_{int(t)}": ("" if np.isnan(v) else round(float(v), 2)) for t, v in zip(TE, dg)},
                **{f"neto_{int(t)}": ("" if np.isnan(v) else round(float(v), 2)) for t, v in zip(TE, neto)}}
        nuevos.append(fila)
    if nuevos:
        campos = list(nuevos[0].keys())
        nuevo_arch = not os.path.isfile(R_EP)
        with open(R_EP, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=campos)
            if nuevo_arch:
                w.writeheader()
            w.writerows(nuevos)
    return nuevos


def _validos(tipo):
    eps = [r for r in A._leer(R_EP) if r.get("estado") == "ok" and r.get("tipo") == tipo]
    N = np.array([[float(r[f"neto_{int(t)}"]) for t in TE] for r in eps]) if eps else np.zeros((0, len(TE)))
    return eps, N


def entrenar():
    est = {"actualizado": datetime.now().isoformat(timespec="seconds"), "t_min": TE.tolist(), "tipos": {}}
    for tp in TIPOS:
        eps, N = _validos(tp)
        n = len(eps)
        if n == 0:
            est["tipos"][tp] = {"n": 0}
            continue
        mins = np.array([float(e["minutos"]) for e in eps])
        G = np.array([generico(tp, float(e["minutos"]), A._f(e.get("met"), None) or None) for e in eps])
        # residuo promedio (pesado por duracion: las sesiones largas dicen mas del ejercicio y
        # menos de lo que pasaba alrededor), suavizado y encogido hacia 0 con pocas sesiones
        R = N - G
        w = n / (n + ENCOGER)
        rbar = np.average(R, axis=0, weights=mins) * w
        k = SUAVE // 2
        rbar = np.convolve(np.pad(rbar, k, mode="edge"), np.ones(SUAVE) / SUAVE, mode="valid")
        i30, i60 = list(TE).index(30), list(TE).index(60)
        est["tipos"][tp] = {
            "n": n, "minutos_medio": round(float(mins.mean()), 1), "peso_aprendido": round(w, 2),
            "residuo": [round(float(v), 2) for v in rbar],
            "neto_medio": [round(float(v), 1) for v in N.mean(0)],
            "cambio_30": round(float(N[:, i30].mean()), 1), "cambio_60": round(float(N[:, i60].mean()), 1),
            "cambio_fin": round(float(np.mean([np.interp(m, TE, fila) for m, fila in zip(mins, N)])), 1),
            "rmse_generico": round(float(np.sqrt(np.mean((N - G) ** 2))), 1),
            "n_mezcladas": sum(1 for e in eps if e.get("escenario") == "mezclada"),
        }
    os.makedirs(A.DIR_MOD, exist_ok=True)
    json.dump(est, open(R_EST, "w"), indent=1)
    return est


def estado():
    if os.path.isfile(R_EST):
        return json.load(open(R_EST))
    return {"tipos": {}}


def efecto(tipo, minutos, met=None, inicio=0.0, t=None, est=None):
    """Efecto esperado (mg/dL) de una sesion que empieza `inicio` min despues del origen de t,
    medido respecto del origen. Generico + lo aprendido de tus sesiones."""
    t = A.T if t is None else np.asarray(t, float)
    est = estado() if est is None else est
    info = est.get("tipos", {}).get(tipo, {})

    def curva(tt):
        tt = np.asarray(tt, float)
        e = generico(tipo, minutos, met, tt)
        if info.get("n"):
            escala = float(np.clip(minutos / max(1.0, info["minutos_medio"]), 0.5, 2.0))
            r = np.interp(tt, TE, info["residuo"]) * escala
            e = e + np.where(tt >= 0, r, 0.0)
        return np.where(tt < 0, 0.0, e)
    return curva(t - inicio) - curva(np.array([-inicio]))[0]


def efecto_real(t0, t=None, est=None):
    """Efecto del ejercicio registrado que se solapa con [t0, t0 + 2 h] (para las comidas)."""
    t = A.T if t is None else np.asarray(t, float)
    est = estado() if est is None else est
    tot = np.zeros(len(t))
    for a, m, met, act, tp, _ in sesiones():
        ini = (a - t0) / 60
        if tp != "otro" and ini + m > 0 and ini < t[-1]:
            tot += efecto(tp, m, met, ini, t, est)
    return tot


def resumen(n=6):
    est = estado()
    eps = A._leer(R_EP)[::-1][:n]
    ult = [{"inicio": e["inicio_utc"], "tipo": e["tipo"], "actividad": e["actividad"], "minutos": e["minutos"],
            "estado": e["estado"], "contexto": e.get("contexto", ""),
            "cambio_fin": (round(float(np.interp(float(e["minutos"]), TE,
                                                 [float(e[f"neto_{int(t)}"]) for t in TE])), 1)
                           if e["estado"] == "ok" else None)} for e in eps]
    return {**est, "ultimos": ult}


def actualizar():
    nuevos = construir()
    if nuevos or not os.path.isfile(R_EST):
        return entrenar(), nuevos
    return estado(), []


def predecir(d, t0=None):
    """Pronostico de 2 h de una sesion de ejercicio SIN comida nueva: lo que ya estaba en
    digestion + el efecto aprendido del ejercicio. Misma forma que aprendizaje.predecir."""
    t0 = time.time() if t0 is None else t0
    ts, g = A.serie_glucosa()
    pre = (ts >= t0 - 1800) & (ts <= t0)
    g0 = float(np.interp(t0, ts[pre], g[pre])) if pre.sum() >= 2 else (float(g[-1]) if len(g) else 120.0)
    otras = [(dt, c) for dt, c in A.otras_comidas(t0, hasta=max(t0, time.time())) if dt <= 0]
    base = A.aporte_otras(otras)
    est = estado()
    tp = d.get("tipo", "caminata")
    m = A._f(d.get("minutos"), 30.0)
    met = A._f(d.get("met"), None) or (actividad.ACTIVIDADES["pesas intenso"] if tp == "pesas"
                                       else actividad.ACTIVIDADES["caminar a paso ligero"])
    ini = A._f(d.get("inicio_min"), 0.0)
    info = est.get("tipos", {}).get(tp, {})
    sig = 6 + 0.12 * A.T + (info.get("rmse_generico") or 10) * 0.5
    opciones = [("sin ejercicio", None)]
    for mm in sorted({15.0, 30.0, m}):
        opciones.append((f"{'pesas' if tp == 'pesas' else 'caminata'} {int(mm)}′", mm))
    escenarios, curva = [], None
    for nombre, mm in opciones:
        e = efecto(tp, mm, met, ini, A.T, est) if mm else np.zeros(len(A.T))
        cc = g0 + base + e
        k = int(np.argmax(cc)) if tp == "pesas" else int(np.argmin(cc))
        sel = mm == m
        if sel:
            curva = cc
        escenarios.append({"nombre": nombre, "elegido": sel, "pico_mg_dl": round(float(cc.max()), 0),
                           "pico_min": int(A.T[int(np.argmax(cc))]), "min_mg_dl": round(float(cc.min()), 0),
                           "min_sobre_180": int(np.sum(cc > 180)), "min_bajo_70": int(np.sum(cc < 70)),
                           "fuente": ("tus sesiones" if info.get("n") else "genérico") if mm else "",
                           "g": [round(float(v), 1) for v in cc]})
    return {"t_min": A.T.tolist(), "g0": round(g0, 1), "g": [round(float(v), 1) for v in curva],
            "lo": [round(float(v), 1) for v in curva - 1.28 * sig],
            "hi": [round(float(v), 1) for v in curva + 1.28 * sig],
            "escenarios": escenarios, "contexto": A.contexto(t0, otras, futuro=True),
            "n_episodios": info.get("n", 0), "confianza": "baja" if info.get("n", 0) < 5 else "media",
            "parecidas": [], "tipo": tp, "solo_ejercicio": True}
