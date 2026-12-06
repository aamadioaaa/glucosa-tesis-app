"""
Asistente para conectar con Home Assistant: pide la direccion y el token, prueba la conexion
y guarda ha_config.json. El token no se muestra en pantalla al pegarlo.
"""
import getpass, json, os, urllib.request, urllib.error

AQUI = os.path.dirname(os.path.abspath(__file__))
R_CFG = os.path.join(AQUI, "ha_config.json")

previo = {}
if os.path.isfile(R_CFG):
    try:
        previo = json.load(open(R_CFG, encoding="utf-8-sig"))
    except ValueError:
        pass
url_def = previo.get("url") or "http://192.168.0.51:8123"

print("=== Conectar con Home Assistant ===\n")
url = input(f"Direccion de Home Assistant [Enter = {url_def}]: ").strip() or url_def
url = url.rstrip("/")
if not url.startswith("http"):
    url = "http://" + url
print("\nPega el token (clic derecho o Ctrl+V) y apreta Enter.")
print("No se va a ver nada mientras lo pegas: es normal.")
token = getpass.getpass("Token: ").strip().strip('"')

if len(token) < 100:
    print(f"\nOjo: el token tiene {len(token)} caracteres; los de Home Assistant tienen ~180. "
          "Puede que no se haya copiado entero.")

try:
    req = urllib.request.Request(url + "/api/", headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=10) as r:
        respuesta = json.load(r).get("message", "")
    print(f"\nConexion correcta: {respuesta}")
    json.dump({"url": url, "token": token}, open(R_CFG, "w", encoding="utf-8"), indent=2)
    print("Guardado en ha_config.json. Ahora ejecuta iniciar_home_assistant.bat")
except urllib.error.HTTPError as e:
    print(f"\nHome Assistant respondio {e.code}: " +
          ("el token no es valido (copialo de nuevo, entero)." if e.code == 401 else "revisa la direccion."))
    print("No se guardo nada.")
except Exception as e:
    print(f"\nNo pude conectar con {url}: {e}\nRevisa la direccion. No se guardo nada.")
input("\nEnter para cerrar")
