"""
Lector de la balanza de bioimpedancia "SWAN" (protocolo Icomon/MGB, igual al MGBHandler de openScale).

Escucha por Bluetooth; cuando la balanza se enciende (al subirse), se conecta, le manda los comandos
de inicio (sexo, edad, altura, fecha, hora, kg) por 0xFFB1 y lee por 0xFFB2:
    paquete 8 bytes tipo 0xCA -> peso final (centesimas de kg)
    paquete 8 bytes tipo 0xCB -> impedancia (ohmios)
    paquetes 20 bytes         -> composicion calculada por la balanza (si la manda)
Guarda cada medicion en balanza.csv con la hora UTC. Indice de masa libre de grasa: altura^2 / impedancia.

IMPORTANTE: la balanza acepta una sola conexion. Si openScale del celular la toma primero, este programa no
la ve en esa medicion (y viceversa).
Requiere: pip install bleak
"""
import asyncio, csv, json, os, sys
from datetime import datetime, timezone

AQUI = os.path.dirname(os.path.abspath(__file__))
SALIDA = os.path.join(AQUI, "balanza.csv")
NOMBRE = "SWAN"
CFG = "0000ffb1-0000-1000-8000-00805f9b34fb"
DATOS = "0000ffb2-0000-1000-8000-00805f9b34fb"
CAMPOS = ["utc", "peso_kg", "impedancia_ohm", "indice_h2_z", "grasa_pct_balanza", "musculo_pct_balanza",
          "agua_pct_balanza", "hueso_kg_balanza"]


def perfil():
    try:
        p = json.load(open(os.path.join(AQUI, "perfil.json"), encoding="utf-8"))
        return (1 if str(p.get("sexo", "hombre")).lower().startswith("h") else 2,
                int(p.get("edad", 50)), int(p.get("altura_cm", 170)))
    except Exception:
        return 1, 50, 170


def comando(b2, b3, b4, b5):
    """Trama de 8 bytes AC 02 b2 b3 b4 b5 CC chk; chk = byte bajo de la suma de b2..CC."""
    cuerpo = [b2 & 0xFF, b3 & 0xFF, b4 & 0xFF, b5 & 0xFF, 0xCC]
    return bytes([0xAC, 0x02] + cuerpo + [sum(cuerpo) & 0xFF])


def comandos_inicio():
    sexo, edad, altura = perfil()
    ahora = datetime.now()
    return [comando(0xF7, 0, 0, 0), comando(0xFA, 0, 0, 0), comando(0xFB, sexo, edad, altura),
            comando(0xFD, ahora.year - 2000, ahora.month, ahora.day),
            comando(0xFC, ahora.hour, ahora.minute, ahora.second), comando(0xFE, 0x06, 1, 0)]


class Medicion:
    def __init__(self):
        self.peso = self.imp = None
        self.comp = {}

    def paquete(self, d: bytes):
        """Interpreta un paquete de notificacion (logica del MGBHandler de openScale)."""
        if len(d) == 8 and d[0] == 0xAC and d[1] == 0x02:
            tipo = d[6]
            if tipo == 0xCA and d[4] == 0 and d[5] == 0:
                self.peso = ((d[2] << 8) | d[3]) / 10.0
            elif tipo == 0xCB and d[2] == 0xFD and d[3] == 0x01:
                z = (d[4] << 8) | d[5]
                if 1 <= z <= 1499:
                    self.imp = z
        elif len(d) == 20 and d[0] == 0xAC and d[1] in (0x02, 0x03) and d[2] == 0xFF:
            self.comp["peso"] = ((d[12] << 8) | d[13]) / 10.0
            self.comp["grasa"] = ((d[16] << 8) | d[17]) / 10.0
        elif len(d) == 20 and d[0] == 0x01 and d[1] == 0x00:
            le = lambda i: (d[i] | (d[i + 1] << 8)) / 10.0
            self.comp.update(musculo=le(2), hueso=le(6), agua=le(8))

    def completa(self):
        return self.peso is not None and self.imp is not None


def guardar(m: Medicion):
    _, _, altura = perfil()
    nuevo = not os.path.isfile(SALIDA)
    with open(SALIDA, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        if nuevo:
            w.writeheader()
        w.writerow({"utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "peso_kg": m.peso if m.peso is not None else m.comp.get("peso", ""),
                    "impedancia_ohm": m.imp or "",
                    "indice_h2_z": round(altura ** 2 / m.imp, 2) if m.imp else "",
                    "grasa_pct_balanza": m.comp.get("grasa", ""), "musculo_pct_balanza": m.comp.get("musculo", ""),
                    "agua_pct_balanza": m.comp.get("agua", ""), "hueso_kg_balanza": m.comp.get("hueso", "")})
    print(f"balanza: {m.peso} kg, impedancia {m.imp} ohm -> guardado", flush=True)


def guardar_registro(r: dict) -> bool:
    """Guarda una medicion que llega del celular (POST /api/balanza). Devuelve False si ya estaba."""
    _, _, altura = perfil()
    utc = str(r.get("utc", ""))
    if os.path.isfile(SALIDA):
        with open(SALIDA, encoding="utf-8") as f:
            if any(fila.get("utc") == utc for fila in csv.DictReader(f)):
                return False
    comp = r.get("composicion_balanza") or {}
    imp = r.get("impedancia_ohm")
    nuevo = not os.path.isfile(SALIDA)
    with open(SALIDA, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        if nuevo:
            w.writeheader()
        w.writerow({"utc": utc, "peso_kg": r.get("peso_kg", ""), "impedancia_ohm": imp or "",
                    "indice_h2_z": round(altura ** 2 / float(imp), 2) if imp else "",
                    "grasa_pct_balanza": comp.get("grasa", ""), "musculo_pct_balanza": comp.get("musculo", ""),
                    "agua_pct_balanza": comp.get("agua", ""), "hueso_kg_balanza": comp.get("hueso", "")})
    print(f"balanza (celular): {r.get('peso_kg')} kg, impedancia {imp} ohm -> guardado", flush=True)
    return True


async def medir(dispositivo):
    from bleak import BleakClient
    m = Medicion()
    async with BleakClient(dispositivo, timeout=15) as c:
        await c.start_notify(DATOS, lambda _h, d: m.paquete(bytes(d)))
        for cmd in comandos_inicio():
            await c.write_gatt_char(CFG, cmd, response=False)
            await asyncio.sleep(0.15)
        for _ in range(600):                      # hasta 60 s esperando peso e impedancia
            if m.completa():
                break
            await asyncio.sleep(0.1)
        await asyncio.sleep(1.5)                   # dar tiempo a los paquetes de composicion
    if m.peso is not None or m.comp:
        guardar(m)
    else:
        print("balanza: conectada pero sin medicion", flush=True)


async def main():
    from bleak import BleakScanner
    print("Esperando la balanza SWAN (subite descalzo para encenderla)...", flush=True)
    while True:
        try:
            d = await BleakScanner.find_device_by_name(NOMBRE, timeout=10)
            if d:
                await medir(d)
                await asyncio.sleep(90)            # no volver a medir la misma subida
        except Exception as e:
            print("balanza: error", e, flush=True)
            await asyncio.sleep(10)


if __name__ == "__main__":
    try:
        import bleak  # noqa: F401
    except ImportError:
        print("balanza: falta instalar 'bleak'. Ejecuta una vez instalar_balanza.bat y reinicia iniciar_todo.bat", flush=True)
        import time
        while True:                       # no se cierra, para que sistema.py no la reinicie cada 30 s
            time.sleep(3600)
    asyncio.run(main())


def calcular(peso, imp, sexo, edad, altura):
    """Parametros propios a partir de peso e impedancia (ecuaciones publicadas de BIA, no las de la balanza).
    La SWAN mide de pie a pie, asi que los valores absolutos son aproximados: lo util es la tendencia."""
    r = {"imc": round(peso / (altura / 100) ** 2, 1)}
    if not imp:
        return r
    hz = altura ** 2 / imp
    h = 1 if sexo == 1 else 0
    # Sun et al. 2003 (NHANES III): masa libre de grasa y agua corporal total
    mlg = (-10.68 + 0.65 * hz + 0.26 * peso + 0.02 * imp) if h else (-9.53 + 0.69 * hz + 0.17 * peso + 0.02 * imp)
    agua = (1.203 + 0.449 * hz + 0.176 * peso) if h else (3.747 + 0.450 * hz + 0.113 * peso)
    # Janssen et al. 2000: masa muscular esqueletica
    mme = 0.401 * hz + 3.825 * h - 0.071 * edad + 5.102
    grasa = peso - mlg
    r.update({"h2_z": round(hz, 1), "masa_libre_grasa_kg": round(mlg, 1), "grasa_kg": round(grasa, 1),
              "grasa_pct": round(100 * grasa / peso, 1), "agua_l": round(agua, 1),
              "agua_pct": round(100 * agua / peso, 1), "musculo_kg": round(mme, 1),
              "musculo_pct": round(100 * mme / peso, 1), "musculo_indice": round(mme / (altura / 100) ** 2, 1)})
    return r


def resumen(n=10):
    """Ultimas n mediciones con los parametros calculados, la mas reciente primero."""
    if not os.path.isfile(SALIDA):
        return {"mediciones": []}
    sexo, edad, altura = perfil()
    filas = list(csv.DictReader(open(SALIDA, encoding="utf-8")))[-n:][::-1]
    out = []
    for f in filas:
        try:
            peso = float(f["peso_kg"])
        except (ValueError, KeyError):
            continue
        imp = float(f["impedancia_ohm"]) if f.get("impedancia_ohm") else None
        local = datetime.fromisoformat(f["utc"].replace("Z", "+00:00")).astimezone()
        d = {"utc": f["utc"], "fecha": local.strftime("%d/%m %H:%M"), "peso_kg": peso, "impedancia_ohm": imp,
             **calcular(peso, imp, sexo, edad, altura)}
        for k in ("grasa_pct_balanza", "musculo_pct_balanza", "agua_pct_balanza", "hueso_kg_balanza"):
            if f.get(k):
                d[k] = float(f[k])
        out.append(d)
    return {"mediciones": out}
