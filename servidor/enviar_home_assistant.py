"""
Envia el estado de la glucosa a Home Assistant cada minuto (modo "push").

Sirve para cualquier instalacion de Home Assistant (tambien "Container", que no tiene
complementos ni acceso facil a la carpeta de configuracion): no hay que tocar YAML en HA.
Usa la API REST de Home Assistant (POST /api/states/<entidad>) con un token de larga duracion.

Configuracion: copiar ha_config.ejemplo.json como ha_config.json y completar:
    "url":   direccion de Home Assistant, p. ej. http://192.168.0.51:8123
    "token": token de acceso de larga duracion (HA > tu perfil > Seguridad > Crear token)

Lee los datos del servidor local (app_comidas.py, puerto 8766, por la IP local o 127.0.0.1), que tiene que
estar corriendo. Las entidades se llaman igual que en home_assistant/glucosa_s.yaml, asi el
panel y las automatizaciones sirven con cualquiera de los dos metodos.
Nota: las entidades creadas por la API no quedan en el registro de HA; despues de reiniciar HA
reaparecen con el siguiente envio (1 min). El historial y las estadisticas se guardan igual.
"""
import json, os, socket, time, urllib.error, urllib.request
from datetime import datetime

AQUI = os.path.dirname(os.path.abspath(__file__))
R_CFG = os.path.join(AQUI, "ha_config.json")
PUERTO_LOCAL = 8766


def _ip_lan():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def leer_local():
    """Pide /api/ha a nuestro servidor. Prueba la IP de la red local y 127.0.0.1, y solo acepta
    una respuesta que sea realmente la nuestra (otro programa puede ocupar el puerto en 127.0.0.1)."""
    errores = []
    for host in [h for h in (_ip_lan(), "127.0.0.1") if h]:
        url = f"http://{host}:{PUERTO_LOCAL}/api/ha"
        try:
            d = json.load(urllib.request.urlopen(url, timeout=20))
            if isinstance(d, dict) and "glucosa" in d:
                return d
            errores.append(f"{host}: respuesta que no es del servidor de glucosa")
        except urllib.error.HTTPError as e:
            errores.append(f"{host}: {e.code} (otro programa en el puerto {PUERTO_LOCAL}?)")
        except Exception as e:
            errores.append(f"{host}: {e}")
    raise RuntimeError("servidor local no responde: " + "; ".join(errores))
INTERVALO = 60


def cfg():
    if not os.path.isfile(R_CFG):
        raise SystemExit("Falta ha_config.json: copia ha_config.ejemplo.json con ese nombre y completa "
                         "la direccion de Home Assistant y tu token de larga duracion.")
    c = json.load(open(R_CFG, encoding="utf-8"))
    if not c.get("token") or "PEGAR" in c.get("token", ""):
        raise SystemExit("ha_config.json no tiene el token. Crealo en Home Assistant > tu perfil > Seguridad.")
    return c


def entidades(d):
    """Lista de (entity_id, estado, atributos) a partir de /api/ha."""
    def med(unidad, icono, nombre, **extra):
        return {"unit_of_measurement": unidad, "state_class": "measurement", "icon": icono,
                "friendly_name": nombre, **extra}
    uc = d.get("ultima_caminata") or {}
    out = [
        ("sensor.glucosa", d.get("glucosa"),
         med("mg/dL", "mdi:diabetes", "Glucosa", tendencia=d.get("tendencia"),
             tendencia_texto=d.get("tendencia_texto"), hora_utc=d.get("hora_utc"), sensor=d.get("sensor"))),
        ("sensor.glucosa_tendencia", d.get("tendencia_texto") or "desconocida",
         {"icon": "mdi:trending-up", "friendly_name": "Glucosa tendencia"}),
        ("sensor.glucosa_minutos_sin_lectura", d.get("minutos_desde_lectura"),
         med("min", "mdi:timer-sand", "Glucosa minutos sin lectura")),
        ("sensor.forzamiento_s", d.get("S_1min"),
         {"state_class": "measurement", "icon": "mdi:sine-wave", "friendly_name": "Forzamiento S"}),
        ("sensor.glucosa_pronostico_15_min", d.get("pronostico_15"), med("mg/dL", "mdi:crystal-ball", "Glucosa pronostico 15 min")),
        ("sensor.glucosa_pronostico_30_min", d.get("pronostico_30"), med("mg/dL", "mdi:crystal-ball", "Glucosa pronostico 30 min")),
        ("sensor.glucosa_pronostico_60_min", d.get("pronostico_60"),
         med("mg/dL", "mdi:crystal-ball", "Glucosa pronostico 60 min",
             s_futuro=d.get("s_futuro"), pronostico_60_s0=d.get("pronostico_60_s0"))),
        ("sensor.glucosa_pronostico_2_h", d.get("pronostico_120"),
         med("mg/dL", "mdi:crystal-ball", "Glucosa pronostico 2 h", pronostico_120_s0=d.get("pronostico_120_s0"))),
        ("sensor.glucosa_tir_24h", d.get("tir_24h"),
         med("%", "mdi:bullseye-arrow", "Tiempo en rango 24 h", tbr=d.get("tbr_24h"), tar=d.get("tar_24h"),
             media=d.get("media_24h"), cv=d.get("cv_24h"))),
        ("sensor.glucosa_tir_hoy", d.get("tir_hoy"),
         med("%", "mdi:bullseye-arrow", "Tiempo en rango hoy", tbr=d.get("tbr_hoy"), tar=d.get("tar_hoy"))),
        ("sensor.glucosa_tir_7_dias", d.get("tir_7d"),
         med("%", "mdi:bullseye-arrow", "Tiempo en rango 7 dias", tbr=d.get("tbr_7d"), tar=d.get("tar_7d"),
             media=d.get("media_7d"), cv=d.get("cv_7d"))),
        ("sensor.glucosa_tiempo_bajo_24h", d.get("tbr_24h"), med("%", "mdi:arrow-down-bold", "Tiempo bajo 70 (24 h)")),
        ("sensor.glucosa_tiempo_alto_24h", d.get("tar_24h"), med("%", "mdi:arrow-up-bold", "Tiempo sobre 180 (24 h)")),
        ("sensor.pasos_hoy", d.get("pasos_hoy"),
         {"unit_of_measurement": "pasos", "state_class": "total_increasing", "icon": "mdi:walk",
          "friendly_name": "Pasos hoy"}),
        ("sensor.ultima_caminata", uc.get("distancia_km", 0),
         {"unit_of_measurement": "km", "icon": "mdi:map-marker-path", "friendly_name": "Ultima caminata",
          **{k: uc.get(k) for k in ("id", "inicio", "minutos", "kmh", "pasos", "kcal", "dg_durante", "estado")}}),
        ("binary_sensor.caminata_en_curso", "on" if d.get("caminata_en_curso") else "off",
         {"icon": "mdi:walk", "friendly_name": "Caminata en curso"}),
        ("binary_sensor.durmiendo_horario", "on" if d.get("dormido") else "off",
         {"icon": "mdi:sleep", "friendly_name": "Durmiendo (horario)"}),
    ]
    return [(e, "unknown" if v is None else v, a) for e, v, a in out]


def publicar(c, entidad, estado, atributos):
    req = urllib.request.Request(c["url"].rstrip("/") + "/api/states/" + entidad, method="POST",
                                 data=json.dumps({"state": estado, "attributes": atributos}).encode(),
                                 headers={"Authorization": "Bearer " + c["token"],
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.status


def main():
    c = cfg()
    print(f"Enviando a Home Assistant ({c['url']}) cada {INTERVALO} s. Cerrar la ventana para detener.")
    while True:
        try:
            d = leer_local()
            ok = sum(publicar(c, *e) in (200, 201) for e in entidades(d))
            print(f"[{datetime.now():%H:%M}] glucosa {d.get('glucosa')} mg/dL ({d.get('tendencia_texto')}), "
                  f"+30' {d.get('pronostico_30')}  -> {ok} entidades actualizadas")
        except urllib.error.HTTPError as e:
            print(f"[{datetime.now():%H:%M}] Home Assistant respondio {e.code}"
                  + (" (token invalido o vencido)" if e.code == 401 else ""))
        except Exception as e:
            print(f"[{datetime.now():%H:%M}] sin conexion: {e}")
        time.sleep(INTERVALO)


if __name__ == "__main__":
    main()
