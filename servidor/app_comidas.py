"""
App de celular para registrar comidas (foto + macronutrientes).

Corre en la PC y se abre desde el celular conectado al MISMO wifi:
    http://<IP-de-la-PC>:8766      (la direccion exacta se muestra al iniciar)

Guarda:
    comidas.csv          una fila por comida (hora, macros, descripcion, foto, fuente)
    comidas_fotos/       las fotos (achicadas a 1280 px en el celular)

Estimacion desde la foto (opcional, configurable en app_config.json):
    "nutriconsistnet" -> modelo local (modelos/nutriconsistnet_v2.pt), gratis (por defecto)
    "claude"          -> API de Anthropic con vision (necesita tu clave de API)
    ""                -> sin estimacion automatica: cargas los valores a mano
"""
import base64, csv, json, os, socket, threading, time, traceback, urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

AQUI = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(AQUI, "app")
FOTOS = os.path.join(AQUI, "comidas_fotos")
R_COMIDAS = os.path.join(AQUI, "comidas.csv")
R_CFG = os.path.join(AQUI, "app_config.json")
PUERTO = 8766
CAMPOS = ["id", "hora_comida_utc", "registrada_utc", "descripcion", "carbohidratos_g",
          "proteinas_g", "grasas_g", "fibra_g", "calorias_kcal", "porcion", "foto",
          "fuente", "estimacion_original", "notas", "prediccion"]
import actividad, aprendizaje, caminatas, metricas, nfc_libre, nutri_texto, visualizador
os.makedirs(FOTOS, exist_ok=True)


def cfg():
    if not os.path.isfile(R_CFG):
        json.dump({"estimador": "nutriconsistnet", "anthropic_api_key": "", "modelo": "claude-sonnet-5-5"},
                  open(R_CFG, "w", encoding="utf-8"), indent=2)
    return json.load(open(R_CFG, encoding="utf-8"))


PROMPT = (
    "Sos un nutricionista. Analizá la foto de la comida y estimá su contenido nutricional "
    "para la porción visible completa. Respondé SOLO con un JSON con estas claves: "
    '{"descripcion": str (en español, platos e ingredientes con cantidades aproximadas en g o ml), '
    '"carbohidratos_g": num, "proteinas_g": num, "grasas_g": num, "fibra_g": num, '
    '"calorias_kcal": num, "confianza": "alta"|"media"|"baja", '
    '"supuestos": str (qué no se ve y asumiste: aceite, salsas, azúcar en bebidas)}')


def estimar_claude(jpeg_bytes, c):
    cuerpo = {"model": c.get("modelo", "claude-sonnet-5-5"), "max_tokens": 800,
              "messages": [{"role": "user", "content": [
                  {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                               "data": base64.b64encode(jpeg_bytes).decode()}},
                  {"type": "text", "text": PROMPT}]}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages",
                                 data=json.dumps(cuerpo).encode(), method="POST",
                                 headers={"x-api-key": c["anthropic_api_key"],
                                          "anthropic-version": "2023-06-01",
                                          "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        texto = json.loads(r.read().decode())["content"][0]["text"]
    texto = texto[texto.find("{"): texto.rfind("}") + 1]
    return json.loads(texto)


def estimar_nutri(jpeg_bytes):
    import io
    from PIL import Image
    import nutri_modelo
    r = nutri_modelo.estimar(Image.open(io.BytesIO(jpeg_bytes)))
    return {"descripcion": "", "confianza": "media",
            "supuestos": f"Modelo NutriConsistNet (Nutrition5k): masa estimada {r['masa_g']:.0f} g. "
                         "Funciona mejor con foto desde arriba y el plato llenando la imagen; "
                         "no ve aceite ni bebidas. Error tipico ~20-25 %.", **r}


TEXTO_PROMPT = ("Sos un nutricionista. Estimá el contenido nutricional de esta comida descripta "
                "por el usuario (Argentina, porciones típicas si no se indican). ")


def estimar_texto(texto):
    c = cfg()
    if c.get("estimador") == "claude" and c.get("anthropic_api_key"):
        cuerpo = {"model": c.get("modelo", "claude-sonnet-5-5"), "max_tokens": 800,
                  "messages": [{"role": "user", "content": TEXTO_PROMPT + "Comida: " + texto + "\n" +
                                "Respondé" + PROMPT.split("Respondé", 1)[1]}]}
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(cuerpo).encode(),
                                     method="POST", headers={"x-api-key": c["anthropic_api_key"],
                                                             "anthropic-version": "2023-06-01",
                                                             "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            t = json.loads(r.read().decode())["content"][0]["text"]
        return {"fuente": "claude", **json.loads(t[t.find("{"): t.rfind("}") + 1])}
    return {"fuente": "tabla", **nutri_texto.estimar(texto)}


def estimar(jpeg_bytes):
    c = cfg()
    est = c.get("estimador", "nutriconsistnet")
    if est == "claude" and c.get("anthropic_api_key"):
        return {"fuente": "claude", **estimar_claude(jpeg_bytes, c)}
    if est == "nutriconsistnet":
        return {"fuente": "nutriconsistnet", **estimar_nutri(jpeg_bytes)}
    return {"fuente": "manual"}


def leer_csv(nombre):
    ruta = os.path.join(AQUI, nombre)
    if not os.path.isfile(ruta):
        return []
    with open(ruta, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def url_tailscale():
    """Dirección de esta PC en Tailscale (100.64.0.0/10), o None."""
    try:
        ips = {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        ips = set()
    ts = sorted(i for i in ips if i.startswith("100.") and 64 <= int(i.split(".")[1]) <= 127)
    return f"http://{ts[0]}:{PUERTO}" if ts else None


def estado():
    act = leer_csv("linkup_actual.csv")
    s = [r for r in leer_csv("s_actual.csv") if r.get("estado") == "consolidado"]
    ev = leer_csv("eventos_actual.csv")
    u = act[-1] if act else {}
    return {"glucosa": u.get("mg_dl"), "tendencia": u.get("tendencia"), "hora": u.get("utc"),
            "S": s[-1]["S"] if s else None,
            "ultimas": [{"t": r["utc"], "g": r["mg_dl"]} for r in act[-120:]],
            "eventos": ev[-5:], "comidas": leer_csv("comidas.csv")[-10:][::-1],
            "tailscale": url_tailscale()}


def datos_completos(horas=24):
    d = visualizador.datos()
    desde = time.time() - horas * 3600
    for k in ("actual", "historial", "s", "modelo", "modelo1", "s1"):
        d[k] = [r for r in d[k] if aprendizaje._t(r["t"]).timestamp() >= desde]
    d["parametros"] = d.get("parametros", [])[-3:]    # el celular usa solo la ultima calibracion
    d["aprendizaje"] = aprendizaje.estado()
    try:
        import evaluacion
        d["evaluacion"] = evaluacion.resumen()
    except Exception:
        d["evaluacion"] = {}
    try:
        import aprendizaje_ejercicio
        d["aprendizaje_ejercicio"] = aprendizaje_ejercicio.resumen()
    except Exception:
        d["aprendizaje_ejercicio"] = {}
    try:
        d["tir"] = metricas.resumen()
    except Exception:
        d["tir"] = {}
    d["actividad"] = {**actividad.resumen_hoy(), "pasos_por_hora": actividad.pasos_por_hora(horas)}
    eps = {r["id"]: r for r in leer_csv("episodios.csv")}
    ahora = time.time()
    lista = []
    for c in leer_csv("comidas.csv")[::-1][:40]:
        t0 = aprendizaje._t(c["hora_comida_utc"]).timestamp() if c.get("hora_comida_utc") else ahora
        e = eps.get(c["id"])
        item = {"id": c["id"], "t": c["hora_comida_utc"], "descripcion": c.get("descripcion", ""),
                "fibra": c.get("fibra_g", ""), "kcal": c.get("calorias_kcal", ""),
                "foto": c.get("foto", ""), "hc": c.get("carbohidratos_g", ""), "p": c.get("proteinas_g", ""),
                "g": c.get("grasas_g", ""),
                "falta_min": max(0, round((t0 + aprendizaje.VENTANA_MIN * 60 - ahora) / 60)),
                "estado": (e["estado"] if e else "esperando"),
                "real_dg": [float(e[f"dg_{int(t)}"]) for t in aprendizaje.T] if e and e["estado"] == "ok" else None,
                "g0": float(e["g0"]) if e else None}
        if e and "contexto" in e:
            item["contexto"], item["escenario"] = e.get("contexto", ""), e.get("escenario", "")
        else:                          # todavia en curso: lo que ya se mezclo hasta ahora
            try:
                ctx = aprendizaje.contexto(t0, aprendizaje.otras_comidas(t0, c["id"], hasta=ahora))
            except Exception:
                ctx = []
            item["contexto"], item["escenario"] = " | ".join(ctx), ("mezclada" if ctx else "sola")
        try:
            item["prediccion"] = json.loads(c["prediccion"]) if c.get("prediccion") else None
        except ValueError:
            item["prediccion"] = None
        lista.append(item)
    d["mis_comidas"] = lista
    return d


FLECHA_TXT = {"1": "bajando rapido", "2": "bajando", "3": "estable", "4": "subiendo", "5": "subiendo rapido"}


def tir_ha():
    try:
        r = metricas.resumen()
    except Exception:
        return {}
    out = {}
    for per in ("hoy", "24h", "7d"):
        m = r.get(per)
        if m:
            out.update({f"tir_{per}": m["TIR"], f"tbr_{per}": m["TBR"], f"tar_{per}": m["TAR"],
                        f"media_{per}": m["media"], f"cv_{per}": m["cv"]})
    return out


def para_home_assistant():
    """Estado plano para el sensor REST de Home Assistant (un solo pedido por minuto)."""
    act = leer_csv("linkup_actual.csv")
    u = act[-1] if act else {}
    l1 = leer_csv("langevin1_actual.csv")
    pro = leer_csv("langevin1_pronostico.csv")
    num = lambda v: round(float(v), 3) if v not in (None, "") else None
    def pron(k, col="p50"):
        return round(float(pro[k - 1][col]), 0) if len(pro) >= k and pro[k - 1].get(col) not in (None, "") else None
    t = aprendizaje._t(u["utc"]).timestamp() if u.get("utc") else None
    res = actividad.resumen_hoy()
    cam = caminatas.lista(1)
    viva = caminatas.en_curso()
    return {
        "glucosa": num(u.get("mg_dl")), "tendencia": u.get("tendencia"),
        "tendencia_texto": FLECHA_TXT.get(str(u.get("tendencia")), ""),
        "hora_utc": u.get("utc"), "minutos_desde_lectura": round((time.time() - t) / 60, 1) if t else None,
        "sensor": u.get("sensor_sn"),
        "S_1min": num(l1[-1].get("S")) if l1 else None,
        "pronostico_15": pron(15), "pronostico_30": pron(30), "pronostico_60": pron(60),
        "pronostico_60_s0": pron(60, "p50_s0"),
        "pronostico_120": pron(120), "pronostico_120_s0": pron(120, "p50_s0"),
        "s_futuro": pro[0].get("s_futuro") if pro else None,
        "pasos_hoy": res.get("pasos_hoy"), "dormido": res.get("dormido_ahora"),
        **tir_ha(),
        "caminata_en_curso": viva is not None,
        "caminata_actual": viva,
        "ultima_caminata": cam[0] if cam else None,
    }


def ciclo_aprendizaje():
    while True:
        try:
            est, nuevos = aprendizaje.actualizar()
            if nuevos:
                print(f"[{datetime.now():%H:%M}] aprendizaje: +{len(nuevos)} comida(s); "
                      f"{est['n_episodios']} episodios, modo {est['modo']}, "
                      f"RMSE a priori {est.get('rmse_a_priori')} -> validacion {est.get('rmse_loo')}")
        except Exception:
            traceback.print_exc()
        time.sleep(300)


def guardar_comida(d):
    nuevo = not os.path.isfile(R_COMIDAS)
    fila = {k: d.get(k, "") for k in CAMPOS}
    fila["id"] = fila["id"] or datetime.now().strftime("%Y%m%d%H%M%S")
    fila["registrada_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with open(R_COMIDAS, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        if nuevo:
            w.writeheader()
        w.writerow(fila)
    return fila


def comidas_frecuentes(n=12):
    """Comidas ya registradas para repetir: una por descripcion (los valores de la ultima vez,
    tal como se comieron), ordenadas por cuantas veces se repitio y por la mas reciente."""
    grupos = {}
    for f in leer_csv("comidas.csv"):
        d = (f.get("descripcion") or "").strip()
        if not d:
            continue
        k = " ".join(d.lower().split())
        g = grupos.setdefault(k, {"veces": 0})
        g["veces"] += 1
        if f.get("hora_comida_utc", "") >= g.get("ultima_utc", ""):
            def num(c):
                try:
                    return round(float(f.get(c) or ""), 1)
                except ValueError:
                    return None
            g.update(descripcion=d, ultima_utc=f.get("hora_comida_utc", ""),
                     carbohidratos_g=num("carbohidratos_g"), proteinas_g=num("proteinas_g"),
                     grasas_g=num("grasas_g"), fibra_g=num("fibra_g"), calorias_kcal=num("calorias_kcal"))
    orden = sorted(grupos.values(), key=lambda g: (g["veces"], g["ultima_utc"]), reverse=True)
    return {"comidas": orden[:n]}


EDITABLES = ["hora_comida_utc", "descripcion", "carbohidratos_g", "proteinas_g", "grasas_g", "fibra_g",
             "calorias_kcal", "porcion", "notas"]


def editar_comida(d):
    """Corrige una comida ya guardada (por id). Si cambian la hora o los macros y la comida ya
    se habia aprendido, se rehace su episodio y se reentrena; si solo cambia la descripcion,
    se actualiza el texto."""
    filas = leer_csv("comidas.csv")
    c = next((f for f in filas if f["id"] == str(d.get("id"))), None)
    if c is None:
        raise ValueError("no existe la comida " + str(d.get("id")))
    cambios = {k: str(d[k]) for k in EDITABLES if k in d and str(d[k]) != (c.get(k) or "")}
    if not cambios:
        return {"id": c["id"], "cambios": []}
    c.update(cambios)
    c["notas"] = ((c.get("notas") or "") + f" [editada {datetime.now():%d/%m %H:%M}]").strip()
    tmp = R_COMIDAS + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS, extrasaction="ignore")
        w.writeheader()
        w.writerows(filas)
    os.replace(tmp, R_COMIDAS)
    rehacer = any(k != "descripcion" and k != "notas" for k in cambios)
    eps = leer_csv("episodios.csv")
    campos_ep = list(eps[0].keys()) if eps else []
    if eps and any(e["id"] == c["id"] for e in eps):
        if rehacer:
            eps = [e for e in eps if e["id"] != c["id"]]          # se vuelve a armar con los datos nuevos
        else:
            for e in eps:
                if e["id"] == c["id"]:
                    e["descripcion"] = c["descripcion"]
        r = os.path.join(AQUI, "episodios.csv")
        with open(r + ".tmp", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=campos_ep)
            w.writeheader()
            w.writerows(eps)
        os.replace(r + ".tmp", r)
        if rehacer:
            threading.Thread(target=aprendizaje.actualizar, daemon=True).start()
    return {"id": c["id"], "cambios": list(cambios), "reaprende": rehacer}


TIPOS = {".html": "text/html; charset=utf-8", ".js": "application/javascript",
         ".json": "application/json", ".webmanifest": "application/manifest+json",
         ".png": "image/png", ".svg": "image/svg+xml", ".jpg": "image/jpeg"}


class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *a):
        print(f"[{datetime.now():%H:%M:%S}] {self.address_string()} {fmt % a}")

    def responder(self, cuerpo, tipo="application/json", codigo=200):
        if isinstance(cuerpo, (dict, list)):
            cuerpo = json.dumps(cuerpo, ensure_ascii=False, separators=(",", ":")).encode()
        comprimido = False
        if len(cuerpo) > 4096 and "gzip" in (self.headers.get("Accept-Encoding") or "") \
                and not tipo.startswith(("image/", "video/")):
            import gzip
            cuerpo, comprimido = gzip.compress(cuerpo, 6), True   # por datos moviles pesa ~6 veces menos
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        if comprimido:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        try:
            self._get()
        except Exception as e:
            traceback.print_exc()
            self.responder({"error": str(e)}, codigo=500)

    def _get(self):
        ruta = self.path.split("?")[0]
        if ruta == "/api/estado":
            return self.responder(estado())
        if ruta == "/api/perfil":
            return self.responder({"perfil": actividad.perfil(), "actividades": actividad.ACTIVIDADES,
                                   "dias": actividad.DIAS, **actividad.resumen_hoy()})
        if ruta == "/api/datos":
            q = dict(p.split("=", 1) for p in self.path.split("?", 1)[1].split("&") if "=" in p) \
                if "?" in self.path else {}
            return self.responder(datos_completos(float(q.get("horas", 24))))
        if ruta == "/api/ha":
            return self.responder(para_home_assistant())
        if ruta == "/api/comidas/frecuentes":
            return self.responder(comidas_frecuentes())
        if ruta == "/api/balanza":
            import balanza
            return self.responder({**balanza.resumen(), "historial": balanza.historial()})
        if ruta == "/api/caminatas":
            return self.responder(caminatas.lista())
        if ruta == "/api/caminata":
            q = dict(p.split("=", 1) for p in self.path.split("?", 1)[1].split("&") if "=" in p) \
                if "?" in self.path else {}
            r = caminatas.resumen(q.get("id", ""))
            return self.responder(r if r else {"error": "no existe"}, codigo=200 if r else 404)
        if ruta == "/api/pesas":
            import pesas
            return self.responder(pesas.estado())
        if ruta == "/api/pesas/sesion":
            import pesas
            q = dict(p.split("=", 1) for p in self.path.split("?", 1)[1].split("&") if "=" in p) \
                if "?" in self.path else {}
            r = pesas.resumen(q.get("id", ""))
            return self.responder(r if r else {"error": "no existe"}, codigo=200 if r else 404)
        if ruta == "/pesas":
            return self.responder(open(os.path.join(APP, "pesas.html"), "rb").read(), TIPOS[".html"])
        if ruta in ("/caminatas", "/caminata"):
            return self.responder(open(os.path.join(APP, "caminatas.html"), "rb").read(), TIPOS[".html"])
        if ruta.startswith("/fotos/"):
            p = os.path.join(FOTOS, os.path.basename(ruta))
            if os.path.isfile(p):
                return self.responder(open(p, "rb").read(), "image/jpeg")
            return self.responder({"error": "no existe"}, codigo=404)
        nombre = "index.html" if ruta in ("/", "") else os.path.basename(ruta)
        p = os.path.join(APP, nombre)
        if not os.path.isfile(p):
            return self.responder({"error": "no existe"}, codigo=404)
        self.responder(open(p, "rb").read(), TIPOS.get(os.path.splitext(p)[1], "application/octet-stream"))

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0))
        if largo > 15_000_000:
            return self.responder({"error": "archivo muy grande"}, codigo=413)
        datos = json.loads(self.rfile.read(largo).decode() or "{}")
        try:
            if self.path == "/api/foto":
                jpeg = base64.b64decode(datos["imagen"].split(",")[-1])
                nombre = datetime.now().strftime("%Y%m%d_%H%M%S") + ".jpg"
                open(os.path.join(FOTOS, nombre), "wb").write(jpeg)
                est = estimar(jpeg)
                return self.responder({"foto": nombre, **est})
            if self.path == "/api/comida/editar":
                return self.responder(editar_comida(datos))
            if self.path == "/api/comida":
                return self.responder(guardar_comida(datos))
            if self.path == "/api/perfil":
                return self.responder(actividad.guardar_perfil(datos))
            if self.path == "/api/ejercicio":
                return self.responder(actividad.registrar_ejercicio(datos))
            if self.path == "/api/pesas":
                import pesas
                return self.responder(pesas.accion(datos))
            if self.path == "/api/caminata":
                return self.responder(caminatas.guardar(datos))
            if self.path == "/api/nfc":
                return self.responder(nfc_libre.procesar(datos))
            if self.path == "/api/balanza":
                import balanza
                n = sum(balanza.guardar_registro(r) for r in datos.get("mediciones", []))
                return self.responder({"guardados": n, **balanza.resumen(), "historial": balanza.historial()})
            if self.path == "/api/pasos":
                return self.responder({"guardados": actividad.registrar_pasos(datos.get("muestras", []))})
            if self.path == "/api/texto":
                return self.responder(estimar_texto(datos.get("texto", "")))
            if self.path == "/api/predecir_ejercicio":
                import aprendizaje_ejercicio
                t0 = aprendizaje._t(datos["hora_utc"]).timestamp() if datos.get("hora_utc") else None
                return self.responder(aprendizaje_ejercicio.predecir(datos, t0))
            if self.path == "/api/predecir":
                t0 = aprendizaje._t(datos["hora_comida_utc"]).timestamp() if datos.get("hora_comida_utc") else None
                return self.responder(aprendizaje.predecir(datos, t0))
        except Exception as e:
            return self.responder({"error": str(e)}, codigo=500)
        self.responder({"error": "ruta desconocida"}, codigo=404)


def ip_local():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


if __name__ == "__main__":
    import recarga
    recarga.vigilar(__file__, os.path.join(AQUI, "visualizador.py"), os.path.join(AQUI, "pesas.py"), os.path.join(AQUI, "balanza.py"), os.path.join(AQUI, "aprendizaje.py"), os.path.join(AQUI, "aprendizaje_ejercicio.py"))
    c = cfg()
    print("Estimador de fotos:", c.get("estimador") or "manual (sin estimacion automatica)")
    print(f"\n  En casa (mismo wifi):  http://{ip_local()}:{PUERTO}")
    ts = url_tailscale()
    if ts:
        print(f"  Fuera de casa (Tailscale):  {ts}")
    else:
        print("  Fuera de casa: instala Tailscale en la PC y en el celular (ver COMO_CONECTAR_AFUERA.txt)")
    print()
    print("Si Windows pregunta por el firewall, permiti el acceso en redes PRIVADAS.")
    os.makedirs(os.path.join(AQUI, "modelos"), exist_ok=True)
    threading.Thread(target=ciclo_aprendizaje, daemon=True).start()
    try:  # aviso si otro programa ya ocupa el puerto (en Windows pueden compartirlo y se mezclan)
        with socket.create_connection(("127.0.0.1", PUERTO), timeout=1):
            print(f"ATENCION: otro programa ya usa el puerto {PUERTO} en esta PC. "
                  f"Las pedidas locales (Home Assistant) pueden llegarle a ese programa.")
    except OSError:
        pass
    ThreadingHTTPServer(("0.0.0.0", PUERTO), H).serve_forever()
