"""
Modelo de Langevin con retardo a 1 MINUTO (variante en paralelo al de la tesis).

Misma SDDE (ec. 4.3) e integrador de la tesis (glucosa.sdde._integrar, Euler-Maruyama,
paso 0,5 min, saturaciones y recortes), pero alimentada con la glucosa de LibreLinkUp
cada 1 minuto en vez de la grilla de 15 min:

  * S(t) a 1 min con glucosa.forzamiento.forzamiento escalado a la MISMA escala fisica
    que la tesis: dt = 1 min, ventana de varianza 150 muestras (= 10 x 15 min),
    corte DCT 0,35/15 (misma frecuencia de corte en ciclos/min), gamma = 0,5.
  * B(t): media por bloques de 3 dias (4320 muestras).
  * Simulacion: S constante en cada minuto (2 pasos finos), filtro Savitzky-Golay de
    15 min (31 pasos finos) como en la tesis, submuestreo a 1 min.
  * Calibracion (Optuna/TPE, 300 ensayos, arranque en caliente): costo J(theta) de la
    tesis (sdde.costo) evaluado sobre la serie DIEZMADA a 15 min (para que H x C, beta y
    las metricas clinicas sean comparables con los capitulos) + 100 x RMSE a 1 min
    (aprovecha la resolucion fina).
  * PRONOSTICO: desde el ultimo dato real, integra la SDDE hacia adelante 60 min con la
    historia observada como condicion inicial (retardo incluido) y un ensamble de 100
    ruidos. Se calculan DOS pronosticos: con el S(t) futuro que estima red_S.py y con
    S(t) = 0 (referencia, sin nueva ingesta ni actividad). El borde provisional de S
    (ultimos 75 min) tambien se reemplaza por la estimacion de la red.
    Cada pronostico se registra y, cuando llegan los datos reales, se mide el error a
    15, 30 y 60 min: es la metrica de capacidad PREDICTIVA (la otra es reconstruccion).

Salidas: langevin1_actual.csv, langevin1_parametros.csv, langevin1_pronostico.csv,
         langevin1_pronosticos.csv
"""
import os, sys, time
from datetime import datetime, timezone
import numpy as np
import pandas as pd
from scipy.signal import savgol_filter

AQUI = os.path.dirname(os.path.abspath(__file__))
from tesis import REPO                    # repositorio de la tesis (ver tesis.py)
from glucosa import sdde
from glucosa.forzamiento import forzamiento

DT = 1.0
RAZON = int(DT / sdde.DT_SIM)            # 2 pasos finos por minuto
VENTANA_S = 150                          # 10 muestras de 15 min
CORTE_DCT = 0.35 / 15
N_MAX = 3 * 1440                         # hasta 3 dias de historia a 1 min
N_MIN = 120                              # 2 h minimo para calibrar
HUECO_MAX = 10                           # min: huecos mas largos cortan la serie
N_ENSAYOS = 300
HORIZONTE = 120                          # min de pronostico (2 h)
FUT_RED = 120                            # min de S futura que estima la red (como maximo; se usa lo que traiga s_red.csv)
N_ENS = 100
R_GLU = os.path.join(AQUI, "linkup_actual.csv")
R_ACT = os.path.join(AQUI, "langevin1_actual.csv")
R_PAR = os.path.join(AQUI, "langevin1_parametros.csv")
R_PRO = os.path.join(AQUI, "langevin1_pronostico.csv")
R_LOG = os.path.join(AQUI, "langevin1_pronosticos.csv")
R_SRED = os.path.join(AQUI, "s_red.csv")
R_BORDE = os.path.join(AQUI, "langevin1_borde.csv")   # pronostico desde el inicio del borde (-75 min)


def s_red(ultimo):
    """Estimacion de la red (red_S.py) alineada al ultimo minuto: (borde[-74..0], futuro[1..HORIZONTE]) o None."""
    try:
        d = pd.read_csv(R_SRED, parse_dates=["utc"])
        m = ((d["utc"] - ultimo).dt.total_seconds() / 60).round().astype(int).to_numpy()
        if abs(int(m[d["tipo"].to_numpy() == "borde"].max())) > 10:
            return None                                   # estimacion vieja: no se usa
        v = d["s_hat"].to_numpy()
        borde = np.interp(np.arange(-74, 1), m, v)
        fut = int(min(FUT_RED, HORIZONTE, max(1, m.max())))      # 60 con la red vieja, 120 con la nueva
        futuro = np.interp(np.arange(1, fut + 1), m, v)
        # mas alla de lo que estima la red, S relaja a 0 con la misma constante que la extrapolacion
        resto = futuro[-1] * np.exp(-np.arange(1, HORIZONTE - fut + 1) / TAU_S)
        return borde, np.concatenate([futuro, resto])
    except Exception:
        return None


MEDIANA_NUEVO = 5                        # min: ventana de la mediana en las primeras horas del sensor
HORAS_NUEVO = 24                         # h: un sensor recien puesto mete saltos sueltos (filamento asentandose)


def inicios_sensor():
    """Momentos en que arranco cada sensor (utc - min_sensor), uno por numero de serie."""
    try:
        d = pd.read_csv(R_GLU, usecols=["utc", "min_sensor", "sensor_sn"], parse_dates=["utc"])
        d = d.dropna(subset=["min_sensor"])
        ini = d["utc"] - pd.to_timedelta(d["min_sensor"].astype(float), unit="min")
        return ini.groupby(d["sensor_sn"]).median().sort_values()
    except Exception:
        return pd.Series(dtype="datetime64[ns, UTC]")


def filtro_sensor_nuevo(g):
    """Mediana movil de 5 min solo en las primeras 24 h de cada sensor: saca los saltos sueltos
    sin atrasar la curva. Fuera de ese periodo la serie queda igual."""
    try:
        ini = inicios_sensor()
        if not len(ini) or not len(g):
            return g
        ti = pd.DatetimeIndex(ini)
        ti = (ti.tz_convert("UTC").tz_localize(None) if ti.tz is not None else ti).to_numpy()
        gi = g.index.tz_convert("UTC").tz_localize(None) if g.index.tz is not None else g.index
        pos = np.searchsorted(ti, gi.to_numpy(), side="right") - 1
        edad = pd.Series(gi.to_numpy() - ti[np.maximum(pos, 0)], index=g.index).where(pos >= 0)
        nuevo = (edad < pd.Timedelta(hours=HORAS_NUEVO)).to_numpy()
        if not nuevo.any():
            return g
        med = g.rolling(MEDIANA_NUEVO, center=True, min_periods=1).median()
        return g.where(~nuevo, med)
    except Exception:
        return g


def serie_1min():
    d = pd.read_csv(R_GLU, parse_dates=["utc"]).dropna(subset=["mg_dl"])
    s = d.drop_duplicates("utc").set_index("utc")["mg_dl"].astype(float).sort_index()
    s.index = s.index.floor("min")
    s = s[~s.index.duplicated(keep="last")]
    salto = s.index.to_series().diff() > pd.Timedelta(minutes=HUECO_MAX)
    if salto.any():
        s = s[s.index >= s.index[salto.to_numpy()][-1]]
    grilla = pd.date_range(s.index[0], s.index[-1], freq="1min")
    g = s.reindex(s.index.union(grilla)).interpolate("time").reindex(grilla)
    g = filtro_sensor_nuevo(g)
    return g.iloc[-N_MAX:]


SUAVE_V = 31                             # min: G se suaviza antes de derivar


CAJA = 15                                # min: el historial de 15 min es la media centrada de 15 lecturas
MEDIA_CAJA = CAJA // 2                   # minutos "futuros" que necesita la ultima caja


def s_1min(g, idx=None, g_fut=None):
    """S(t) en la escala de la tesis a partir de las lecturas de 1 min.

    1) Se reconstruye el historial de 15 min como lo hace Abbott: media de 15 lecturas de 1 min
       centrada en cada instante. Para la ultima caja faltan 7 min de futuro: se completan con el
       pronostico del modelo (g_fut) o, si no hay, repitiendo el ultimo valor.
    2) Esa serie se muestrea cada 15 min (alineada al ultimo minuto) y se antepone la historia de
       15 min del sensor (LibreView + LinkUp) para que la envolvente E tenga contexto de dias.
    3) Se aplica forzamiento() de la tesis tal cual (dt = 15, ventana 10, corte DCT 0.35) y S se
       interpola a cada minuto. Asi S queda en la misma escala con la que se calibra theta a 15 min.
    Sin idx (uso viejo) cae al suavizado Savitzky-Golay."""
    g = np.asarray(g, dtype=float)
    if idx is None:
        return s_1min_sg(g)
    idx = pd.DatetimeIndex(idx)
    fut = np.full(MEDIA_CAJA, g[-1]) if g_fut is None else np.asarray(g_fut[:MEDIA_CAJA], float)
    ext = pd.Series(np.concatenate([g, fut]),
                    index=pd.date_range(idx[0], periods=len(g) + len(fut), freq="1min"))
    caja = ext.rolling(CAJA, center=True, min_periods=CAJA // 2 + 1).mean().iloc[:len(g)]
    rejilla = pd.date_range(end=idx[-1], periods=len(g) // CAJA + 1, freq=f"{CAJA}min")
    rejilla = rejilla[rejilla >= idx[0] + pd.Timedelta(minutes=MEDIA_CAJA)]
    reciente = caja.reindex(rejilla)
    try:
        h = historia_15min()
        h = h[h.index < rejilla[0] - pd.Timedelta(minutes=10)]
    except Exception:
        h = pd.Series(dtype=float)
    if len(h):
        k = (rejilla[0] - h.index[0]) // pd.Timedelta(minutes=CAJA)        # cajas hacia atras
        atras = rejilla[0] - pd.Timedelta(minutes=CAJA) * np.arange(k, 0, -1)
        viejo = h.reindex(h.index.union(atras)).interpolate("time").reindex(atras)
        serie15 = pd.concat([viejo, reciente]).dropna()
    else:
        serie15 = reciente.dropna()
    serie15 = serie15.iloc[-1152:]
    if len(serie15) < 12:
        return s_1min_sg(g)
    s15 = forzamiento(serie15.to_numpy(), dt=15.0)
    x15 = serie15.index.astype("int64").to_numpy() / 6e10
    return np.interp(idx.astype("int64").to_numpy() / 6e10, x15, s15)


def s_1min_sg(g):
    # La tesis deriva G muestreada cada 15 min (diferencia centrada = 30 min de base).
    # A 1 min, LinkUp entrega enteros y la derivada cruda es ruido de cuantizacion
    # (+-1 mg/dL/min) que tanh satura: S cambiaba de signo minuto a minuto.
    # Se suaviza G con Savitzky-Golay de 31 min (equivalente a esa base) y recien
    # despues se aplica el forzamiento de la tesis tal cual.
    g = np.asarray(g, dtype=float)
    if len(g) > SUAVE_V:
        g = savgol_filter(g, SUAVE_V, 2, mode="interp")
    return forzamiento(g, dt=DT, gamma=0.5, ventana=VENTANA_S, corte_dct=CORTE_DCT)


def leer_csv_flexible(ruta):
    """Lee un CSV aunque filas nuevas tengan mas columnas que el encabezado."""
    import csv
    with open(ruta, newline="", encoding="utf-8") as f:
        filas = list(csv.reader(f))
    if not filas:
        return pd.DataFrame()
    cab = filas[0]
    ancho = max(len(r) for r in filas)
    cab = cab + [f"col{i}" for i in range(len(cab), ancho)]
    return pd.DataFrame([r + [""] * (ancho - len(r)) for r in filas[1:]], columns=cab).replace("", np.nan)


def agregar_fila(ruta, fila):
    """Agrega una fila reescribiendo el archivo con la union de columnas."""
    previo = leer_csv_flexible(ruta) if os.path.isfile(ruta) else pd.DataFrame()
    pd.concat([previo, pd.DataFrame([fila])], ignore_index=True).to_csv(ruta, index=False)


HORAS_REF = 72                           # B(t) de la tesis: media de bloques de 3 dias


def nivel_largo():
    """Media de las ultimas 72 h juntando historial de 15 min (LinkUp) y lecturas de 1 min.
    Con pocas horas a 1 min la media del buffer queda sesgada por el ultimo pico."""
    try:
        partes = [pd.read_csv(os.path.join(AQUI, f), parse_dates=["utc"])[["utc", "mg_dl"]]
                  for f in ("libreview_sensor.csv", "linkup_grafico.csv", "linkup_actual.csv")
                  if os.path.isfile(os.path.join(AQUI, f))]
        d = pd.concat(partes).dropna(subset=["mg_dl"])
        d = d[d["utc"] >= d["utc"].max() - pd.Timedelta(hours=HORAS_REF)]
        d = d.set_index("utc")["mg_dl"].astype(float).sort_index().resample("15min").mean().dropna()
        return float(d.mean()) if len(d) >= 16 else None
    except Exception:
        return None


def historia_15min():
    """Serie de 15 min del sensor: LibreView (exportado) + historial y lecturas de LinkUp."""
    partes = [pd.read_csv(os.path.join(AQUI, f), parse_dates=["utc"])[["utc", "mg_dl"]]
              for f in ("libreview_sensor.csv", "linkup_grafico.csv", "linkup_actual.csv")
              if os.path.isfile(os.path.join(AQUI, f))]
    d = pd.concat(partes).dropna(subset=["mg_dl"])
    return d.set_index("utc")["mg_dl"].astype(float).sort_index().resample("15min").mean().dropna()


BLOQUE = pd.Timedelta(days=sdde.DIAS_BLOQUE)
MIN_BLOQUE = 96                          # muestras de 15 min (1 dia) para confiar en la media del bloque


# Referencia B(t): "24h" = media causal de las ultimas 24 h (nivel lento continuo);
# "bloques" = bloques de 3 dias de la tesis (version anterior). Cambiar aca para volver atras.
MODO_REFERENCIA = "24h"
VENTANA_REF = pd.Timedelta(hours=24)
MIN_REF_24H = 48                         # muestras de 15 min (12 h) para confiar en la media movil


def referencia(g, idx=None):
    """B(t) usado por el modelo. Con MODO_REFERENCIA = "24h": media de la glucosa de 15 min en la
    ventana (t - 24 h, t], solo con datos pasados (causal). Si en esa ventana hay menos de 12 h de
    datos, se usa la referencia por bloques de 3 dias."""
    if MODO_REFERENCIA == "24h" and idx is not None:
        try:
            h = historia_15min()
            media = h.rolling(VENTANA_REF).mean()
            cuenta = h.rolling(VENTANA_REF).count()
            media[cuenta < MIN_REF_24H] = np.nan
            t = pd.DatetimeIndex(idx)
            if t.tz is None and media.index.tz is not None:
                t = t.tz_localize(media.index.tz)
            b = media.reindex(media.index.union(t)).ffill().reindex(t).to_numpy(dtype=float)
            if np.isfinite(b).all():
                return b
            bb = referencia_bloques(g, idx)
            return np.where(np.isfinite(b), b, bb)
        except Exception:
            pass
    return referencia_bloques(g, idx)


def referencia_bloques(g, idx=None):
    """B(t) de la tesis: media de la glucosa en bloques de 3 dias, constante dentro de cada bloque.
    Los bloques se cuentan desde el primer dato del sensor (como referencia_por_bloques sobre la serie
    completa). En tiempo real el bloque en curso esta incompleto: si todavia tiene menos de 1 dia de
    datos se usa la media del bloque anterior."""
    if idx is not None:
        try:
            h = historia_15min()
            t0 = h.index[0]
            nb = ((h.index - t0) // BLOQUE).astype(int)
            medias = h.groupby(nb).mean(); cuenta = h.groupby(nb).size()
            def media_de(k):
                if k in medias.index and (cuenta[k] >= MIN_BLOQUE or k - 1 not in medias.index):
                    return float(medias[k])
                return float(medias.get(k - 1, h.mean()))
            k_idx = ((pd.DatetimeIndex(idx) - t0) // BLOQUE).astype(int)
            return np.array([media_de(max(k, 0)) for k in k_idx], dtype=float)
        except Exception:
            pass
    b = np.zeros(len(g))
    for i in range(0, len(g), 3 * 1440):
        b[i:i + 3 * 1440] = g[i:i + 3 * 1440].mean()
    return b


def simular(g, s, b, ruido, alpha, tau_d, k_f, beta_n, delta_b):
    n = len(g)
    fina = sdde._integrar(np.repeat(s, RAZON).astype(np.float64), alpha, int(tau_d / sdde.DT_SIM), k_f,
                          beta_n, np.repeat(b, RAZON).astype(np.float64), delta_b, g[0], sdde.G_MIN,
                          sdde.G_MAX, ruido, sdde.DT_SIM, sdde.F_MAX)
    suave = savgol_filter(fina, window_length=sdde.VENTANA_SG, polyorder=3, mode="nearest")
    suave[0] = fina[0]
    return suave[::RAZON][:n]


def costo(g, gs, obj):
    j = sdde.costo(g[::15], gs[::15], obj)
    return j + 100 * float(np.sqrt(np.mean((gs - g) ** 2)))


def objetivos(g):
    from glucosa import ordinal, espectral
    g15 = g[::15]
    h, c = ordinal.hxc(g15)
    cl = sdde.metricas_clinicas(g15)
    return dict(TBR=cl["TBR"], TIR=cl["TIR"], TAR=cl["TAR"], H=h, C=c,
                bc=espectral.beta_periodograma(g15), LLE=np.nan)


def theta_15min():
    r = os.path.join(AQUI, "langevin_parametros.csv")
    try:
        u = pd.read_csv(r).iloc[-1]
        if int(u.get("n_buffer", 0)) < 96:   # menos de 1 dia: no sirve de guia
            return None
        return {k: float(np.clip(u[k], *sdde.LIMITES[k])) for k in sdde.LIMITES}
    except Exception:
        return None


def calibrar(g, s, b, previo):
    import optuna
    ruido = sdde.ruido_blanco(len(g) * RAZON // sdde.RAZON + 1)[:len(g) * RAZON]
    obj = objetivos(g)

    def f(trial):
        # alpha*tau_d < 1/e: el retardo no genera oscilaciones propias (pronostico sin ondas)
        p = {}
        for k in ["tau_d"] + [c for c in sdde.LIMITES if c != "tau_d"]:
            lo, hi = sdde.LIMITES[k]
            if k == "delta_b" and len(g) < 1440:
                lo, hi = -10.0, 10.0         # con menos de 1 dia el nivel de equilibrio no es identificable
            if k == "alpha" and "tau_d" in p:
                hi = min(hi, ALFA_TAU_MAX / p["tau_d"])
            p[k] = trial.suggest_float(k, lo, max(hi, lo * 1.0001))
        try:
            return costo(g, simular(g, s, b, ruido, **p), obj)
        except Exception:
            return 8000.0

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    est = optuna.create_study(direction="minimize", sampler=optuna.samplers.TPESampler(seed=42))
    if previo:
        q = {k: float(np.clip(previo[k], *sdde.LIMITES[k])) for k in sdde.LIMITES}
        q["alpha"] = min(q["alpha"], ALFA_TAU_MAX / q["tau_d"])
        if len(g) < 1440:
            q["delta_b"] = float(np.clip(q["delta_b"], -10.0, 10.0))
        est.enqueue_trial(q)
    t15 = theta_15min()
    if t15:                                  # punto de partida: theta del modelo de 15 min (dias de historia)
        t15["alpha"] = min(t15["alpha"], ALFA_TAU_MAX / t15["tau_d"])
        if len(g) < 1440:
            t15["delta_b"] = float(np.clip(t15["delta_b"], -10.0, 10.0))
        est.enqueue_trial(t15)
    est.optimize(f, n_trials=N_ENSAYOS)
    return est.best_params, ruido


def pronosticar(g, b, th, s_fut=None, semilla=0):
    """Integra hacia adelante desde el ultimo dato con la historia real como condicion inicial."""
    pt = int(th["tau_d"] / sdde.DT_SIM)
    hist = np.interp(np.arange(len(g) * RAZON) / RAZON, np.arange(len(g)), g)[-(pt + 1):]
    pasos = HORIZONTE * RAZON
    rng = np.random.default_rng(semilla)
    ref = b[-1] + th["delta_b"]
    sal = np.zeros((N_ENS, HORIZONTE))
    s_fino = np.repeat(np.zeros(HORIZONTE) if s_fut is None else s_fut, RAZON)
    for k in range(N_ENS):
        x = np.concatenate([hist, np.zeros(pasos)])
        z = rng.standard_normal(pasos)
        for t in range(len(hist) - 1, len(hist) - 1 + pasos):
            f = np.clip(-th["alpha"] * (x[t - pt] - ref) + th["k_f"] * s_fino[t - len(hist) + 1],
                        -sdde.F_MAX, sdde.F_MAX)
            x[t + 1] = np.clip(x[t] + f * sdde.DT_SIM + th["beta_n"] * z[t - len(hist) + 1] * np.sqrt(sdde.DT_SIM),
                               sdde.G_MIN, sdde.G_MAX)
        sal[k] = x[len(hist) + RAZON - 1::RAZON][:HORIZONTE]
    return np.percentile(sal, [10, 50, 90], axis=0)


ALFA_TAU_MAX = 0.36                      # < 1/e
TAU_S = 30.0                             # min: decaimiento de S extrapolada sin red


def s_pronosticada(s_mod, red):
    """S de las proximas 2 h: la de la red si esta entrenada; si no, el ultimo valor
    de S (ya suavizada) relajando a 0 con constante TAU_S."""
    if red is not None:
        return np.asarray(red[1], float), "red"
    k = np.arange(1, HORIZONTE + 1)
    return s_mod[-1] * np.exp(-k / TAU_S), "extrapolada"


def simular_extendido(g, s_mod, s_fut, b, th):
    """Corre la SDDE sobre la historia y sigue HORIZONTE min mas con la S pronosticada.
    La historia usa el mismo ruido que la calibracion; el tramo futuro va sin ruido
    (trayectoria esperada del modelo)."""
    n, H = len(g), len(s_fut)
    tot = (n + H) * RAZON
    ruido = sdde.ruido_blanco(tot // sdde.RAZON + 1)[:tot].copy()
    ruido[n * RAZON:] = 0.0
    g_ext = np.concatenate([g, np.full(H, g[-1])])
    s_ext = np.concatenate([s_mod, s_fut])
    b_ext = np.concatenate([b, np.full(H, b[-1])])
    return simular(g_ext, s_ext, b_ext, ruido, **th)


def continuar(g, b, th, s_fut):
    """Simula los proximos len(s_fut) min con la SDDE partiendo de la glucosa REAL
    (la historia observada es la condicion inicial del retardo), sin ruido:
    trayectoria esperada del modelo dada la S pronosticada."""
    pt = int(th["tau_d"] / sdde.DT_SIM)
    hist = np.interp(np.arange(len(g) * RAZON) / RAZON, np.arange(len(g)), g)[-(pt + 1):]
    pasos = len(s_fut) * RAZON
    ref = b[-1] + th["delta_b"]
    s_fino = np.repeat(np.asarray(s_fut, float), RAZON)
    x = np.concatenate([hist, np.zeros(pasos)])
    for t in range(len(hist) - 1, len(hist) - 1 + pasos):
        f = np.clip(-th["alpha"] * (x[t - pt] - ref) + th["k_f"] * s_fino[t - len(hist) + 1], -sdde.F_MAX, sdde.F_MAX)
        x[t + 1] = np.clip(x[t] + f * sdde.DT_SIM, sdde.G_MIN, sdde.G_MAX)
    return x[len(hist) + RAZON - 1::RAZON][:len(s_fut)]


VENTANA_BANDA_DIAS = 3                   # dias de errores pasados para la banda p10-p90
N_MIN_BANDA = 30


def bandas_empiricas(p50, fuente="sim"):
    """Banda p10-p90 empirica (conforme): cuantiles 10/90 del error real - p50 de los
    pronosticos ya verificados de los ultimos VENTANA_BANDA_DIAS, por horizonte
    (15/30/60/120 min, interpolados en el resto). Sin datos suficientes: banda nula."""
    p50 = np.asarray(p50, float)
    if not os.path.isfile(R_LOG):
        return p50, p50
    log = pd.read_csv(R_LOG, parse_dates=["hecho_utc"])
    log = log[(log.s_futuro == fuente) & log.real.notna()]
    if len(log):
        log = log[log.hecho_utc >= log.hecho_utc.max() - pd.Timedelta(days=VENTANA_BANDA_DIAS)]
    hs, lo, hi = [0], [0.0], [0.0]
    for h in (15, 30, 60, 120):
        r = (log.real - log.p50)[log.horizonte_min == h].to_numpy(float)
        if len(r) >= N_MIN_BANDA:
            a, b = np.percentile(r, [10, 90])
            hs.append(h); lo.append(min(a, 0.0)); hi.append(max(b, 0.0))
    if len(hs) == 1:
        return p50, p50
    k = np.arange(1, len(p50) + 1)
    return p50 + np.interp(k, hs, lo), p50 + np.interp(k, hs, hi)


def evaluar_log(serie):
    if not os.path.isfile(R_LOG):
        return {}
    log = pd.read_csv(R_LOG, parse_dates=["hecho_utc", "objetivo_utc"])
    if "s_futuro" not in log:
        log["s_futuro"] = "cero"
    real = serie.reindex(log["objetivo_utc"].dt.floor("min")).to_numpy()
    log["real"] = np.where(np.isnan(log["real"].to_numpy(float)), real, log["real"])
    log.to_csv(R_LOG, index=False)
    ok = log.dropna(subset=["real"])
    out = {}
    for h in (15, 30, 60, 120):
        for fuente, suf in (("sim_s0", "_s0"), ("sim", "_red")):
            q = ok[(ok.horizonte_min == h) & (ok.s_futuro == fuente)]
            q = q.drop_duplicates(["hecho_utc", "horizonte_min"])
            if len(q):
                out[f"mae_{h}min{suf}"] = round(float(np.mean(np.abs(q.p50 - q.real))), 1)
        q = ok[(ok.horizonte_min == h) & (ok.s_futuro == "sim")]
        if len(q):
            out[f"mae_{h}min"] = round(float(np.mean(np.abs(q.p50 - q.real))), 1)
    return out


def ciclo(estado):
    serie = serie_1min()
    g = serie.to_numpy()
    n = len(g)
    errores = evaluar_log(serie)
    if n < N_MIN:
        print(f"[{datetime.now():%H:%M}] {n} min continuos; se calibra desde {N_MIN}")
        return
    if estado["ultimo"] == serie.index[-1]:
        return
    t0 = time.time()
    s = s_1min(g, serie.index, estado.get("ultimo_pro"))
    b = referencia(g, serie.index)
    red = s_red(serie.index[-1])
    s_mod = s.copy()
    if red is not None and n > 75:
        s_mod[-75:] = red[0]                 # borde provisional reemplazado por la estimacion de la red
    recal = estado["theta"] is None or time.time() - estado["t"] > 15 * 60
    if recal:
        t15 = theta_15min()
        if t15 is not None and n < 1440:
            # con menos de 1 dia a 1 min la calibracion local no es identificable:
            # se usa theta del modelo de 15 min (dias de historia LibreView + LinkUp)
            th = t15
            ruido = sdde.ruido_blanco(len(g) * RAZON // sdde.RAZON + 1)[:len(g) * RAZON]
        else:
            th, ruido = calibrar(g, s_mod, b, estado["theta"])
        estado.update(theta=th, t=time.time())
        gs = simular(g, s_mod, b, ruido, **th)
        pd.DataFrame({"utc": serie.index, "g_real": g, "g_sim": gs, "S": s, "S_modelo": s_mod}).to_csv(R_ACT, index=False)
        fila = {"calculado_en": datetime.now().isoformat(timespec="seconds"), "n_min": n,
                **{k: round(v, 5) for k, v in th.items()},
                "rho": round(float(np.corrcoef(gs, g)[0, 1]), 4),
                "rmse_1min": round(float(np.sqrt(np.mean((gs - g) ** 2))), 2), **errores}
        agregar_fila(R_PAR, fila)
    th = estado["theta"]
    fut = serie.index[-1] + pd.to_timedelta(np.arange(1, HORIZONTE + 1), unit="min")
    s_fut, fuente = s_pronosticada(s_mod, red)
    gs = simular_extendido(g, s_mod, s_fut, b, th)[:n]                # reconstruccion del modelo sobre la historia
    p50 = continuar(g, b, th, s_fut)                                  # proximos 60 min desde la glucosa real
    g0 = continuar(g, b, th, np.zeros(HORIZONTE))                      # comparacion: S futuro = 0
    pd.DataFrame({"utc": serie.index, "g_real": g, "g_sim": gs, "S": s, "S_modelo": s_mod}).to_csv(R_ACT, index=False)
    b10, b90 = bandas_empiricas(p50, "sim")
    b10_0, b90_0 = bandas_empiricas(g0, "sim_s0")
    pd.DataFrame({"utc": fut, "p10": b10, "p50": p50, "p90": b90, "p50_s0": g0, "s_futuro": fuente,
                  "s_usado": s_fut}).to_csv(R_PRO, index=False)
    regs = []
    for nombre, m_, l_, u_ in (("sim", p50, b10, b90), ("sim_s0", g0, b10_0, b90_0)):
        regs += [{"hecho_utc": serie.index[-1], "horizonte_min": h, "objetivo_utc": fut[h - 1],
                  "p10": round(l_[h - 1], 1), "p50": round(m_[h - 1], 1), "p90": round(u_[h - 1], 1), "real": np.nan,
                  "s_futuro": nombre} for h in (15, 30, 60, 120)]
    pd.DataFrame(regs).to_csv(R_LOG, mode="a", header=not os.path.isfile(R_LOG), index=False)
    # pronostico sobre TODA la S estimada por la red: arranca 75 min atras (inicio del borde provisional)
    # con la glucosa real hasta ahi y sigue con la S del borde + la S futura (195 min en total)
    try:
        if red is not None and n > 75 + 60:
            s_todo = np.concatenate([np.asarray(red[0], float), s_fut])        # S en t-74 ... t+HORIZONTE
            gb = continuar(g[:-75], b[:-75], th, s_todo)
            tb = serie.index[-75] + pd.to_timedelta(np.arange(0, len(gb)), unit="min")
            pd.DataFrame({"utc": tb, "g": gb, "s": s_todo}).to_csv(R_BORDE, index=False)
        elif os.path.isfile(R_BORDE):
            os.remove(R_BORDE)
    except Exception as e:
        print(f"pronostico desde el borde: {e}")
    estado["ultimo_pro"] = p50                # completa la ultima caja de 15 min en el proximo ciclo
    estado["ultimo"] = serie.index[-1]
    print(f"[{datetime.now():%H:%M}] n={n} min  G={g[-1]:.0f} (modelo {gs[-1]:.0f})  +30'={p50[29]:.0f}  "
          f"+60'={p50[-1]:.0f} (S futuro: {fuente}; con S=0: {g0[-1]:.0f})  tau_d={th['tau_d']:.0f}' alpha={th['alpha']:.4f}  "
          f"{'recalibrado ' if recal else ''}{errores}  ({time.time() - t0:.1f} s)")


def main():
    estado = {"theta": None, "t": 0.0, "ultimo": None}
    if os.path.isfile(R_PAR):
        u = leer_csv_flexible(R_PAR).iloc[-1]
        estado["theta"] = {k: float(u[k]) for k in sdde.LIMITES}
    print("Langevin a 1 minuto + pronostico de 2 h (cerrar para detener)")
    codigo = os.path.getmtime(os.path.abspath(__file__))
    while True:
        try:
            ciclo(estado)
        except Exception as e:
            import traceback; traceback.print_exc()
        time.sleep(60)
        if os.path.getmtime(os.path.abspath(__file__)) != codigo:
            print("cambio langevin_1min.py: me reinicio para usar la version nueva")
            raise SystemExit(0)


if __name__ == "__main__":
    main()
