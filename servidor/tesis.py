"""Ubica el repositorio de la tesis (paquete `glucosa`: forzamiento S(t), SDDE, detector).

Orden de busqueda:
  1. variable de entorno TESIS_REPO
  2. carpeta hermana: ../tesis-glucosa-sdde o ../../tesis-glucosa-sdde
  3. ~/OneDrive/1.Doctorado/9.Tesis/tesis-glucosa-sdde (instalacion original del autor)

Repositorio: https://github.com/aamadioaaa/tesis-glucosa-sdde
"""
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))


def ruta():
    candidatos = [os.environ.get("TESIS_REPO"),
                  os.path.join(AQUI, "..", "tesis-glucosa-sdde"),
                  os.path.join(AQUI, "..", "..", "tesis-glucosa-sdde"),
                  os.path.join(os.path.expanduser("~"), "OneDrive", "1.Doctorado", "9.Tesis", "tesis-glucosa-sdde")]
    for c in candidatos:
        if c and os.path.isdir(os.path.join(c, "glucosa")):
            return os.path.abspath(c)
    raise SystemExit("No encuentro el repositorio de la tesis (paquete 'glucosa').\n"
                     "Clonalo junto a esta carpeta:  git clone https://github.com/aamadioaaa/tesis-glucosa-sdde\n"
                     "o defini la variable de entorno TESIS_REPO con su ruta.")


REPO = ruta()
if REPO not in sys.path:
    sys.path.insert(0, REPO)
