# Glucosa en tiempo real con el modelo de la tesis

Sistema personal que toma la glucosa de un **FreeStyle Libre 2 Plus**, calcula en tiempo real el **forzamiento metabólico S(t)** y el **modelo de Langevin con retardo (SDDE)** de la tesis doctoral [*tesis-glucosa-sdde*](https://github.com/aamadioaaa/tesis-glucosa-sdde), y pronostica la glucosa de la próxima hora. Incluye una app Android nativa, registro de comidas por foto o texto, pasos, caminatas con mapa e integración con Home Assistant.

> ⚠️ **Proyecto de investigación, no es un dispositivo médico.** Los pronósticos son experimentales y **no deben usarse para decidir dosis de insulina** ni reemplazan las alarmas de la app oficial del sensor.

## Qué hace

```
Sensor Libre 2 Plus ──BLE──> app LibreLink (celular) ──> nube LibreLinkUp
                                                             │ cada 1 min
PC (servidor/)                                               ▼
  capturar_linkup.py ──> linkup_actual.csv (1 min) + linkup_grafico.csv (15 min)
  s_tiempo_real.py   ──> S(t) a 15 min (forzamiento de la tesis) + detector de ingestas y alba
  langevin_tiempo_real.py ──> SDDE a 15 min, θ = (α, τ_d, k_f, β_n, δ_b)
  langevin_1min.py   ──> S(t) a 1 min, pronóstico de 60 min desde la glucosa real
  red_S.py           ──> red que estima S(t) en el borde y los próximos 60 min
  aprendizaje.py     ──> respuesta a cada comida (a priori + red que aprende a las 2 h)
  app_comidas.py     ──> servidor HTTP (puerto 8766) para la app, caminatas y Home Assistant
  visualizador.py    ──> panel web en la PC (puerto 8765)
Celular (android/GlucosaS): gráficos, comidas por foto/texto, pasos, caminatas con GPS
Home Assistant (servidor/home_assistant): sensores, alertas y panel
```

### Decisiones del modelo en tiempo real
- **S(t) a 1 min en la escala de la tesis.** La derivada de la glucosa cruda a 1 min es ruido de cuantización (LinkUp entrega enteros), así que la serie de 1 min se promedia en cajas **centradas de 15 min** (así se parece al historial de 15 min de Abbott), se le antepone la historia de 15 min y se aplica `glucosa.forzamiento.forzamiento` sin cambios. La última caja se completa con los 7 min iniciales del pronóstico anterior.
- **θ del modelo de 15 min** mientras haya menos de un día a 1 min; restricción **α·τ_d < 1/e** para que el retardo no genere oscilaciones propias.
- **B(t)** por bloques de 3 días contados desde el primer dato del sensor; el bloque en curso usa el anterior hasta tener un día.
- **Pronóstico**: integración sin ruido de 60 min partiendo de la glucosa real, con S pronosticada (red o extrapolación que decae a 0) y con S = 0 para comparar. Se registra el error a +15/30/60 min contra la persistencia.

## Estructura

| Carpeta | Contenido |
|---|---|
| `servidor/` | Programas de la PC (Python) y archivos `.bat` para Windows |
| `servidor/app/` | Páginas web: app web y mapa de caminatas (Leaflet + OpenStreetMap) |
| `servidor/home_assistant/` | Paquete YAML, panel y guía de instalación de Home Assistant |
| `android/GlucosaS/` | App Android nativa (Kotlin + Jetpack Compose) |
| `datos_ejemplo/` | Datos **sintéticos** y el generador, para probar sin sensor |
| `exploracion_ble/` | Primeros intentos: captura por Bluetooth (HCI snoop) y notificaciones |

## Instalación (PC con Windows)

1. **Python 3.12+** y dependencias:
   ```
   pip install -r requirements.txt
   ```
2. **Repositorio de la tesis** junto a este (el código lo busca solo; también se puede indicar con la variable `TESIS_REPO`):
   ```
   git clone https://github.com/aamadioaaa/tesis-glucosa-sdde
   git clone https://github.com/aamadioaaa/glucosa-tesis-app
   ```
3. **Cuenta seguidora de LibreLinkUp**: en la app LibreLink, *Compartir* → *Conexiones* → invitar a un mail propio y aceptar desde la app LibreLinkUp. Copiar `servidor/libreup_config.ejemplo.json` como `servidor/libreup_config.json` y completar mail y contraseña de **esa** cuenta. Este archivo está en `.gitignore`: nunca lo subas.
4. Opcional:
   - `perfil.ejemplo.json` → `perfil.json` (horario de sueño, peso/altura para calorías). También se edita desde la app.
   - `app_config.ejemplo.json` → `app_config.json` (estimador de comidas: `nutriconsistnet` local o `claude` con tu clave de API).
   - Pesos de NutriConsistNet (CC-BY-4.0, [arunapb/nutriconsistnet](https://huggingface.co/arunapb/nutriconsistnet)): `inspeccionar_nutriconsistnet.bat` los descarga a `servidor/modelos/`.
5. Ejecutar `servidor/iniciar_todo.bat`. Abre cada parte en su ventana; el panel queda en http://127.0.0.1:8765.

### Probar sin sensor
```
python datos_ejemplo/generar_datos_sinteticos.py      # escribe 3 días sintéticos en servidor/
```
y después iniciar todo **menos** `iniciar_linkup.bat` (si no, la captura reemplaza los datos).

## App Android
Abrir `android/GlucosaS` con Android Studio (AGP 9, Kotlin 2.0, minSdk 26) y ejecutar con el celular conectado por USB. En la pestaña **PC** se configura la dirección del servidor en casa (`http://192.168.x.x:8766`) y afuera por **Tailscale** (`http://100.x.x.x:8766`, ver `servidor/COMO_CONECTAR_AFUERA.txt`). Pestañas: Ahora, Comer, Caminar, Aprende, PC. Tamaño de texto ajustable (pestaña PC → Lectura).

## Home Assistant
Dos formas:
- **Envío desde la PC (cualquier instalación, también Home Assistant Container):** copiar `servidor/ha_config.ejemplo.json` como `ha_config.json`, o ejecutar `configurar_home_assistant.bat`, que pide la dirección y el token de larga duración (HA → tu perfil → Seguridad), prueba la conexión y lo guarda. `iniciar_todo.bat` abre entonces `enviar_home_assistant.py`, que publica las entidades cada minuto por la API REST. No hay que tocar YAML en HA.
- **Paquete YAML (HA OS / Supervised):** ver `servidor/home_assistant/INSTALAR_HOME_ASSISTANT.txt`. El paquete `glucosa_s.yaml` lee `/api/ha` cada minuto y crea sensores de glucosa, tendencia, S(t), pronóstico +15/+30/+60, pasos y caminatas, con alertas de glucosa baja, alta, pronóstico bajo y falta de lecturas.

## Privacidad
Todos los datos quedan en tu PC. El `.gitignore` excluye datos de glucosa, comidas, fotos, pasos, caminatas (GPS), perfil, credenciales y modelos. No expongas los puertos 8765/8766/8123 a internet: para acceder desde afuera usá Tailscale.

## Créditos
- Modelo, S(t) y detector: tesis doctoral de Ariel Alejandro Amadio — [tesis-glucosa-sdde](https://github.com/aamadioaaa/tesis-glucosa-sdde).
- NutriConsistNet: pesos de [arunapb/nutriconsistnet](https://huggingface.co/arunapb/nutriconsistnet) (CC-BY-4.0); la clase de la red se reconstruyó a partir de los pesos.
- METs de actividades: Compendio de Actividades Físicas 2024.
- Mapas: © colaboradores de OpenStreetMap.

FreeStyle Libre, LibreLink y LibreLinkUp son marcas de Abbott. Este proyecto no está afiliado a Abbott y usa la API de LibreLinkUp de forma no oficial.

## Licencia
MIT (ver `LICENSE`).
