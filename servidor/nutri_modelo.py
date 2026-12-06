"""
NutriConsistNet V2 reconstruida a partir de la estructura de sus pesos
(Hugging Face arunapb/nutriconsistnet, CC-BY-4.0; entrenada en Nutrition5k).

Arquitectura (deducida de los tensores y verificada con load_state_dict(strict=True)):
  backbone : ResNet-50 sin la capa fc -> 2048
  trunk    : Linear(2048, 512) + ReLU (+ Dropout)
  mass_head    : Linear(512, 1)  -> masa [g]           (sesgo inicial = masa media 216 g)
  density_head : Linear(512, 4)  -> softplus -> densidad por gramo
                 (sesgos iniciales = softplus^-1(media/masa_media))
  totales = densidad * masa  (descomposicion masa x densidad del model card)

Orden de las 4 densidades y preprocesamiento verificados con las 4 fotos cenitales
etiquetadas del repositorio de Nutrition5k (res/plate_1..4.jpg): el orden
[kcal, proteinas, grasas, carbohidratos] y el redimensionado directo a 320x320
dan el menor error (19 % medio). Esas fotos pueden estar en el entrenamiento.
"""
import os
import numpy as np
import torch, torch.nn as nn, torch.nn.functional as F
import torchvision.models as tvm

AQUI = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(AQUI, "modelos")
ORDEN_DENSIDAD = ["calorias_kcal", "proteinas_g", "grasas_g", "carbohidratos_g"]
MEDIA = np.array([0.485, 0.456, 0.406], dtype=np.float32)
DESV = np.array([0.229, 0.224, 0.225], dtype=np.float32)


class NutriConsistNetV2(nn.Module):
    def __init__(self):
        super().__init__()
        self.backbone = tvm.resnet50(weights=None)
        self.backbone.fc = nn.Identity()
        self.trunk = nn.Sequential(nn.Linear(2048, 512), nn.ReLU(), nn.Dropout(0.2))
        self.mass_head = nn.Linear(512, 1)
        self.density_head = nn.Linear(512, 4)

    def forward(self, x):
        h = self.trunk(self.backbone(x))
        masa = F.relu(self.mass_head(h))                  # [g]
        dens = F.softplus(self.density_head(h))           # por gramo
        return masa, dens, dens * masa


_modelo = None


def cargar():
    global _modelo
    if _modelo is None:
        m = NutriConsistNetV2()
        sd = torch.load(os.path.join(DIR, "nutriconsistnet_v2.pt"), map_location="cpu", weights_only=True)
        m.load_state_dict(sd, strict=True)
        _modelo = m.eval()
    return _modelo


def preparar(img):
    """img: PIL.Image -> tensor 1x3x320x320 con normalizacion ImageNet (redimensionado directo)."""
    img = img.convert("RGB").resize((320, 320))
    a = (np.asarray(img, dtype=np.float32) / 255.0 - MEDIA) / DESV
    return torch.from_numpy(a.transpose(2, 0, 1)).unsqueeze(0)


@torch.no_grad()
def estimar(img):
    masa, dens, tot = cargar()(preparar(img))
    out = {"masa_g": round(float(masa), 1)}
    for k, v in zip(ORDEN_DENSIDAD, tot[0].tolist()):
        out[k] = round(v, 1)
    out["densidades"] = [round(v, 4) for v in dens[0].tolist()]
    return out
