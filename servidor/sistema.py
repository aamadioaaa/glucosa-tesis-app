"""
Arranca todo el sistema en UNA sola ventana.

Cada parte corre como proceso hijo en la misma consola (no abre ventanas nuevas). Lo que
imprime cada una aparece aca con su nombre adelante y queda guardado en logs/<parte>.log.
Si una parte se cae, se reinicia sola a los 30 s. Cerrando esta ventana (o Ctrl+C) se
detiene todo.

    python sistema.py            todo
    python sistema.py --silencio solo avisos, errores y reinicios (sin las lineas de cada minuto)
"""
import os, subprocess, sys, threading, time
from datetime import datetime

AQUI = os.path.dirname(os.path.abspath(__file__))
LOGS = os.path.join(AQUI, "logs")
os.makedirs(LOGS, exist_ok=True)

#        nombre corto      script                     espera antes de arrancar (s)
PARTES = [("LinkUp",       "capturar_linkup.py",       0),
          ("S(t)",         "s_tiempo_real.py",        20),
          ("Langevin15",   "langevin_tiempo_real.py", 10),
          ("Langevin1",    "langevin_1min.py",         0),
          ("Red S",        "red_S.py",                 0),
          ("Servidor",     "app_comidas.py",           0),
          ("Visualizador", "visualizador.py",          0),
          ("Noche",        "noche.py",                30),
          ("Pulsera",      "pulsera_receptor.py",      0)]
if os.path.isfile(os.path.join(AQUI, "ha_config.json")):
    PARTES.append(("HomeAssist", "enviar_home_assistant.py", 15))

SILENCIO = "--silencio" in sys.argv
CLAVES = ("error", "Error", "Traceback", "Exception", "falla", "sin conexion", "No pude", "401", "429")
COLORES = ["\033[96m", "\033[92m", "\033[93m", "\033[95m", "\033[94m", "\033[91m", "\033[97m", "\033[36m"]
FIN = "\033[0m"
corriendo = {}
parar = threading.Event()
cerrojo = threading.Lock()
if os.name == "nt":
    os.system("")                           # habilita colores ANSI en la consola de Windows


def escribir(nombre, color, linea):
    t = datetime.now().strftime("%H:%M:%S")
    with cerrojo:
        print(f"{color}{nombre:>12}{FIN} {linea}", flush=True)
    log = os.path.join(LOGS, nombre.replace(" ", "_").replace("(", "").replace(")", "") + ".log")
    try:
        if os.path.isfile(log) and os.path.getsize(log) > 5_000_000:
            os.replace(log, log + ".1")
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{t} {linea}\n")
    except OSError:
        pass


def leer(nombre, color, proc):
    for linea in iter(proc.stdout.readline, ""):
        linea = linea.rstrip()
        if not linea:
            continue
        if SILENCIO and not any(k in linea for k in CLAVES):
            log = os.path.join(LOGS, nombre.replace(" ", "_").replace("(", "").replace(")", "") + ".log")
            try:
                with open(log, "a", encoding="utf-8") as f:
                    f.write(f"{datetime.now():%H:%M:%S} {linea}\n")
            except OSError:
                pass
            continue
        escribir(nombre, color, linea)


def vigilar(nombre, script, color):
    reinicios = []
    while not parar.is_set():
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        proc = subprocess.Popen([sys.executable, "-u", script], cwd=AQUI, env=env, text=True,
                                encoding="utf-8", errors="replace",
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        corriendo[nombre] = proc
        escribir(nombre, color, f"iniciado (pid {proc.pid})")
        leer(nombre, color, proc)
        codigo = proc.wait()
        if parar.is_set():
            break
        ahora = time.time()
        reinicios = [r for r in reinicios if ahora - r < 3600] + [ahora]
        if len(reinicios) > 6:
            # antes quedaba detenido para siempre; ahora descansa 15 min y vuelve a intentar
            escribir(nombre, color, f"se cayo {len(reinicios)} veces en 1 h: pausa de 15 min y reintento (ver logs/{nombre}.log)")
            reinicios = []
            parar.wait(900)
            continue
        escribir(nombre, color, f"termino (codigo {codigo}); reinicio en 30 s")
        parar.wait(30)


def main():
    os.system("title Glucosa S(t) - sistema" if os.name == "nt" else "")
    print("Glucosa S(t): todo el sistema en esta ventana. Cerrala o apreta Ctrl+C para detener.\n"
          f"Registros de cada parte en {LOGS}\n", flush=True)
    hilos = []
    for i, (nombre, script, espera) in enumerate(PARTES):
        if espera:
            time.sleep(espera)
        h = threading.Thread(target=vigilar, args=(nombre, script, COLORES[i % len(COLORES)]), daemon=True)
        h.start()
        hilos.append(h)
    try:
        while any(h.is_alive() for h in hilos):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        parar.set()
        for p in corriendo.values():
            if p.poll() is None:
                p.terminate()
        print("Sistema detenido.")


if __name__ == "__main__":
    main()
