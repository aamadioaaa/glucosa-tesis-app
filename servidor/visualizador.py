"""
Visualizador en tiempo real de G(t) y S(t).
Lee los CSV que generan capturar_linkup.py y s_tiempo_real.py y los muestra
en el navegador (http://127.0.0.1:8765). Solo escucha en esta PC.
"""
from datetime import datetime, timedelta
import csv, json, os, webbrowser, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

AQUI = os.path.dirname(os.path.abspath(__file__))
PUERTO = 8765


def leer(nombre):
    ruta = os.path.join(AQUI, nombre)
    if not os.path.isfile(ruta):
        return []
    with open(ruta, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def datos():
    act = [{"t": r["utc"], "g": num(r["mg_dl"]), "tr": r.get("tendencia", ""),
            "ms": r.get("min_sensor", ""), "sn": r.get("sensor_sn", "")}
           for r in leer("linkup_actual.csv")]
    his = [{"t": r["utc"], "g": num(r["mg_dl"])} for r in leer("linkup_grafico.csv")]
    s = [{"t": r["utc"], "g": num(r["glucosa_mg_dl"]), "s": num(r["S"]),
          "v": num(r["v_acond"]), "e": num(r["E_norm"]), "p": r["estado"] == "provisional"}
         for r in leer("s_actual.csv")]
    cons = [{"t": r["utc"], "s": num(r["S"])} for r in leer("s_consolidado.csv")]
    ev = [{"tipo": r["tipo"], "a": r["inicio_utc"], "b": r["fin_utc"], "cat": r["categoria"],
           "q": num(r["Q"]), "dg": num(r["delta_g_max"]), "ig": num(r["I_G"]),
           "is": num(r["I_S"]), "w": num(r["W_max"]), "estado": r["estado"]}
          for r in leer("eventos_actual.csv")]
    mod = [{"t": r["utc"], "g": num(r["g_sim"]), "lo": num(r["p10"]), "hi": num(r["p90"])}
           for r in leer("langevin_actual.csv")]
    par = [{k: (num(v) if k not in ("calculado_en", "ultimo_utc", "estado") else v)
            for k, v in r.items()} for r in leer("langevin_parametros.csv")]
    l1 = leer("langevin1_actual.csv")
    mod1 = [{"t": r["utc"], "g": num(r["g_sim"])} for r in l1]
    s1 = [{"t": r["utc"], "s": num(r.get("S"))} for r in l1]
    pro = [{"t": r["utc"], "g": num(r["p50"]), "lo": num(r["p10"]), "hi": num(r["p90"]),
            "g0": num(r.get("p50_s0")), "fuente": r.get("s_futuro", "cero"),
            "s": num(r.get("s_usado"))}
           for r in leer("langevin1_pronostico.csv")]
    par1 = leer("langevin1_parametros.csv")
    par1 = {k: (v if k == "calculado_en" else num(v)) for k, v in par1[-1].items()} if par1 else None
    sred = [{"t": r["utc"], "s": num(r["s_hat"]), "lo": num(r["lo"]), "hi": num(r["hi"]), "tipo": r["tipo"]}
            for r in leer("s_red.csv")]
    ejs = []
    for r in leer("ejercicios.csv"):
        try:
            a_ = datetime.fromisoformat(r["inicio_utc"].replace("Z", "+00:00"))
            ejs.append({"a": a_.isoformat(), "b": (a_ + timedelta(minutes=float(r["minutos"]))).isoformat(),
                        "act": r.get("actividad", ""), "kcal": num(r.get("kcal"))})
        except (KeyError, ValueError):
            pass
    try:
        import metricas
        tir = metricas.resumen()
    except Exception:
        tir = {}
    return {"tir": tir, "ejercicios": ejs, "s1": s1, "s_red": sred, "modelo1": mod1, "pronostico": pro, "parametros1": par1,
            "actual": act, "historial": his, "s": s, "consolidado": cons, "eventos": ev,
            "modelo": mod, "parametros": par,
            "comidas": [{"t": r["hora_comida_utc"], "d": r["descripcion"], "hc": num(r["carbohidratos_g"]),
                         "p": num(r["proteinas_g"]), "g": num(r["grasas_g"])} for r in leer("comidas.csv")]}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/datos"):
            cuerpo = json.dumps(datos()).encode()
            tipo = "application/json"
        else:
            cuerpo = open(os.path.join(AQUI, "visualizador.html"), "rb").read()
            tipo = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PUERTO), H)
    url = f"http://127.0.0.1:{PUERTO}"
    print("Visualizador en", url, "(cerrar esta ventana para detenerlo)")
    threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    srv.serve_forever()
