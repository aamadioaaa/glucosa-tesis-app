"""
S(t) en tiempo real a partir de los datos que baja capturar_linkup.py.

Usa EXACTAMENTE la funcion `forzamiento()` del repositorio de la tesis
(glucosa/forzamiento.py, ec. 3.6-3.13, dt = 15 min, gamma = 0.5,
ventana = 10, corte DCT = 0.35). No reimplementa nada.

Adaptacion a tiempo real (la funcion original es global y no causal):
  * Grilla de 15 min construida desde linkup_grafico.csv (historial oficial).
  * Huecos <= 1 h se interpolan; si hay un hueco mayor se usa solo el
    tramo continuo mas reciente.
  * Buffer deslizante: ultimas 1152 muestras (12 dias, como en la tesis).
  * Las ultimas 5 muestras son PROVISIONALES (ventana centrada de 10 y
    derivada centrada todavia incompletas). La muestra n-6 se congela como
    "primera estimacion consolidada" en s_consolidado.csv.

Salidas (en esta carpeta, se actualizan cada minuto):
  s_actual.csv       buffer completo recalculado (G, v_acond, E_norm, S, estado)
  s_consolidado.csv  serie causal: cada S(t) congelado apenas se consolida
  s_tiempo_real.png  grafico G(t) y S(t)
"""
import os, sys, time
from datetime import datetime
import numpy as np
import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
from tesis import REPO                    # repositorio de la tesis (ver tesis.py)
from glucosa.forzamiento import forzamiento      # implementacion de la tesis
from glucosa.datos import DT_MIN, N_12_DIAS
try:
    from glucosa import detector                  # detector de ingestas/alba de la tesis
except ImportError as e:                          # falta PyWavelets
    detector = None
    print("Aviso: sin detector de ingestas (", e, "). Instalar: pip install \"PyWavelets<1.8\"")

DT = f"{int(DT_MIN)}min"
N_BUFFER = N_12_DIAS
N_PROVISIONAL = 5
N_MIN = 20                      # minimo de muestras para empezar
R_HIST = os.path.join(AQUI, "linkup_grafico.csv")
R_ACT = os.path.join(AQUI, "s_actual.csv")
R_CONS = os.path.join(AQUI, "s_consolidado.csv")
R_PNG = os.path.join(AQUI, "s_tiempo_real.png")
R_EV_ACT = os.path.join(AQUI, "eventos_actual.csv")
R_EV_LOG = os.path.join(AQUI, "eventos_registro.csv")
ZONA = "America/Argentina/Buenos_Aires"


def eventos(g, s, n):
    """Aplica detectar_ingestas y detectar_alba (glucosa/detector.py) al buffer.
    desfase = hora local de la primera muestra en intervalos de 15 min.
    Una ventana es 'confirmada' si termina antes de las muestras provisionales."""
    if detector is None:
        return pd.DataFrame()
    t0 = g.index[0].tz_convert(ZONA)
    desfase = int(round((t0.hour * 60 + t0.minute) / DT_MIN))
    limite = n - N_PROVISIONAL - 1
    filas = []
    extra = {}
    try:
        import actividad                               # horario de sueno personal (perfil.json)
        vent = actividad.ventana_ingestas()
        if vent:
            extra = dict(hora_inicio=vent[0], hora_fin=vent[1])
    except Exception:
        pass
    for v in detector.detectar_ingestas(g.to_numpy(), s, desfase=desfase, **extra):
        filas.append({"tipo": "ingesta", "inicio_utc": g.index[v.inicio].isoformat(),
                      "fin_utc": g.index[v.fin].isoformat(), "categoria": v.categoria,
                      "Q": round(v.Q, 3), "delta_g_max": round(v.delta_g_max, 1),
                      "I_G": round(v.I_G, 3), "I_S": round(v.I_S, 3), "W_max": round(v.W_max, 3),
                      "estado": "confirmada" if v.fin <= limite else "en curso"})
    alba, origen = [], "tesis 03-08"
    try:
        import actividad
        if actividad.perfil().get("detector_horario_personal", True):
            # ventana adaptativa: nadir nocturno -> maximo antes del desayuno (alba_adaptativa.py)
            import alba_adaptativa
            dormir, despertar = actividad.horario_sueno()
            comidas = pd.read_csv(os.path.join(AQUI, "comidas.csv"))["hora_comida_utc"].dropna().tolist() \
                if os.path.isfile(os.path.join(AQUI, "comidas.csv")) else []
            ingestas = [f["inicio_utc"] for f in filas if f["tipo"] == "ingesta"]
            alba, origen = alba_adaptativa.detectar(g, s, dormir, despertar, comidas, ingestas), "adaptativa"
    except Exception:
        alba = []
    if not alba:
        try:
            alba, origen = detector.detectar_alba(g.to_numpy(), s, desfase=desfase), "tesis 03-08"
        except Exception:
            alba = []
    for v in alba:
        if v.categoria in ("fuerte", "moderada", "posible") and v.compatible:
            filas.append({"tipo": "alba", "inicio_utc": g.index[v.inicio].isoformat(),
                          "fin_utc": g.index[v.fin].isoformat(), "categoria": v.categoria,
                          "Q": "", "delta_g_max": round(v.delta_g, 1), "I_G": round(v.I_G, 3),
                          "I_S": round(v.I_S, 3), "W_max": round(v.W_media, 3),
                          "estado": "confirmada" if v.fin <= limite else "en curso", "ventana": origen})
    ev = pd.DataFrame(filas)
    ev.to_csv(R_EV_ACT, index=False)
    # registro: primera vez que cada evento aparece confirmado
    if len(ev):
        conf = ev[ev["estado"] == "confirmada"].copy()
        previos = set()
        if os.path.isfile(R_EV_LOG):
            r = pd.read_csv(R_EV_LOG)
            previos = set(r["tipo"] + "|" + r["inicio_utc"])
        conf = conf[~(conf["tipo"] + "|" + conf["inicio_utc"]).isin(previos)]
        if len(conf):
            conf["detectado_en"] = datetime.now().isoformat(timespec="seconds")
            conf["n_buffer"] = n
            conf.to_csv(R_EV_LOG, mode="a", header=not os.path.isfile(R_EV_LOG), index=False)
    return ev


def serie_15min():
    h = pd.read_csv(R_HIST, parse_dates=["utc"])
    # historia previa del MISMO sensor exportada de LibreView (cada 15 min); LinkUp manda donde se superponen
    r_lv = os.path.join(AQUI, "libreview_sensor.csv")
    if os.path.isfile(r_lv):
        lv = pd.read_csv(r_lv, parse_dates=["utc"])
        lv = lv[lv["utc"] < h["utc"].min()]
        h = pd.concat([lv[["utc", "mg_dl"]], h], ignore_index=True)
    h = h.dropna(subset=["mg_dl"]).drop_duplicates("utc").sort_values("utc")
    s = h.set_index("utc")["mg_dl"].astype(float)
    # tramo continuo mas reciente (cortes > 1 h)
    salto = s.index.to_series().diff() > pd.Timedelta("60min")
    if salto.any():
        s = s[s.index >= s.index[salto.to_numpy()][-1]]
    grilla = pd.date_range(s.index[0], s.index[-1], freq=DT)
    g = (s.reindex(s.index.union(grilla)).interpolate("time")
          .reindex(grilla))
    return g.iloc[-N_BUFFER:]


def graficar(df):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    t = df["utc"].dt.tz_convert("America/Argentina/Buenos_Aires")
    prov = df["estado"] == "provisional"
    fig, ax = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
    ax[0].plot(t, df["glucosa_mg_dl"], color="tab:blue")
    ax[0].set_ylabel("G(t) [mg/dL]")
    ax[1].plot(t[~prov], df["S"][~prov], color="tab:red", label="consolidado")
    ax[1].plot(t[prov], df["S"][prov], "o--", color="tab:orange", ms=3,
               label="provisional")
    ax[1].axhline(0, color="gray", lw=0.6)
    ax[1].set_ylabel("S(t)")
    ax[1].legend(loc="upper left", fontsize=8)
    ax[0].set_title(f"Forzamiento metabolico S(t) - {len(df)} muestras de 15 min "
                    f"- actualizado {datetime.now():%H:%M}")
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(R_PNG, dpi=110)
    plt.close(fig)


def ciclo(ya_consolidados):
    g = serie_15min()
    n = len(g)
    if n < N_MIN:
        print(f"[{datetime.now():%H:%M}] solo {n} muestras de 15 min; esperando ({N_MIN} min.)")
        return
    s, c = forzamiento(g.to_numpy(), devolver_componentes=True)
    df = pd.DataFrame({"utc": g.index, "glucosa_mg_dl": g.to_numpy(),
                       "v_acond": c["v_acond"], "E_norm": c["E_norm"], "S": s})
    df["estado"] = np.where(np.arange(n) >= n - N_PROVISIONAL,
                            "provisional", "consolidado")
    df.to_csv(R_ACT, index=False)
    # congelar la primera estimacion consolidada de cada instante
    fila = df.iloc[n - N_PROVISIONAL - 1]
    clave = fila["utc"].isoformat()
    if clave not in ya_consolidados:
        nuevo = not os.path.isfile(R_CONS)
        pd.DataFrame([{**fila.drop("estado").to_dict(), "utc": clave,
                       "n_buffer": n, "calculado_en": datetime.now().isoformat(timespec="seconds")}]
                     ).to_csv(R_CONS, mode="a", header=nuevo, index=False)
        ya_consolidados.add(clave)
    ev = eventos(g, s, n)
    graficar(df)
    if len(ev):
        for _, e in ev[ev["tipo"] == "ingesta"].iterrows():
            print(f"   ingesta {e['categoria']:9s} {pd.Timestamp(e['inicio_utc']).tz_convert(ZONA):%H:%M}"
                  f"-{pd.Timestamp(e['fin_utc']).tz_convert(ZONA):%H:%M}  dG={e['delta_g_max']}  Q={e['Q']}  [{e['estado']}]")
    u = df.iloc[-1]
    print(f"[{datetime.now():%H:%M}] n={n}  G={u['glucosa_mg_dl']:.0f} mg/dL  "
          f"S(provisional)={u['S']:+.3f}  S(consolidado, {fila['utc']:%H:%M} UTC)={fila['S']:+.3f}")


def main():
    vistos = set(pd.read_csv(R_CONS)["utc"]) if os.path.isfile(R_CONS) else set()
    while True:
        try:
            ciclo(vistos)
        except Exception as e:
            print(f"[{datetime.now():%H:%M}] error: {e}")
        time.sleep(60)


if __name__ == "__main__":
    main()
