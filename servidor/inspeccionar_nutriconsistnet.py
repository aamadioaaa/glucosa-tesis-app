"""
Baja NutriConsistNet V2 (Hugging Face, CC-BY-4.0) y lista su estructura interna,
para poder reconstruir la clase del modelo (el repo no publica el codigo).
Carga con weights_only=True: no ejecuta codigo del archivo.
Salida: modelos/nutriconsistnet_estructura.txt
"""
import os, urllib.request
import numpy as np, torch

AQUI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modelos")
BASE = "https://huggingface.co/arunapb/nutriconsistnet/resolve/main/"
for f in ["nutriconsistnet_v2.pt", "train_means.npy"]:
    p = os.path.join(AQUI, f)
    if not os.path.isfile(p):
        print("bajando", f, "..."); urllib.request.urlretrieve(BASE + f, p)

sd = torch.load(os.path.join(AQUI, "nutriconsistnet_v2.pt"), map_location="cpu", weights_only=True)
if not isinstance(sd, dict):
    sd = sd.state_dict()
with open(os.path.join(AQUI, "nutriconsistnet_estructura.txt"), "w", encoding="utf-8") as out:
    out.write("train_means = " + repr(np.load(os.path.join(AQUI, "train_means.npy")).tolist()) + "\n")
    for k, v in sd.items():
        if not k.startswith(("backbone.layer", "features.")) or k.endswith("0.conv1.weight"):
            out.write(f"{k}\t{tuple(v.shape)}\t{v.flatten()[:4].tolist() if v.numel() <= 8 else ''}\n")
    out.write(f"\nTOTAL tensores: {len(sd)}\n")
print("Listo: modelos/nutriconsistnet_estructura.txt")
