"""
Fenomeno del alba con ventana adaptativa (extension del detector de la tesis).

La tesis (glucosa/detector.py, Sec. 3.3.6.2) evalua una ventana FIJA de 03:00 a 08:00 h:
el horario decide donde esta la ventana y los datos solo deciden la categoria. Aca la ventana
la deciden los datos, dentro del horario de sueno de la persona (perfil.json):

  * zona de busqueda: desde 1 h despues de dormirse hasta 2 h despues de despertarse,
    cortada en la primera comida registrada (o ingesta detectada) de esa manana;
  * inicio = nadir nocturno de la glucosa (minimo de la serie suavizada 45 min);
  * fin    = maximo posterior al nadir dentro de la zona;
  * exige al menos 1 h entre inicio y fin.

Los criterios y la categoria son los de la tesis sobre ESA ventana: dG > 0, I_G > 0, I_S > 0,
exclusion si hubo glucosa < 70 en las 5 h previas, energia wavelet en la banda lenta (3-8 h),
y fuerte / moderada / posible con la misma regla (Tabla 3.3).
"""
from dataclasses import dataclass
import numpy as np
import pandas as pd

from glucosa import detector

ZONA = "America/Argentina/Buenos_Aires"
MIN_DUR = 4            # muestras de 15 min (1 h)


@dataclass
class Alba:
    inicio: int
    fin: int
    delta_g: float
    I_G: float
    I_S: float
    W_media: float
    minimo_previo: float
    excluida_hipo: bool
    compatible: bool
    categoria: str = ""


def detectar(g: pd.Series, s: np.ndarray, dormir: float, despertar: float,
             comidas_utc=(), ingestas=(), umbral_hipo: float = 70.0) -> list:
    """g: serie de 15 min con indice UTC; s: S(t) alineada; horas en decimal local."""
    v = g.to_numpy(float)
    s = np.asarray(s, float)
    loc = g.index.tz_convert(ZONA)
    h = np.asarray(loc.hour + loc.minute / 60.0)
    suave = pd.Series(v).rolling(3, center=True, min_periods=1).mean().to_numpy()
    w = detector.energia_banda(s, detector.BANDA_ALBA)
    t_ns = g.index.asi8
    cortes = sorted([pd.Timestamp(c).value for c in comidas_utc] + [pd.Timestamp(c).value for c in ingestas])

    # dias (fecha local del despertar) presentes en la serie
    out = []
    for dia in sorted(set(loc.normalize())):
        ini_busq = dia + pd.Timedelta(hours=dormir + 1) - (pd.Timedelta(days=1) if dormir > despertar else pd.Timedelta(0))
        fin_busq = dia + pd.Timedelta(hours=despertar + 2)
        ia = int(np.searchsorted(t_ns, ini_busq.tz_convert("UTC").value))
        ib = int(np.searchsorted(t_ns, fin_busq.tz_convert("UTC").value, side="right")) - 1
        if ia <= 0 or ib >= len(v) or ib - ia < MIN_DUR + 2:
            continue
        # cortar en la primera comida o ingesta posterior al despertar
        desp_ns = (dia + pd.Timedelta(hours=despertar)).tz_convert("UTC").value
        for c in cortes:
            if desp_ns - 3600e9 <= c <= t_ns[ib]:
                ib = min(ib, int(np.searchsorted(t_ns, c)) - 1)
                break
        if ib - ia < MIN_DUR + 2:
            continue
        a = ia + int(np.argmin(suave[ia:ib - MIN_DUR + 1]))
        b = a + MIN_DUR + int(np.argmax(suave[a + MIN_DUR:ib + 1]))
        seg = v[a:b + 1]
        previo = v[max(0, a - 20):a]
        mprev = float(previo.min()) if len(previo) else np.nan
        excl = bool(len(previo) and mprev < umbral_hipo)
        dg = float(v[b] - v[a])
        ig = detector.indice_predominio(seg - seg[0])
        is_ = detector.indice_predominio(s[a:b + 1])
        comp = dg > 0 and ig > 0 and is_ > 0 and not excl
        out.append(Alba(a, b, dg, ig, is_, float(w[a:b + 1].mean()), mprev, excl, comp))
    if out:
        med = np.median([x.W_media for x in out])
        for x in out:
            if not x.compatible:
                x.categoria = "posible" if (x.delta_g > 0 and not x.excluida_hipo) else "no compatible"
            elif x.I_G > 0.5 and x.I_S > 0.5 and x.W_media >= med:
                x.categoria = "fuerte"
            elif min(x.I_G, x.I_S) < 0.15:
                x.categoria = "posible"
            else:
                x.categoria = "moderada"
    return out
