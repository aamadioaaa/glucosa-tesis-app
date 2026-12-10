"""
Captura continua de glucosa (valor oficial Abbott) via LibreLinkUp.

Antes de usar: completar libreup_config.json con el mail y la contrasena
de la cuenta de LibreLinkUp (la "seguidora"), no la de LibreLink.

Salidas (en esta carpeta):
  linkup_actual.csv  -> un valor por minuto (lectura actual)
  linkup_grafico.csv -> historial de 15 min que trae la API (12 h aprox.)
"""
import csv, hashlib, json, os, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone

AQUI = os.path.dirname(os.path.abspath(__file__))
_R_CFG = os.path.join(AQUI, "libreup_config.json")
if not os.path.isfile(_R_CFG):
    raise SystemExit("Falta libreup_config.json: copia libreup_config.ejemplo.json con ese nombre y "
                     "completa el mail y la contrasena de la cuenta SEGUIDORA de LibreLinkUp.")
CFG = json.load(open(_R_CFG, encoding="utf-8"))
VERSION = CFG.get("version_app", "4.16.0")
INTERVALO = int(CFG.get("intervalo_segundos", 60))
BASE = (f"https://api-{CFG['region']}.libreview.io" if CFG.get("region") else "https://api.libreview.io")

HEAD = {"product": "llu.android", "version": VERSION,
        "Content-Type": "application/json", "Accept": "application/json",
        "User-Agent": "Mozilla/5.0", "cache-control": "no-cache"}


def pedir(url, data=None, extra=None):
    h = dict(HEAD); h.update(extra or {})
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=h,
                                 method="POST" if body else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode()[:300]}")


def login():
    global BASE
    r = pedir(BASE + "/llu/auth/login",
              {"email": CFG["email"], "password": CFG["password"]})
    d = r.get("data", {})
    if d.get("redirect"):
        BASE = f"https://api-{d['region']}.libreview.io"
        print("Region:", d["region"])
        r = pedir(BASE + "/llu/auth/login",
                  {"email": CFG["email"], "password": CFG["password"]})
        d = r.get("data", {})
    if r.get("status") != 0 or "authTicket" not in d:
        sys.exit("Login fallido. Respuesta: " + json.dumps(r)[:500] +
                 "\nSi habla de version minima, subi 'version_app' en el config."
                 "\nSi pide aceptar terminos, abri LibreLinkUp en el celular y aceptalos.")
    tok = d["authTicket"]["token"]
    acc = hashlib.sha256(d["user"]["id"].encode()).hexdigest()
    return {"Authorization": "Bearer " + tok, "Account-Id": acc}


def fecha(s):  # "12/6/2026 4:42:00 PM" (FactoryTimestamp = UTC)
    return datetime.strptime(s, "%m/%d/%Y %I:%M:%S %p").replace(tzinfo=timezone.utc)


def agregar(ruta, campos, filas, clave, vistos):
    nuevo = not os.path.isfile(ruta)
    filas = [f for f in filas if f[clave] not in vistos]
    if not filas:
        return 0
    with open(ruta, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=campos)
        if nuevo: w.writeheader()
        w.writerows(filas)
    vistos.update(f[clave] for f in filas)
    return len(filas)


def cargar_vistos(ruta, clave):
    if not os.path.isfile(ruta): return set()
    with open(ruta, encoding="utf-8") as fh:
        return {r[clave] for r in csv.DictReader(fh)}


CAMPOS = ["utc", "hora_local", "min_sensor", "mg_dl", "tendencia",
          "sensor_sn", "tipo"]


def fila(m, inicio, sn, tipo):
    t = fecha(m["FactoryTimestamp"])
    return {"utc": t.isoformat(), "hora_local": m["Timestamp"],
            "min_sensor": int((t.timestamp() - inicio) // 60) if inicio else "",
            "mg_dl": m.get("ValueInMgPerDl"), "tendencia": m.get("TrendArrow", ""),
            "sensor_sn": sn, "tipo": tipo}


def conectar():
    """Login + conexiones. Si no hay internet (o LibreLinkUp no responde) reintenta sin cerrarse:
    30 s, 1, 2, 4 min... hasta 10 min entre intentos."""
    espera = 30
    while True:
        try:
            aut = login()
            return aut, pedir(BASE + "/llu/connections", extra=aut)["data"]
        except SystemExit:
            raise                                   # error de configuracion: no tiene sentido reintentar
        except Exception as e:
            print(f"[{datetime.now():%H:%M:%S}] sin conexion con LibreLinkUp ({e}); reintento en {espera} s", flush=True)
            time.sleep(espera)
            espera = min(espera * 2, 600)


def main():
    aut, conns = conectar()
    if not conns:
        sys.exit("La cuenta no tiene conexiones. Acepta la invitacion en LibreLinkUp.")
    pid = conns[0]["patientId"]
    print("Paciente:", conns[0].get("firstName", ""), conns[0].get("lastName", ""))
    r_act = os.path.join(AQUI, "linkup_actual.csv")
    r_gra = os.path.join(AQUI, "linkup_grafico.csv")
    v_act, v_gra = cargar_vistos(r_act, "utc"), cargar_vistos(r_gra, "utc")
    while True:
        try:
            g = pedir(f"{BASE}/llu/connections/{pid}/graph", extra=aut)["data"]
            sens = (g.get("activeSensors") or [{}])[0].get("sensor", {})
            inicio, sn = sens.get("a"), sens.get("sn", "")
            m = g["connection"]["glucoseMeasurement"]
            n1 = agregar(r_act, CAMPOS, [fila(m, inicio, sn, "actual")], "utc", v_act)
            n2 = agregar(r_gra, CAMPOS,
                         [fila(x, inicio, sn, "historial") for x in g.get("graphData", [])],
                         "utc", v_gra)
            if n1:
                print(f"{m['Timestamp']}  {m['ValueInMgPerDl']} mg/dL  "
                      f"min_sensor={fila(m, inicio, sn, '')['min_sensor']}  (+{n2} hist)")
        except Exception as e:
            print(f"[{datetime.now():%H:%M:%S}] error: {e}; reintento login", flush=True)
            try:
                aut = login()
            except SystemExit as se:
                print(se)
            except Exception as e2:                 # sin internet: seguir intentando en el proximo ciclo
                print(f"[{datetime.now():%H:%M:%S}] login fallo ({e2}); sigo intentando", flush=True)
        time.sleep(INTERVALO)


if __name__ == "__main__":
    main()
