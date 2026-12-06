"""
Caminatas con recorrido GPS.

El celular graba el GPS mientras la caminata esta activa (boton iniciar/terminar) y lo manda
a la PC cada minuto y al terminar (mismo id: el archivo se reescribe). Cada caminata queda en
    caminatas/<id>.json   {id, estado, inicio_utc, fin_utc, puntos: [[t, lat, lon, alt, prec], ...]}

Al terminar se registra sola como ejercicio (actividad segun la velocidad media) para que el
modelo y el aprendizaje de comidas la tengan en cuenta.

El resumen cruza el recorrido con la glucosa de 1 min (linkup_actual.csv), S(t) a 1 min
(langevin1_actual.csv) y los pasos (pasos.csv).
"""
import csv, json, math, os, time
from datetime import datetime, timezone

import actividad

AQUI = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(AQUI, "caminatas")
os.makedirs(DIR, exist_ok=True)
PASO_M = 0.75             # m por paso (para caminatas sin GPS)
PREC_MAX = 40.0            # m: puntos GPS menos precisos se descartan para la distancia
ANTES, DESPUES = 30, 120   # min de glucosa antes y despues de la caminata en el resumen


def _t(x):
    if isinstance(x, (int, float)):
        return float(x)
    return datetime.fromisoformat(str(x).replace("Z", "+00:00")).timestamp()


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


def _ruta(id_):
    return os.path.join(DIR, os.path.basename(str(id_)) + ".json")


def _leer_csv(nombre):
    p = os.path.join(AQUI, nombre)
    if not os.path.isfile(p):
        return []
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def distancia_m(a, b):
    r = 6371000.0
    la1, la2 = math.radians(a[1]), math.radians(b[1])
    dla, dlo = la2 - la1, math.radians(b[2] - a[2])
    h = math.sin(dla / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dlo / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def limpiar(puntos):
    """Ordena, quita duplicados, puntos imprecisos y saltos imposibles (> 4 m/s caminando)."""
    pts = sorted({round(p[0]): p for p in puntos if len(p) >= 3}.values(), key=lambda p: p[0])
    out = []
    for p in pts:
        prec = p[4] if len(p) > 4 and p[4] is not None else 0
        if prec > PREC_MAX:
            continue
        if out:
            dt = max(1.0, p[0] - out[-1][0])
            if distancia_m(out[-1], p) / dt > 4.0:
                continue
        out.append(p)
    return out


def actividad_por_velocidad(kmh):
    if kmh < 4.0:
        return "caminar tranquilo"
    if kmh < 5.5:
        return "caminar a paso ligero"
    if kmh < 7.0:
        return "caminar rapido"
    return "correr suave (8 km/h)"


def guardar(d):
    """Alta o actualizacion (el celular manda el recorrido acumulado con el mismo id)."""
    id_ = str(d.get("id") or datetime.now().strftime("%Y%m%d%H%M%S"))
    previo = cargar(id_) or {}
    puntos = d.get("puntos") or []
    if previo.get("puntos"):                       # union, por si llegan tandas parciales
        vistos = {round(p[0]) for p in puntos}
        puntos = puntos + [p for p in previo["puntos"] if round(p[0]) not in vistos]
    puntos.sort(key=lambda p: p[0])
    estado = "terminada" if previo.get("estado") == "terminada" else d.get("estado", "en curso")
    c = {"id": id_, "estado": estado,
         "inicio_utc": d.get("inicio_utc") or previo.get("inicio_utc") or (_iso(puntos[0][0]) if puntos else _iso(time.time())),
         "fin_utc": ((d.get("fin_utc") or previo.get("fin_utc")) if estado == "terminada" else None)
                    or (_iso(puntos[-1][0]) if puntos else None),
         "notas": d.get("notas", previo.get("notas", "")), "puntos": puntos,
         "ejercicio_registrado": previo.get("ejercicio_registrado", False)}
    if c["estado"] == "terminada" and not c["ejercicio_registrado"]:
        r = estadisticas(c)
        if r["minutos"] >= 3:
            actividad.registrar_ejercicio({"inicio_utc": c["inicio_utc"], "minutos": round(r["minutos"], 1),
                                           "actividad": r["actividad"], "origen": "gps"})
            c["ejercicio_registrado"] = True
    tmp = _ruta(id_) + ".tmp"
    json.dump(c, open(tmp, "w", encoding="utf-8"))
    os.replace(tmp, _ruta(id_))
    return {"id": id_, "estado": c["estado"], "n_puntos": len(puntos)}


def cargar(id_):
    p = _ruta(id_)
    return json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else None


def estadisticas(c):
    pts = limpiar(c["puntos"])
    t0 = _t(c["inicio_utc"])
    t1 = _t(c["fin_utc"]) if c.get("fin_utc") else (pts[-1][0] if pts else t0)
    if c.get("estado") == "en curso":
        t1 = max(t1, pts[-1][0] if pts else t1)
    dist = sum(distancia_m(a, b) for a, b in zip(pts, pts[1:]))
    minutos = max(0.0, (t1 - t0) / 60)
    kmh = dist / 1000 / (minutos / 60) if minutos > 0 else 0.0
    pasos = actividad.pasos_en(t0, t1 + 60)
    estimada = False
    if dist < 50 and pasos > 0 and minutos > 0:      # sin GPS: distancia estimada por los pasos
        dist = pasos * PASO_M
        kmh = dist / 1000 / (minutos / 60)
        estimada = True
    act = actividad_por_velocidad(kmh)
    return {"inicio": _iso(t0), "fin": _iso(t1), "minutos": round(minutos, 1), "distancia_km": round(dist / 1000, 2),
            "kmh": round(kmh, 1), "ritmo_min_km": round(minutos / (dist / 1000), 1) if dist > 50 else None,
            "pasos": pasos, "actividad": act, "kcal": round(actividad.kcal(act, minutos), 0),
            "n_puntos": len(pts), "distancia_estimada": estimada}


def _serie(nombre, col_t, col_v, t0, t1):
    out = []
    for r in _leer_csv(nombre):
        try:
            t = _t(r[col_t]); v = float(r[col_v])
        except (KeyError, ValueError, TypeError):
            continue
        if t0 <= t <= t1:
            out.append((t, v))
    out.sort()
    return out


def _interp(serie, t):
    if not serie:
        return None
    if t <= serie[0][0]:
        return serie[0][1] if serie[0][0] - t < 600 else None
    for (ta, va), (tb, vb) in zip(serie, serie[1:]):
        if ta <= t <= tb:
            return va + (vb - va) * (t - ta) / (tb - ta) if tb > ta else va
    return serie[-1][1] if t - serie[-1][0] < 600 else None


def resumen(id_):
    c = cargar(id_)
    if c is None:
        return None
    est = estadisticas(c)
    t0, t1 = _t(est["inicio"]), _t(est["fin"])
    g = _serie("linkup_actual.csv", "utc", "mg_dl", t0 - ANTES * 60, t1 + DESPUES * 60)
    s = _serie("langevin1_actual.csv", "utc", "S", t0 - ANTES * 60, t1 + DESPUES * 60)
    pasos = [(_t(r["utc"]), float(r["pasos"])) for r in _leer_csv("pasos.csv")
             if t0 - ANTES * 60 <= _t(r["utc"]) <= t1 + DESPUES * 60]
    pts = limpiar(c["puntos"])
    g_ini = _interp(g, t0); g_fin = _interp(g, t1)
    despues = [v for t, v in g if t1 <= t <= t1 + 60 * 60]
    durante = [v for t, v in g if t0 <= t <= t1]
    est.update({
        "g_inicio": g_ini, "g_fin": g_fin,
        "dg_durante": round(g_fin - g_ini, 1) if g_ini is not None and g_fin is not None else None,
        "g_min_durante": min(durante) if durante else None,
        "g_min_1h_despues": min(despues) if despues else None})
    return {"id": c["id"], "estado": c["estado"], "notas": c.get("notas", ""), **est,
            "recorrido": [[p[0], p[1], p[2], _interp(g, p[0])] for p in pts],
            "glucosa": [[_iso(t), v] for t, v in g], "S": [[_iso(t), v] for t, v in s],
            "pasos_min": [[_iso(t), v] for t, v in pasos]}


def lista(n=50):
    out = []
    for f in sorted(os.listdir(DIR), reverse=True):
        if not f.endswith(".json"):
            continue
        c = cargar(f[:-5])
        if not c:
            continue
        try:
            e = estadisticas(c)
        except Exception:
            continue
        g = _serie("linkup_actual.csv", "utc", "mg_dl", _t(e["inicio"]) - 300, _t(e["fin"]) + 300)
        gi, gf = _interp(g, _t(e["inicio"])), _interp(g, _t(e["fin"]))
        out.append({"id": c["id"], "estado": c["estado"], **e,
                    "dg_durante": round(gf - gi, 1) if gi is not None and gf is not None else None})
        if len(out) >= n:
            break
    return sorted(out, key=lambda x: x["inicio"], reverse=True)


def en_curso():
    for c in lista(5):
        if c["estado"] == "en curso" and time.time() - _t(c["fin"]) < 15 * 60:
            return c
    return None
