# Nodo pequeño para el plugin de Krita (casilla "Refinar caras").
# Detecta caras con face_yolov8n.pt (el modelo de ADetailer, ya presente en
# models/ultralytics) y devuelve una imagen negra con un rectángulo blanco
# por cada cara. No descarga nada: si falta el modelo, da error.
# Para desactivarlo basta con borrar esta carpeta.
import os

import numpy as np
import torch
import folder_paths
from PIL import Image

_model = None
DETECT_SIZE = 1024  # lado largo con el que se analiza la imagen


def _get_model():
    global _model
    if _model is None:
        path = os.path.join(folder_paths.models_dir, "ultralytics", "face_yolov8n.pt")
        if not os.path.exists(path):
            raise FileNotFoundError(f"No se encuentra el modelo de caras: {path}")
        from ultralytics import YOLO

        _model = YOLO(path)
    return _model


class KritaFaceBoxes:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "confidence": ("FLOAT", {"default": 0.4, "min": 0.05, "max": 1.0, "step": 0.05}),
            }
        }

    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "detect"
    CATEGORY = "krita"

    def detect(self, image: torch.Tensor, confidence: float):
        model = _get_model()
        results = []
        for img in image:  # [H, W, C] en 0..1
            h, w = img.shape[0], img.shape[1]
            pil = Image.fromarray((img.cpu().numpy() * 255).clip(0, 255).astype(np.uint8)[..., :3])
            # Las imagenes pequenas se agrandan antes de buscar: con caras de 15-30 px
            # el detector apenas tiene informacion y no las encuentra.
            scale = 1.0
            if max(h, w) < DETECT_SIZE:
                scale = DETECT_SIZE / max(h, w)
                size = (max(1, round(w * scale)), max(1, round(h * scale)))
                pil = pil.resize(size, Image.LANCZOS)
            pred = model(pil, conf=confidence, imgsz=DETECT_SIZE, device="", verbose=False)
            out = torch.zeros((h, w, 3), dtype=torch.float32)
            for x1, y1, x2, y2 in pred[0].boxes.xyxy.cpu().numpy() / scale:
                # 1 px de margen negro para que dos caras pegadas no se unan
                x1, y1 = max(int(x1) + 1, 0), max(int(y1) + 1, 0)
                x2, y2 = min(int(x2) - 1, w), min(int(y2) - 1, h)
                if x2 > x1 and y2 > y1:
                    out[y1:y2, x1:x2, :] = 1.0
            results.append(out)
        return (torch.stack(results),)


NODE_CLASS_MAPPINGS = {"KritaFaceBoxes": KritaFaceBoxes}
NODE_DISPLAY_NAME_MAPPINGS = {"KritaFaceBoxes": "Krita Face Boxes (YOLO)"}
