"""
Modelo de Langevin con retardo (SDDE, Cap. 4) calibrado en tiempo real.

    dG/dt = -alpha (G(t - tau_d) - (B(t) + delta_b)) + k_f S(t) + beta_n eta(t)   (4.3)

Usa sin modificar `glucosa.sdde.ajustar` (Optuna/TPE, costo J(theta) ec. 4.23)
y `glucosa.sdde.simular` del repositorio de la tesis, sobre el mismo buffer de
15 min que s_tiempo_real.py (s_actual.csv).

Cada RECALIBRAR_MIN minutos (o cuando entra una muestra nueva de 15 min):
  * recalibra theta = (alpha, tau_d, k_f, beta_n, delta_b) con N_ENSAYOS ensayos
    (arranque en caliente: el primer ensayo es el theta anterior),
  * simula la trayectoria de la tesis (semilla 42) y un ensamble de N_ENS
    semillas para la banda p10-p90.

Salidas:
  langevin_actual.csv      G_sim (semilla 42), p10, p90 sobre el buffer
  langevin_parametros.csv  historial de theta y metricas (rho, RMSE, sesgo) en el tiempo
"""
import os, sys, time
from datetime import datetime
import numpy as np
import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
from tesis import REPO                    # repositorio de la tesis (ver tesis.py)
from glucosa import sdde                              # implementacion de la tesis

N_ENSAYOS = 300          # como en la tesis
N_ENS = 30               # trayectorias del ensamble
N_MIN = 48               # 12 h minimo para calibrar (preliminar hasta 1152)
RECALIBRAR_MIN = 15
FILTRO_SG = True         # convencion DBT2 de la tesis
R_S = os.path.join(AQUI, "s_actual.csv")
R_ACT = os.path.join(AQUI, "langevin_actual.csv")
R_PAR = os.path.join(AQUI, "langevin_parametros.csv")


def calibrar(g, previo):
    import optuna
    s = sdde.forzamiento(g)
    b = sdde.referencia_por_bloques(g)
    ruido = sdde.ruido_blanco(len(g))
    if previo is None:
        theta, _ = sdde.ajustar(g, n_ensayos=N_ENSAYOS, filtro_sg=FILTRO_SG)
        return theta
    # arranque en caliente: mismo objetivo que sdde.ajustar, encolando theta previo
    from glucosa import ordinal, espectral
    h, c = ordinal.hxc(g)
    cl = sdde.metricas_clinicas(g)
    obj = dict(TBR=cl["TBR"], TIR=cl["TIR"], TAR=cl["TAR"], H=h, C=c,
               bc=espectral.beta_periodograma(g), LLE=np.nan)

    def objetivo(trial):
        p = {k: trial.suggest_float(k, *sdde.LIMITES[k]) for k in sdde.LIMITES}
        try:
            return sdde.costo(g, sdde.simular(g, s=s, b=b, ruido=ruido, filtro_sg=FILTRO_SG, **p), obj)
        except Exception:
            return 8000.0

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    est = optuna.create_study(direction="minimize", sampler=optuna.samplers.TPESampler(seed=42))
    est.enqueue_trial({k: float(np.clip(previo[k], *sdde.LIMITES[k])) for k in sdde.LIMITES})
    est.optimize(objetivo, n_trials=N_ENSAYOS)
    return est.best_params


def ciclo(estado):
    if not os.path.isfile(R_S):
        print("esperando s_actual.csv (corre iniciar_S.bat)"); return
    d = pd.read_csv(R_S, parse_dates=["utc"])
    g = d["glucosa_mg_dl"].to_numpy(float)
    n = len(g)
    if n < N_MIN:
        print(f"[{datetime.now():%H:%M}] {n} muestras; se calibra desde {N_MIN}"); return
    edad = (time.time() - estado["t"]) / 60
    if estado["theta"] is not None and edad < RECALIBRAR_MIN and n - estado["n"] < 1:
        return
    t0 = time.time()
    theta = calibrar(g, estado["theta"])
    g42 = sdde.simular(g, filtro_sg=FILTRO_SG, **theta)
    ens = np.array([sdde.simular(g, filtro_sg=FILTRO_SG, ruido=sdde.ruido_blanco(n, semilla=k), **theta)
                    for k in range(N_ENS)])
    pd.DataFrame({"utc": d["utc"], "g_real": g, "g_sim": g42,
                  "p10": np.percentile(ens, 10, axis=0), "p90": np.percentile(ens, 90, axis=0)}
                 ).to_csv(R_ACT, index=False)
    rho = float(np.corrcoef(g42, g)[0, 1]); rmse = float(np.sqrt(np.mean((g42 - g) ** 2)))
    fila = {"calculado_en": datetime.now().isoformat(timespec="seconds"),
            "ultimo_utc": d["utc"].iloc[-1].isoformat(), "n_buffer": n,
            **{k: round(v, 5) for k, v in theta.items()},
            "rho": round(rho, 4), "rmse": round(rmse, 2), "sesgo": round(float(np.mean(g42 - g)), 2),
            "segundos": round(time.time() - t0, 1),
            "estado": "comparable" if n >= 1152 else "preliminar"}
    pd.DataFrame([fila]).to_csv(R_PAR, mode="a", header=not os.path.isfile(R_PAR), index=False)
    estado.update(theta=theta, n=n, t=time.time())
    print(f"[{datetime.now():%H:%M}] n={n}  alpha={theta['alpha']:.4f} tau_d={theta['tau_d']:.1f} "
          f"k_f={theta['k_f']:.2f} beta_n={theta['beta_n']:.2f} delta_b={theta['delta_b']:.1f}  "
          f"rho={rho:.3f} RMSE={rmse:.1f}  ({fila['segundos']} s)")


def main():
    estado = {"theta": None, "n": 0, "t": 0.0}
    if os.path.isfile(R_PAR):               # retomar desde la ultima calibracion
        u = pd.read_csv(R_PAR).iloc[-1]
        estado["theta"] = {k: float(u[k]) for k in sdde.LIMITES}
    print("Modelo de Langevin en tiempo real (Ctrl+C o cerrar para detener)")
    while True:
        try:
            ciclo(estado)
        except Exception as e:
            print(f"[{datetime.now():%H:%M}] error: {e}")
        time.sleep(60)


if __name__ == "__main__":
    main()
