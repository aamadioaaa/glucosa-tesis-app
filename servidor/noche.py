"""
Indicador nocturno del higado: cuanta glucosa produce el higado de madrugada, sin comida.

Para cada noche (fecha = la manana en que termina), sobre la serie de 15 min (metricas.serie_15min):
    ayuno_02_06   media de 02:00 a 06:00 (hora local)            -> nivel que sostiene el higado
    nadir         minimo entre 00:00 y 05:00 y su hora
    pico_alba     maximo entre el nadir y las 09:00 (o la primera comida, si es antes)
    suba_alba     pico_alba - nadir                                -> fenomeno del alba
    horas_ayuno   horas entre la ultima comida registrada y las 02:00
    cena          si hubo comida registrada despues de las 18:00 del dia anterior
    ejercicio_min minutos de ejercicio registrados el dia anterior
Guarda noches.csv y lo recalcula cada 30 min. "python noche.py --una-vez" calcula y termina.
"""
import os, sys, time
import numpy as np
import pandas as pd
import metricas

AQUI = os.path.dirname(os.path.abspath(__file__))
ZONA = metricas.ZONA
SALIDA = os.path.join(AQUI, "noches.csv")


def _leer(nombre, col):
    p = os.path.join(AQUI, nombre)
    if not os.path.isfile(p):
        return pd.DataFrame()
    d = pd.read_csv(p)
    if col not in d or d.empty:
        return pd.DataFrame()
    d[col] = pd.to_datetime(d[col], utc=True, format="mixed").dt.tz_convert(ZONA)
    return d


def noches():
    s = metricas.serie_15min()
    if s.empty:
        return pd.DataFrame()
    s = s.tz_convert(ZONA)
    com = _leer("comidas.csv", "hora_comida_utc")
    if not com.empty and "id" in com:
        com = com.drop_duplicates("id")
    eje = _leer("ejercicios.csv", "inicio_utc")
    filas = []
    for dia in pd.date_range(s.index[0].normalize() + pd.Timedelta(days=1), s.index[-1].normalize(), freq="D"):
        noche = s[(s.index >= dia) & (s.index < dia + pd.Timedelta(hours=9))]
        if len(noche) < 24:                      # menos de 6 h de datos en la noche
            continue
        ayuno = s[(s.index >= dia + pd.Timedelta(hours=2)) & (s.index < dia + pd.Timedelta(hours=6))]
        tramo = s[(s.index >= dia) & (s.index < dia + pd.Timedelta(hours=5))]
        if tramo.empty:
            continue
        t_nadir = tramo.idxmin()
        fin = dia + pd.Timedelta(hours=9)
        previas = com[com["hora_comida_utc"] < dia + pd.Timedelta(hours=2)] if not com.empty else com
        primera = com[(com["hora_comida_utc"] > t_nadir) & (com["hora_comida_utc"] < fin)] if not com.empty else com
        if not primera.empty:
            fin = min(fin, primera["hora_comida_utc"].min())
        subida = s[(s.index >= t_nadir) & (s.index <= fin)]
        ultima = previas["hora_comida_utc"].max() if not previas.empty else pd.NaT
        ayer = dia - pd.Timedelta(days=1)
        eje_ayer = eje[(eje["inicio_utc"] >= ayer) & (eje["inicio_utc"] < dia)] if not eje.empty else eje
        filas.append({
            "noche": dia.date().isoformat(),
            "ayuno_02_06": round(float(ayuno.mean()), 1) if len(ayuno) else np.nan,
            "nadir": round(float(tramo.min()), 1), "hora_nadir": t_nadir.strftime("%H:%M"),
            "pico_alba": round(float(subida.max()), 1), "hora_pico": subida.idxmax().strftime("%H:%M"),
            "suba_alba": round(float(subida.max() - tramo.min()), 1),
            "horas_ayuno": round((dia + pd.Timedelta(hours=2) - ultima).total_seconds() / 3600, 1) if pd.notna(ultima) else np.nan,
            "cena": (bool(ultima >= ayer + pd.Timedelta(hours=18)) if pd.notna(ultima) else np.nan),  # sin registro de comidas: no se sabe
            "ejercicio_min": round(float(eje_ayer["minutos"].sum()), 0) if not eje_ayer.empty else 0.0,
            "cobertura_%": round(100 * len(noche) / 36, 0)})
    return pd.DataFrame(filas)


def ciclo():
    n = noches()
    if n.empty:
        print("todavia no hay una noche completa con datos", flush=True)
        return
    n.to_csv(SALIDA, index=False)
    u = n.iloc[-1]
    print(f"noche {u['noche']}: ayuno 02-06 {u['ayuno_02_06']:.0f} mg/dL | nadir {u['nadir']:.0f} ({u['hora_nadir']}) "
          f"| suba del alba +{u['suba_alba']:.0f} hasta {u['pico_alba']:.0f} ({u['hora_pico']}) "
          f"| ayuno {u['horas_ayuno']} h | cena {'?' if pd.isna(u['cena']) else ('si' if u['cena'] else 'no')} | ejercicio ayer {u['ejercicio_min']:.0f} min", flush=True)


if __name__ == "__main__":
    if "--una-vez" in sys.argv:
        ciclo(); sys.exit()
    while True:
        try:
            ciclo()
        except Exception as e:
            print("error en noche.py:", e, flush=True)
        time.sleep(1800)
