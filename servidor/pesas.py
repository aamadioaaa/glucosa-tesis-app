"""
Registro de sesiones de pesas (mancuernas).

Flujo desde el celular (pagina /pesas): elegir grupo -> "Empezar" -> "Terminar" (esfuerzo 1-10 y notas).
Tambien se puede cargar una sesion ya hecha (inicio + minutos).

Archivos:
    pesas_en_curso.json   sesion abierta (si la hay)
    pesas.csv             una fila por sesion terminada
Cada sesion terminada se registra ademas en ejercicios.csv (via actividad.registrar_ejercicio), asi
los MET-minutos ya cuentan para el aprendizaje de comidas.

Campos de pesas.csv:
    id, inicio_utc, fin_utc, minutos, grupo, esfuerzo (RPE 1-10), comida_previa_min (minutos desde la
    ultima comida registrada en comidas.csv al empezar), comida_previa_hc_g, g_inicio, notas, origen

El resumen de cada sesion cruza con la glucosa de 1 min (linkup_actual.csv): -30 a +180 min, y la
media de las 24 h siguientes frente a las 24 h previas (efecto tardio sobre la sensibilidad).
"""
import csv, json, os, time
from datetime import datetime, timezone

import actividad

AQUI = os.path.dirname(os.path.abspath(__file__))
R_CSV = os.path.join(AQUI, "pesas.csv")
R_VIVA = os.path.join(AQUI, "pesas_en_curso.json")
GRUPOS = ["hombros", "pecho", "espalda", "piernas"]          # rotacion habitual
OTROS = ["brazos", "cuerpo completo", "core"]
CAMPOS = ["id", "inicio_utc", "fin_utc", "minutos", "grupo", "esfuerzo", "comida_previa_min",
          "comida_previa_hc_g", "g_inicio", "notas", "origen"]
ANTES, DESPUES = 30, 180


def _t(x):
    if isinstance(x, (int, float)):
        return float(x)
    return datetime.fromisoformat(str(x).replace("Z", "+00:00")).timestamp()


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


def _leer(nombre):
    p = os.path.join(AQUI, nombre)
    if not os.path.isfile(p):
        return []
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _glucosa():
    """[(t, mg_dl)] de linkup_actual.csv (1 min)."""
    out = []
    for r in _leer("linkup_actual.csv"):
        try:
            out.append((_t(r["utc"]), float(r["mg_dl"])))
        except (KeyError, ValueError, TypeError):
            pass
    return sorted(out)


def _g_en(t, g=None, tol=300):
    g = g if g is not None else _glucosa()
    if not g:
        return None
    c = min(g, key=lambda p: abs(p[0] - t))
    return c[1] if abs(c[0] - t) <= tol else None


def _ultima_comida(t):
    mejor = None
    for r in _leer("comidas.csv"):
        try:
            tc = _t(r["hora_comida_utc"])
        except (KeyError, ValueError, TypeError):
            continue
        if tc <= t and (mejor is None or tc > mejor[0]):
            mejor = (tc, r.get("carbohidratos_g") or "")
    return mejor


def en_curso():
    if not os.path.isfile(R_VIVA):
        return None
    try:
        v = json.load(open(R_VIVA, encoding="utf-8"))
        v["minutos_transcurridos"] = round((time.time() - _t(v["inicio_utc"])) / 60, 1)
        return v
    except Exception:
        return None


def lista():
    return sorted(_leer("pesas.csv"), key=lambda r: r["inicio_utc"], reverse=True)


def proximo_grupo():
    s = lista()
    previos = [r["grupo"] for r in s if r["grupo"] in GRUPOS]
    if not previos:
        return GRUPOS[0]
    return GRUPOS[(GRUPOS.index(previos[0]) + 1) % len(GRUPOS)]


def _cerrar(inicio, fin, grupo, esfuerzo, notas, origen):
    minutos = round((fin - inicio) / 60, 1)
    if minutos < 1:
        raise ValueError("la sesion dura menos de 1 minuto")
    com = _ultima_comida(inicio)
    fila = {
        "id": datetime.fromtimestamp(inicio).strftime("%Y%m%d%H%M%S"),
        "inicio_utc": _iso(inicio), "fin_utc": _iso(fin), "minutos": minutos,
        "grupo": grupo, "esfuerzo": esfuerzo if esfuerzo not in (None, "") else "",
        "comida_previa_min": round((inicio - com[0]) / 60) if com else "",
        "comida_previa_hc_g": com[1] if com else "",
        "g_inicio": _g_en(inicio) or "", "notas": (notas or "").replace("\n", " ").strip(),
        "origen": origen,
    }
    nuevo = not os.path.isfile(R_CSV)
    with open(R_CSV, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        if nuevo:
            w.writeheader()
        w.writerow(fila)
    try:
        e = float(esfuerzo) if esfuerzo not in (None, "") else 6
    except ValueError:
        e = 6
    actividad.registrar_ejercicio({
        "inicio_utc": fila["inicio_utc"], "minutos": minutos,
        "actividad": "pesas intenso" if e >= 7 else "pesas / musculacion",
        "origen": f"pesas ({grupo})"})
    return fila


def accion(d):
    a = d.get("accion")
    if a == "iniciar":
        if en_curso():
            raise ValueError("ya hay una sesion en curso")
        v = {"inicio_utc": d.get("inicio_utc") or _iso(time.time()),
             "grupo": d.get("grupo") or proximo_grupo()}
        json.dump(v, open(R_VIVA, "w", encoding="utf-8"))
        return {"en_curso": en_curso()}
    if a == "terminar":
        v = en_curso()
        if not v:
            raise ValueError("no hay sesion en curso")
        fila = _cerrar(_t(v["inicio_utc"]), _t(d.get("fin_utc") or time.time()),
                       d.get("grupo") or v["grupo"], d.get("esfuerzo"), d.get("notas"), "en vivo")
        os.remove(R_VIVA)
        return {"guardada": fila}
    if a == "cancelar":
        if os.path.isfile(R_VIVA):
            os.remove(R_VIVA)
        return {"en_curso": None}
    if a == "registrar":                       # sesion ya hecha
        ini = _t(d["inicio_utc"])
        fila = _cerrar(ini, ini + float(d["minutos"]) * 60, d.get("grupo") or "sin especificar",
                       d.get("esfuerzo"), d.get("notas"), "cargada despues")
        return {"guardada": fila}
    raise ValueError("accion desconocida")


def resumen(id_):
    s = next((r for r in lista() if r["id"] == id_), None)
    if not s:
        return None
    a, b = _t(s["inicio_utc"]), _t(s["fin_utc"])
    g = _glucosa()
    curva = [[round((t - a) / 60, 1), v] for t, v in g if a - ANTES * 60 <= t <= b + DESPUES * 60]
    g0 = _g_en(a, g)
    vent = lambda t0, t1: [v for t, v in g if t0 <= t < t1]
    dur = [v for t, v in g if a <= t <= b]
    post = vent(b, b + DESPUES * 60)
    d24, a24 = vent(b, b + 86400), vent(a - 86400, a)
    m = lambda x: round(sum(x) / len(x), 1) if x else None
    return {
        **s, "curva": curva, "g_inicio": g0,
        "delta_max_durante": round(max(dur) - g0, 1) if dur and g0 else None,
        "g_fin": _g_en(b, g),
        "delta_fin": round(_g_en(b, g) - g0, 1) if g0 and _g_en(b, g) else None,
        "pico_post": max(post) if post else None, "minimo_post": min(post) if post else None,
        "media_24h_despues": m(d24), "media_24h_antes": m(a24),
        "horas_24h_despues": round(len(d24) / 60, 1),
    }


def estado():
    return {"en_curso": en_curso(), "proximo": proximo_grupo(), "grupos": GRUPOS + OTROS,
            "sesiones": lista()[:30]}
