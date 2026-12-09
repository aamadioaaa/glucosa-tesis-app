"""Reinicio automatico de un servidor cuando cambia su codigo.

vigilar(archivos) arranca un hilo que revisa cada 30 s la fecha de modificacion de esos archivos;
si alguno cambia, termina el proceso (codigo 0) y sistema.py lo vuelve a levantar a los 30 s
con la version nueva. Asi no hace falta reiniciar todo a mano despues de cada cambio."""
import os, threading, time

MARCA = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".recargando")


def fue_recarga(max_s=300):
    """True si este arranque viene de un reinicio automatico reciente (p. ej. para no abrir otra pestana)."""
    try:
        t = float(open(MARCA).read())
        os.remove(MARCA)
        return time.time() - t < max_s
    except (OSError, ValueError):
        return False


def vigilar(*archivos, cada=30):
    rutas = [os.path.abspath(a) for a in archivos]
    fechas = {r: os.path.getmtime(r) for r in rutas if os.path.isfile(r)}

    def bucle():
        while True:
            time.sleep(cada)
            for r, f in fechas.items():
                try:
                    if os.path.getmtime(r) != f:
                        print(f"cambio {os.path.basename(r)}: me reinicio para usar la version nueva", flush=True)
                        open(MARCA, "w").write(str(time.time()))
                        os._exit(0)
                except OSError:
                    pass

    threading.Thread(target=bucle, daemon=True).start()
