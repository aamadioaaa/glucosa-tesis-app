"""Lectura NFC del sensor Libre: identifica la variante, intenta descifrar la FRAM
y extrae la temperatura cruda de cada registro.

Solo procesa lo que el celular leyó (comandos de lectura). No escribe nada en el sensor.

Referencias públicas del formato (proyectos de código abierto xDrip+, DiaBLE,
LibreTools/LibreOOP): FRAM de 344 bytes = 43 bloques de 8; encabezado 0-23,
cuerpo 24-319 (16 registros de tendencia + 32 de historia, 6 bytes c/u), pie 320-343.
La temperatura es un valor crudo del termistor (no °C) y mide la piel bajo el sensor.
"""
import csv, json, os
from datetime import datetime, timezone

AQUI = os.path.dirname(os.path.abspath(__file__))
CARPETA = os.path.join(AQUI, "nfc")
CSV = os.path.join(AQUI, "nfc_temperatura.csv")

# ---------------------------------------------------------------- variante
VARIANTES = {
    0xDF: "Libre 1", 0xA2: "Libre 1 (nuevo)", 0xE5: "Libre US 14 días", 0xE6: "Libre US 14 días",
    0x70: "Libre Pro/H", 0x9D: "Libre 2", 0xC5: "Libre 2", 0xC6: "Libre 2 (Gen2?)",
    0x76: "Libre 2 US / Gen2", 0x7F: "Libre 2 Gen2", 0x2B: "Libre 2 Plus (Gen2?)", 0x2C: "Libre 2 Plus (Gen2?)",
}


def variante(patch):
    if not patch:
        return "desconocida (sin patchInfo)"
    return VARIANTES.get(patch[0], f"desconocida (0x{patch[0]:02X})")


# ---------------------------------------------------------------- CRC Libre
def _crc16(data):
    crc = 0xFFFF
    for b in data:
        crc = ((crc >> 8) | (crc << 8)) & 0xFFFF
        crc ^= b
        crc ^= (crc & 0xFF) >> 4
        crc ^= (crc << 12) & 0xFFFF
        crc ^= ((crc & 0xFF) << 5) & 0xFFFF
    return crc


def _rev16(x):
    return int(f"{x:016b}"[::-1], 2)


def crc_ok(fram):
    """True si las 3 secciones tienen CRC válido (prueba las variantes de orden conocidas)."""
    if len(fram) < 344:
        return False
    secciones = [(0, 24), (24, 320), (320, 344)]

    def ok(a, b):
        guard_le = fram[a] | fram[a + 1] << 8
        guard_be = fram[a] << 8 | fram[a + 1]
        c = _crc16(fram[a + 2:b])
        return any(g == v for g in (guard_le, guard_be) for v in (c, _rev16(c)))
    return all(ok(a, b) for a, b in secciones)


# ---------------------------------------------------------------- descifrado Libre 2
_CLAVE = [0xA0C5, 0x6860, 0x0000, 0x14C6]


def _op(v):
    r = v >> 2
    if v & 1:
        r ^= _CLAVE[1]
    if v & 2:
        r ^= _CLAVE[0]
    return r


def _cripto(e):
    r0 = _op(e[0]) ^ e[3]
    r1 = _op(r0) ^ e[2]
    r2 = _op(r1) ^ e[1]
    r3 = _op(r2) ^ e[0]
    r4 = _op(r3)
    r5 = _op(r4 ^ r0)
    r6 = _op(r5 ^ r1)
    r7 = _op(r6 ^ r2)
    return [(r3 ^ r7) & 0xFFFF, (r2 ^ r6) & 0xFFFF, (r1 ^ r5) & 0xFFFF, (r0 ^ r4) & 0xFFFF]


def _variables(uid, x, y):
    s1 = ((uid[5] << 8 | uid[4]) + x + y) & 0xFFFF
    s2 = ((uid[3] << 8 | uid[2]) + _CLAVE[2]) & 0xFFFF
    s3 = ((uid[1] << 8 | uid[0]) + x * 2) & 0xFFFF
    s4 = 0x241A ^ _CLAVE[3]
    return [s1, s2, s3, s4]


def _descifrar(uid, fram, arg_de_bloque):
    out = bytearray()
    for i in range(43):
        k = _cripto(_variables(uid, i, arg_de_bloque(i)))
        for j in range(4):
            out.append(fram[i * 8 + 2 * j] ^ (k[j] & 0xFF))
            out.append(fram[i * 8 + 2 * j + 1] ^ (k[j] >> 8))
    return bytes(out)


def descifrar(uid, patch, fram):
    """Prueba sin cifrar y las variantes conocidas de Libre 2; devuelve (fram_clara, metodo) o (None, None)."""
    if crc_ok(fram):
        return fram, "sin cifrar"
    if not patch or len(patch) < 6:
        return None, None
    i4, i5 = patch[4], patch[5]
    candidatos = {
        "libre2": lambda b: ((i5 << 8) | i4) ^ 0x44,
        "libre2 (alt)": lambda b: (i5 << 8) | (i4 ^ 0x44),
        "US 14 días": lambda b: 0xCADC if (b < 3 or b >= 40) else ((i5 << 8) | i4),
    }
    for orden, u in (("", uid), (", UID invertido", uid[::-1])):
        for nombre, f in candidatos.items():
            clara = _descifrar(u, fram, f)
            if crc_ok(clara):
                return clara, nombre + orden
    return None, None


# ---------------------------------------------------------------- registros
def _bits(buf, inicio, n):
    v = 0
    for k in range(n):
        p = inicio + k
        if buf[p // 8] >> (p % 8) & 1:
            v |= 1 << k
    return v


def _registro(r):
    adj = _bits(r, 0x26, 9) << 2
    if _bits(r, 0x2F, 1):
        adj = -adj
    return {"glucosa_cruda": _bits(r, 0, 14), "temp_cruda": _bits(r, 0x1A, 12) << 2, "ajuste_temp": adj}


def registros(fram):
    i_tend, i_hist = fram[26], fram[27]
    edad = fram[316] | fram[317] << 8
    tend = []
    for k in range(16):  # k=0 es el minuto actual
        pos = (i_tend - 1 - k) % 16
        tend.append({"min_sensor": edad - k, **_registro(fram[28 + pos * 6: 34 + pos * 6])})
    hist = []
    ultimo15 = edad - (edad % 15)
    for k in range(32):
        pos = (i_hist - 1 - k) % 32
        hist.append({"min_sensor": ultimo15 - 15 * k, **_registro(fram[124 + pos * 6: 130 + pos * 6])})
    return edad, tend, hist


# ---------------------------------------------------------------- entrada desde el celular
def procesar(d):
    os.makedirs(CARPETA, exist_ok=True)
    ahora = datetime.now(timezone.utc)
    uid = bytes.fromhex(d.get("uid", ""))   # tal cual Tag.getId() de Android (LSB primero)
    patch = bytes.fromhex(d.get("patch_info", "") or "")
    fram = bytes.fromhex(d.get("fram", "") or "")
    res = {"utc": ahora.isoformat(timespec="seconds"), "uid": uid[::-1].hex(":").upper(),
           "patch_info": patch.hex().upper(), "variante": variante(patch),
           "bytes_fram": len(fram), "errores": d.get("errores", [])}
    if len(fram) >= 344:
        clara, metodo = descifrar(uid, patch, fram[:344])
        res["descifrado"] = metodo or "no (CRC inválido con todos los métodos conocidos)"
        if clara:
            edad, tend, hist = registros(clara)
            res.update(min_sensor=edad, tendencia=tend, historia=hist,
                       temp_cruda=tend[0]["temp_cruda"], estado_sensor=clara[4])
            nuevo = not os.path.exists(CSV)
            with open(CSV, "a", newline="") as f:
                w = csv.writer(f)
                if nuevo:
                    w.writerow(["utc_lectura", "min_sensor", "glucosa_cruda", "temp_cruda", "ajuste_temp"])
                for r in tend:
                    w.writerow([res["utc"], r["min_sensor"], r["glucosa_cruda"], r["temp_cruda"], r["ajuste_temp"]])
    else:
        res["descifrado"] = "no se leyó la FRAM completa"
    nombre = ahora.strftime("%Y%m%d_%H%M%S") + ".json"
    json.dump({"crudo": d, "resultado": res}, open(os.path.join(CARPETA, nombre), "w"), indent=1)
    res["archivo"] = "nfc/" + nombre
    corto = {k: v for k, v in res.items() if k not in ("tendencia", "historia")}
    if "tendencia" in res:
        corto["temp_cruda_ult_16"] = [r["temp_cruda"] for r in res["tendencia"]]
    return corto
