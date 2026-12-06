"""
Perfil personal (sueño, peso, altura, edad, sexo, ejercicio habitual), registro de
ejercicios y pasos contados por el celular.

Gasto energetico con METs del Compendio de Actividades Fisicas 2024
(Herrmann et al., J Sport Health Sci 2024; https://pacompendium.com). Los valores de
la tabla son aproximados para actividades frecuentes: verificalos en el compendio
para la actividad exacta.

    kcal = MET_corregido x peso_kg x horas
    MET_corregido = MET x 3,5 / RMR   (RMR en mL O2/kg/min, por Harris-Benedict a
                                      partir de peso, altura, edad y sexo)

Archivos: perfil.json, ejercicios.csv, pasos.csv (pasos por minuto).
"""
import csv, json, os, time
from datetime import datetime, timezone, timedelta

AQUI = os.path.dirname(os.path.abspath(__file__))
R_PERFIL = os.path.join(AQUI, "perfil.json")
R_EJ = os.path.join(AQUI, "ejercicios.csv")
R_PASOS = os.path.join(AQUI, "pasos.csv")
ZONA = timedelta(hours=-3)                             # America/Argentina/Buenos_Aires

ACTIVIDADES = {                                        # MET aproximado (Compendio)
    "ejercicio (sin especificar)": 4.0,
    "caminar tranquilo": 3.0, "caminar a paso ligero": 4.3, "caminar rapido": 5.0,
    "subir escaleras": 4.0, "correr suave (8 km/h)": 8.3, "correr (10 km/h)": 9.8,
    "bicicleta paseo": 4.0, "bicicleta moderada": 6.8, "bicicleta fija moderada": 6.8,
    "spinning": 8.5, "pesas / musculacion": 3.5, "pesas intenso": 6.0,
    "gimnasia / funcional": 5.0, "yoga": 2.5, "pilates": 3.0, "estiramientos": 2.3,
    "natacion moderada": 5.8, "futbol recreativo": 7.0, "tenis": 7.3, "padel": 6.0,
    "baile": 5.0, "tareas de la casa": 3.3, "jardineria": 3.8,
}
DIAS = ["lun", "mar", "mie", "jue", "vie", "sab", "dom"]

PERFIL_DEFECTO = {
    "dormir": "00:00", "despertar": "06:00",
    "usar_finde": False, "dormir_finde": "01:00", "despertar_finde": "08:00",
    "peso_kg": None, "altura_cm": None, "edad": None, "sexo": "",
    "ejercicio_habitual": [],          # [{"dias": ["lun","mie"], "hora": "18:00", "minutos": 45, "actividad": "..."}]
    "detector_horario_personal": True, # ventanas de ingesta desde despertar hasta dormir
}


def _t(s):
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def perfil():
    p = dict(PERFIL_DEFECTO)
    if os.path.isfile(R_PERFIL):
        p.update(json.load(open(R_PERFIL, encoding="utf-8")))
    return p


def guardar_perfil(nuevo):
    p = perfil()
    p.update({k: v for k, v in nuevo.items() if k in PERFIL_DEFECTO})
    json.dump(p, open(R_PERFIL, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    return p


def _hm(s):
    h, m = str(s).split(":")
    return int(h) + int(m) / 60


def horario_sueno(fecha_local=None):
    """(dormir, despertar) en horas decimales para ese dia (fin de semana si corresponde)."""
    p = perfil()
    finde = fecha_local is not None and fecha_local.weekday() >= 5 and p.get("usar_finde")
    if finde:
        return _hm(p["dormir_finde"]), _hm(p["despertar_finde"])
    return _hm(p["dormir"]), _hm(p["despertar"])


def ventana_ingestas():
    """(hora_inicio, hora_fin) para detectar_ingestas: inicios de ventana de 2,5 h entre
    el despertar y media hora antes de dormir. None si se usa el horario de la tesis."""
    p = perfil()
    if not p.get("detector_horario_personal"):
        return None
    dormir, despertar = horario_sueno()
    fin = dormir - 0.5 if dormir > despertar else 23.75
    return despertar, max(despertar + 1, min(fin, 23.75))


def horas_despierto(t_epoch):
    loc = datetime.fromtimestamp(t_epoch, timezone.utc) + ZONA
    _, despertar = horario_sueno(loc)
    h = loc.hour + loc.minute / 60
    return (h - despertar) % 24


def dormido(t_epoch):
    loc = datetime.fromtimestamp(t_epoch, timezone.utc) + ZONA
    dormir, despertar = horario_sueno(loc)
    h = loc.hour + loc.minute / 60
    return (dormir <= h < despertar) if dormir < despertar else (h >= dormir or h < despertar)


# ---------------------------------------------------------------- energia
def rmr_ml_kg_min(p=None):
    p = p or perfil()
    w, h, a, s = p.get("peso_kg"), p.get("altura_cm"), p.get("edad"), (p.get("sexo") or "").lower()
    if not (w and h and a and s in ("m", "f", "hombre", "mujer")):
        return 3.5
    if s in ("m", "hombre"):
        kcal_dia = 66.473 + 13.7516 * w + 5.0033 * h - 6.755 * a
    else:
        kcal_dia = 655.0955 + 9.5634 * w + 1.8496 * h - 4.6756 * a
    return kcal_dia / 1440 / 5 / w * 1000


def met_corregido(met, p=None):
    return met * 3.5 / rmr_ml_kg_min(p)


def kcal(actividad, minutos, p=None):
    p = p or perfil()
    met = ACTIVIDADES.get(actividad, 4.0)
    peso = p.get("peso_kg") or 70
    return met_corregido(met, p) * peso * minutos / 60


# ---------------------------------------------------------------- registros
def _leer(ruta):
    if not os.path.isfile(ruta):
        return []
    with open(ruta, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def registrar_ejercicio(d):
    act = d.get("actividad") or "ejercicio (sin especificar)"
    minutos = float(d.get("minutos") or 30)
    fila = {"inicio_utc": d.get("inicio_utc") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "minutos": minutos, "actividad": act, "met": ACTIVIDADES.get(act, 4.0),
            "kcal": round(kcal(act, minutos), 1), "origen": d.get("origen", "registrado")}
    nuevo = not os.path.isfile(R_EJ)
    with open(R_EJ, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(fila))
        if nuevo:
            w.writeheader()
        w.writerow(fila)
    return fila


def ejercicios_en(t0, t1):
    """Ejercicios (registrados + habituales del perfil) que se solapan con [t0, t1] (epoch s).
    Devuelve lista de (inicio, fin, met, actividad, origen)."""
    out = []
    for r in _leer(R_EJ):
        a = _t(r["inicio_utc"]).timestamp()
        b = a + float(r["minutos"]) * 60
        if b > t0 and a < t1:
            out.append((a, b, float(r["met"]), r["actividad"], r.get("origen", "registrado")))
    p = perfil()
    for e in p.get("ejercicio_habitual", []):
        dia0 = (datetime.fromtimestamp(t0, timezone.utc) + ZONA).replace(hour=0, minute=0, second=0, microsecond=0)
        for k in (-1, 0, 1):
            dia = dia0 + timedelta(days=k)
            if DIAS[dia.weekday()] not in e.get("dias", []):
                continue
            h = _hm(e.get("hora", "18:00"))
            a = (dia + timedelta(hours=h) - ZONA).timestamp()
            b = a + float(e.get("minutos", 30)) * 60
            if b > t0 and a < t1:
                act = e.get("actividad") or "ejercicio (sin especificar)"
                out.append((a, b, ACTIVIDADES.get(act, 4.0), act, "habitual"))
    return out


def met_minutos(t0, t1):
    """MET-minutos de ejercicio (por encima del reposo) dentro de [t0, t1]."""
    tot = 0.0
    for a, b, met, _, _ in ejercicios_en(t0, t1):
        tot += max(0.0, met - 1) * max(0.0, min(b, t1) - max(a, t0)) / 60
    return tot


def registrar_pasos(muestras):
    """muestras: [{"t": iso, "pasos": pasos en ese minuto}] (el celular manda incrementos)."""
    previos = {r["utc"] for r in _leer(R_PASOS)}
    nuevas = []
    for m in muestras:
        t = _t(m["t"]).replace(second=0, microsecond=0).isoformat()
        if t not in previos and int(m.get("pasos", 0)) >= 0:
            nuevas.append({"utc": t, "pasos": int(m["pasos"])})
            previos.add(t)
    if nuevas:
        nuevo = not os.path.isfile(R_PASOS)
        with open(R_PASOS, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["utc", "pasos"])
            if nuevo:
                w.writeheader()
            w.writerows(nuevas)
    return len(nuevas)


def pasos_en(t0, t1):
    return sum(int(r["pasos"]) for r in _leer(R_PASOS) if t0 <= _t(r["utc"]).timestamp() < t1)


def pasos_por_hora(horas=24):
    """Pasos agrupados por hora en las ultimas `horas` horas (para graficar)."""
    desde = time.time() - horas * 3600
    cub = {}
    for r in _leer(R_PASOS):
        t = _t(r["utc"]).timestamp()
        if t >= desde:
            k = int(t // 3600) * 3600
            cub[k] = cub.get(k, 0) + int(r["pasos"])
    return [{"t": datetime.fromtimestamp(k, timezone.utc).isoformat(), "pasos": v} for k, v in sorted(cub.items())]


def resumen_hoy():
    ahora = time.time()
    loc = datetime.fromtimestamp(ahora, timezone.utc) + ZONA
    inicio = (loc.replace(hour=0, minute=0, second=0, microsecond=0) - ZONA).timestamp()
    ej = ejercicios_en(inicio, inicio + 86400)
    return {"pasos_hoy": pasos_en(inicio, ahora),
            "ejercicios_hoy": [{"inicio": datetime.fromtimestamp(a, timezone.utc).isoformat(), "minutos": round((b - a) / 60),
                                "actividad": act, "origen": o, "kcal": round(kcal(act, (b - a) / 60), 0)}
                               for a, b, _, act, o in ej],
            "dormido_ahora": dormido(ahora)}
