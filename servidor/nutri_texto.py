"""
Estimacion de macronutrientes a partir de una descripcion en texto
("2 empanadas de carne y una coca chica").

Tabla local de alimentos frecuentes en Argentina, con valores APROXIMADOS por
porcion tipica (referencias generales de composicion de alimentos; revisalos y
ajustalos a tus porciones reales). Formato: nombre -> (porcion, HC, prot, grasa, fibra).
Se reconocen cantidades: numeros, "un/una", "dos"... "medio/media", "1/2".
Si en app_config.json esta configurado Claude, se usa la API en su lugar.
"""
import re, unicodedata

ALIMENTOS = {
    # panificados y cereales
    "pan": ("1 pan / 2 rebanadas (60 g)", 30, 5, 1, 2),
    "tostada": ("1 tostada (20 g)", 13, 2, 1, 1),
    "medialuna": ("1 unidad", 22, 4, 12, 1), "factura": ("1 unidad", 25, 4, 12, 1),
    "galletita": ("3 unidades", 20, 2, 6, 1), "bizcocho": ("3 unidades", 18, 2, 7, 0),
    "arroz": ("1 plato (180 g cocido)", 50, 5, 1, 1), "fideo": ("1 plato (200 g cocido)", 62, 11, 2, 3),
    "tallarin": ("1 plato (200 g cocido)", 62, 11, 2, 3), "ravioles": ("1 plato (250 g)", 70, 20, 15, 4),
    "noqui": ("1 plato (250 g)", 75, 8, 5, 4), "polenta": ("1 plato (250 g)", 40, 4, 2, 2),
    "avena": ("4 cucharadas (40 g)", 24, 5, 3, 4), "cereal": ("1 taza (30 g)", 25, 2, 1, 1),
    "pizza": ("1 porcion", 30, 10, 10, 2), "empanada": ("1 unidad", 22, 8, 12, 1),
    "tarta": ("1 porcion", 25, 10, 15, 2), "sandwich": ("1 unidad", 30, 15, 12, 2),
    "hamburguesa": ("1 con pan", 30, 25, 20, 2), "pancho": ("1 con pan", 25, 9, 14, 1),
    "papa frita": ("1 porcion mediana", 40, 4, 17, 4), "papas fritas": ("1 porcion mediana", 40, 4, 17, 4),
    # carnes, huevo, lacteos
    "milanesa": ("1 unidad (150 g)", 15, 30, 18, 1), "asado": ("1 porcion (200 g)", 0, 50, 30, 0),
    "carne": ("1 porcion (150 g)", 0, 38, 15, 0), "bife": ("1 porcion (200 g)", 0, 50, 20, 0),
    "pollo": ("1 porcion (150 g)", 0, 40, 8, 0), "pescado": ("1 filet (150 g)", 0, 32, 5, 0),
    "chorizo": ("1 unidad", 1, 12, 25, 0), "jamon": ("2 fetas (40 g)", 1, 8, 4, 0),
    "huevo": ("1 unidad", 0, 6, 5, 0), "queso": ("1 porcion (30 g)", 1, 7, 9, 0),
    "leche": ("1 vaso (200 ml)", 10, 6, 6, 0), "yogur": ("1 pote (190 g)", 20, 6, 3, 0),
    "cafe con leche": ("1 taza", 6, 4, 4, 0),
    # verduras, legumbres, frutas
    "ensalada": ("1 plato con aceite", 8, 2, 7, 4), "verdura": ("1 porcion (150 g)", 8, 2, 0, 4),
    "pure": ("1 porcion (200 g)", 30, 4, 8, 3), "papa": ("1 mediana (150 g)", 30, 3, 0, 3),
    "batata": ("1 mediana (150 g)", 30, 2, 0, 4), "lenteja": ("1 plato (200 g cocida)", 35, 15, 1, 8),
    "garbanzo": ("1 plato (200 g cocido)", 40, 15, 5, 10), "sopa": ("1 plato", 15, 5, 3, 2),
    "manzana": ("1 mediana", 25, 0, 0, 4), "banana": ("1 mediana", 27, 1, 0, 3),
    "naranja": ("1 mediana", 15, 1, 0, 3), "mandarina": ("1 unidad", 10, 1, 0, 2),
    "pera": ("1 mediana", 25, 1, 0, 5), "frutilla": ("1 taza", 12, 1, 0, 3), "uva": ("1 taza", 27, 1, 0, 1),
    "fruta": ("1 porcion", 20, 1, 0, 3),
    # dulces y bebidas
    "azucar": ("1 cucharadita (5 g)", 5, 0, 0, 0), "mermelada": ("1 cucharada", 13, 0, 0, 0),
    "dulce de leche": ("1 cucharada", 11, 1, 1, 0), "miel": ("1 cucharada", 17, 0, 0, 0),
    "alfajor": ("1 unidad", 35, 3, 12, 1), "chocolate": ("1 porcion (30 g)", 17, 2, 9, 1),
    "helado": ("1 cucurucho / 2 bochas", 30, 4, 12, 0), "torta": ("1 porcion", 45, 5, 15, 1),
    "flan": ("1 porcion", 30, 5, 5, 0),
    "gaseosa": ("1 vaso (250 ml)", 26, 0, 0, 0), "coca": ("1 vaso (250 ml)", 26, 0, 0, 0),
    "jugo": ("1 vaso (250 ml)", 25, 0, 0, 0), "cerveza": ("1 vaso (350 ml)", 13, 1, 0, 0),
    "vino": ("1 copa (150 ml)", 4, 0, 0, 0), "mate": ("1 ronda sin azucar", 0, 0, 0, 0),
    "agua": ("1 vaso", 0, 0, 0, 0), "cafe": ("1 taza sin azucar", 0, 0, 0, 0),
}
NUMEROS = {"un": 1, "una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
           "medio": 0.5, "media": 0.5, "1/2": 0.5, "un cuarto": 0.25, "doble": 2}
LIGHT = ("light", "zero", "sin azucar", "diet")


def _norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def estimar(texto):
    t = _norm(texto)
    trozos = re.split(r",|\by\b|\bcon\b|\+|\n|;", t)
    total = dict(carbohidratos_g=0.0, proteinas_g=0.0, grasas_g=0.0, fibra_g=0.0)
    detalle, sin_reconocer = [], []
    claves = sorted(ALIMENTOS, key=len, reverse=True)          # "papas fritas" antes que "papa"
    for tr in trozos:
        tr = tr.strip()
        if not tr:
            continue
        hallado = next((k for k in claves if re.search(r"\b" + k + r"(s|es)?\b", tr)), None)
        if not hallado:
            sin_reconocer.append(tr)
            continue
        cant = 1.0
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:x\s*)?", tr)
        if m and not re.search(r"\d+\s*(g|gr|ml|cc)\b", tr):
            cant = float(m.group(1).replace(",", "."))
        else:
            for w, v in NUMEROS.items():
                if re.search(r"\b" + w + r"\b", tr):
                    cant = v
                    break
        gramos = re.search(r"(\d+)\s*(g|gr)\b", tr)
        porcion, hc, p, gr, fi = ALIMENTOS[hallado]
        if gramos:
            ref = re.search(r"\((\d+)\s*g", porcion)
            if ref:
                cant = float(gramos.group(1)) / float(ref.group(1))
        if hallado in ("gaseosa", "coca", "jugo") and any(l in tr for l in LIGHT):
            hc = 0
        detalle.append(f"{cant:g} x {hallado} ({porcion})")
        for k, v in zip(total, (hc, p, gr, fi)):
            total[k] += cant * v
    total = {k: round(v, 1) for k, v in total.items()}
    total["calorias_kcal"] = round(4 * total["carbohidratos_g"] + 4 * total["proteinas_g"] + 9 * total["grasas_g"])
    sup = "Tabla local aproximada: " + "; ".join(detalle) if detalle else "No reconoci alimentos."
    if sin_reconocer:
        sup += ". No reconocido: " + ", ".join(sin_reconocer) + " (completalo a mano)."
    return {"descripcion": texto, "confianza": "baja" if sin_reconocer or not detalle else "media",
            "supuestos": sup, **total}


if __name__ == "__main__":
    for s in ["2 empanadas de carne y una coca chica", "milanesa con pure, ensalada y una manzana",
              "un plato de fideos con queso y un vaso de vino", "medio sandwich de jamon y queso, coca zero",
              "200 g de arroz con pollo"]:
        r = estimar(s)
        print(s, "->", {k: r[k] for k in ("carbohidratos_g", "proteinas_g", "grasas_g", "calorias_kcal")}, r["supuestos"][:120])
