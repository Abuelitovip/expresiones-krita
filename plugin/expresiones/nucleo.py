"""Motor del plugin Expresiones: cambia gestos de una cara (boca, ojos, cejas, giro de cabeza) con el nodo
ExpressionEditor de Advanced LivePortrait, en el ComfyUI de Krita AI Diffusion.

Solo usa la biblioteca estándar de Python, así que funciona dentro de Krita y fuera de él (el instalador
lo importa para comprobar el servidor).
"""
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

NODO = "ExpressionEditor"
REPO_NODO = "https://github.com/PowerHouseMan/ComfyUI-AdvancedLivePortrait"
REPO_GALERIA = "https://github.com/Abuelitovip/krita-reference-gallery"

# Controles del nodo: (clave del nodo, mínimo, máximo, paso, grupo). El grupo ordena el panel.
CONTROLES = [
    ("rotate_yaw", -20, 20, 0.5, "cabeza"),
    ("rotate_pitch", -20, 20, 0.5, "cabeza"),
    ("rotate_roll", -20, 20, 0.5, "cabeza"),
    ("blink", -20, 5, 0.5, "ojos"),
    ("wink", 0, 25, 0.5, "ojos"),
    ("pupil_x", -15, 15, 0.5, "ojos"),
    ("pupil_y", -15, 15, 0.5, "ojos"),
    ("eyebrow", -30, 45, 0.5, "cejas"),     # más allá de −10/15 (límite del nodo) se aplica en varias pasadas
    ("aaa", -30, 120, 1, "boca"),
    ("eee", -20, 15, 0.2, "boca"),
    ("woo", -20, 15, 0.2, "boca"),
    ("smile", -0.3, 1.3, 0.01, "boca"),
    ("crop_factor", 1.5, 3.0, 0.1, "cabeza"),
    ("margen", 0.0, 1.0, 0.05, "cabeza"),
]
GRUPOS = ["boca", "ojos", "cejas", "cabeza"]
CROP = 1.5   # tamaño del recuadro que LivePortrait regenera alrededor de la cara (más grande = incluye más pelo)
MARGEN = 0.35   # margen blanco alrededor de la imagen (proporción del lado mayor) para que el recuadro no se salga
# Ajustes de encuadre: no son gestos, así que los gestos rápidos y «Neutro» no los tocan
AJUSTES = {"crop_factor": CROP, "margen": MARGEN}
NEUTRO = {c[0]: AJUSTES.get(c[0], 0.0) for c in CONTROLES}
NODO_ENTRADAS = [c[0] for c in CONTROLES if c[0] != "margen"]   # «margen» lo aplica el panel, no el nodo

# Gestos con nombre: los usan los botones rápidos y el «juego completo».
# Bocas con las letras de Rhubarb Lip Sync (A…H, X), para el lip sync automático más adelante.
BOCAS = [
    ("A_MBP", {"aaa": -15}),
    ("B_dientes", {"aaa": 8, "eee": 6}),
    ("C_E", {"aaa": 18, "eee": 10}),
    ("D_A", {"aaa": 40}),
    ("E_O", {"aaa": 18, "woo": 10}),
    ("F_U", {"aaa": 4, "woo": 15}),
    ("G_FV", {"aaa": 4, "eee": 4, "smile": 0.15}),
    ("H_L", {"aaa": 25, "eee": 4}),
    ("X_reposo", {}),
]
OJOS = [
    ("abiertos", {}),
    ("medio", {"blink": -8}),
    ("cerrados", {"blink": -20}),
    ("izquierda", {"pupil_x": -12}),   # izquierda/derecha de la imagen
    ("derecha", {"pupil_x": 12}),
    ("arriba", {"pupil_y": 10}),
    ("abajo", {"pupil_y": -10}),
    ("guino", {"wink": 18}),
]
CEJAS = [
    ("normales", {}),
    ("arriba", {"eyebrow": -10}),     # en este nodo, negativo sube las cejas
    ("abajo", {"eyebrow": 12}),      # y positivo las frunce
]
EMOCIONES = [
    ("alegre", {"smile": 1.0, "eyebrow": -3, "aaa": 10}),
    ("sorpresa", {"eyebrow": -10, "aaa": 35, "blink": 4}),
    ("enfado", {"eyebrow": 15, "smile": -0.3, "blink": -4}),
    ("triste", {"eyebrow": -10, "smile": -0.3, "pupil_y": -4}),
]
# Gestos con intención para el día a día de una oficina. Cejas y boca van marcadas: es lo que más se entiende.
COLECCION = [
    ("escucha", {"smile": 0.9, "aaa": -14, "eyebrow": 40, "rotate_roll": 8, "rotate_pitch": 4}),
    ("sonrisa_reunion", {"smile": 0.9, "eyebrow": 6, "blink": 3, "eee": 6, "rotate_roll": 2}),
    ("palabra", {"pupil_y": 15, "pupil_x": -12, "aaa": 14, "woo": 10, "eyebrow": 14, "rotate_roll": 6, "rotate_pitch": -9}),
    ("pantalla", {"eyebrow": 40, "blink": -9, "woo": 8, "aaa": -4, "rotate_pitch": 8}),
    ("ordenador", {"eyebrow": 15, "eee": 15, "woo": -6, "aaa": 22, "blink": -5, "rotate_pitch": 5, "rotate_yaw": -6}),
    ("cafe", {"blink": -20, "smile": 1.1, "aaa": -18, "eyebrow": -14, "rotate_pitch": -9}),
    ("lunes", {"blink": -13, "eyebrow": -18, "smile": -0.3, "rotate_pitch": 8, "rotate_roll": 9, "pupil_y": -5}),
    ("no_convence", {"wink": 10, "woo": 9, "aaa": -12, "eyebrow": 26, "rotate_roll": -10, "rotate_yaw": 10}),
    ("idea", {"blink": 4, "eyebrow": -28, "smile": 1.0, "aaa": 40, "pupil_y": 10, "rotate_pitch": -9, "rotate_roll": 4}),
    ("telefono", {"smile": 0.6, "aaa": 20, "eyebrow": 30, "pupil_x": 7, "rotate_yaw": 14, "rotate_roll": 8}),
    ("chisme", {"rotate_yaw": 16, "pupil_x": -15, "smile": 1.0, "aaa": 14, "eyebrow": 14, "blink": -4}),
    ("si_claro", {"smile": 1.1, "aaa": -16, "eyebrow": 26, "blink": -6, "rotate_pitch": 6, "rotate_roll": -5}),
    ("tarde", {"eyebrow": -22, "eee": 14, "aaa": 12, "smile": 0.5, "rotate_pitch": 7, "blink": 4}),
    ("para_hoy", {"blink": 5, "eyebrow": -30, "aaa": 78, "rotate_pitch": -3}),
    ("eterna", {"blink": -16, "aaa": 60, "woo": 8, "eyebrow": -18, "rotate_roll": 12}),
    ("aguanta_risa", {"smile": 1.3, "aaa": -30, "blink": -11, "eyebrow": -20, "rotate_pitch": 6}),
    ("carcajada", {"smile": 1.3, "aaa": 78, "blink": -17, "eyebrow": -10, "rotate_pitch": -10, "rotate_roll": 7}),
    ("diez", {"eyebrow": 15, "blink": -20, "aaa": -22, "eee": -12, "rotate_pitch": 7}),
    ("puchero", {"woo": 12, "eee": -10, "aaa": -18, "eyebrow": -20, "smile": -0.3, "rotate_pitch": 8, "pupil_y": 6}),
    ("verguenza", {"eee": 10, "smile": 0.6, "aaa": -10, "blink": -10, "eyebrow": -24, "rotate_pitch": 12, "rotate_yaw": -12}),
    ("microondas", {"eee": 15, "woo": -8, "aaa": 4, "smile": -0.3, "eyebrow": 15, "wink": 9, "rotate_yaw": 14, "rotate_pitch": -6}),
    ("alivio", {"blink": -16, "woo": 10, "aaa": 16, "eyebrow": -16, "smile": 0.3, "rotate_pitch": -6}),
    ("a_por_ello", {"eyebrow": 15, "smile": 0.8, "aaa": -16, "eee": 5, "rotate_pitch": 7, "blink": 2}),
    ("plan", {"smile": 1.1, "aaa": -12, "eee": 8, "eyebrow": 14, "blink": -7, "rotate_pitch": 9, "rotate_yaw": -9}),
]
CABEZA = [
    ("frente", {}),
    ("tres_cuartos_izq", {"rotate_yaw": -20}),   # mirando hacia la izquierda de la imagen
    ("tres_cuartos_der", {"rotate_yaw": 20}),
]
# Categorías (subcarpetas) del juego completo, en el orden en que se generan.
JUEGO = [("bocas", BOCAS), ("ojos", OJOS), ("cejas", CEJAS), ("emociones", EMOCIONES)]


# Qué partes de la cara cambia cada categoría de gestos rápidos; el resto se conserva
PARTES = {"bocas": ["boca"], "ojos": ["ojos"], "cejas": ["cejas"], "cabeza": ["cabeza"],
          "emociones": ["boca", "ojos", "cejas"]}


def combinar(actuales, cat, gesto):
    """Aplica un gesto rápido sobre los valores actuales: solo cambia su parte de la cara.
    Así, por ejemplo, girar la cabeza mantiene la boca, los ojos y las cejas que ya había."""
    v = dict(NEUTRO)
    v.update(actuales)
    partes = PARTES.get(cat, GRUPOS)
    for clave, _a, _b, _p, grupo in CONTROLES:
        if grupo in partes and clave not in AJUSTES:
            v[clave] = NEUTRO[clave]
    v.update(gesto)
    return v


def boca_sobre(gesto, boca):
    """Los valores para poner una boca partiendo de la imagen de un gesto ya hecho: se descuenta la boca que ese gesto
    ya tiene (si no, con la boca abierta no se cerraría nunca). La sonrisa, los ojos y las cejas no se tocan."""
    v = dict(NEUTRO)
    for clave in ("aaa", "eee", "woo"):
        v[clave] = float(boca.get(clave, 0)) - float(gesto.get(clave, 0))
    v["smile"] = float(boca.get("smile", 0))
    return v


GIRO_LADOS = {"izquierda": -20.0, "derecha": 20.0}   # hacia dónde mira en la imagen


def tareas_animar(nom, gesto, lados):
    """[(carpeta, archivo, valores)] para que un gesto pueda hablar y, con «lados», mirar a izquierda y derecha.
    Se parte siempre de la imagen de ese gesto; a la cabeza se le descuenta lo que ya esté girada."""
    tareas = [("bocas/" + nom, boca, boca_sobre(gesto, v)) for boca, v in BOCAS]
    for lado, giro in GIRO_LADOS.items() if lados else ():
        yaw = max(-20.0, min(20.0, giro - float(gesto.get("rotate_yaw", 0))))
        tareas.append(("giros/" + lado, nom, dict(NEUTRO, rotate_yaw=yaw)))
        tareas += [("bocas/%s/%s" % (nom, lado), boca, dict(boca_sobre(gesto, v), rotate_yaw=yaw)) for boca, v in BOCAS]
    return tareas


def valores(gesto):
    """Gesto completo: los controles que no menciona quedan en neutro."""
    v = dict(NEUTRO)
    v.update(gesto)
    return v


# ---------------------------------------------------------------- servidor
def config_ai():
    """(carpeta del servidor, dirección) tal como los tiene configurados AI Diffusion en ESTE PC."""
    ruta = url = None
    try:   # dentro de Krita: se pregunta al propio plugin AI Diffusion
        from ai_diffusion.settings import settings as ajustes  # type: ignore
        ruta, url = ajustes.server_path, ajustes.server_url
        try:
            from ai_diffusion.model.root import root  # type: ignore
            if root.server.state.name == "running" and root.server.url:
                url = root.server.url   # el servidor que gestiona AI Diffusion puede usar otro puerto
        except Exception:
            pass
    except Exception:   # fuera de Krita: su archivo de ajustes
        try:
            with open(os.path.join(os.environ.get("APPDATA", ""), "krita", "ai_diffusion", "settings.json"),
                      encoding="utf-8") as fh:
                datos = json.load(fh)
            ruta, url = datos.get("server_path"), datos.get("server_url")
        except Exception:
            pass
    if not ruta:
        ruta = os.path.join(os.environ.get("APPDATA", ""), "krita", "ai_diffusion", "server")
    return ruta, url or "127.0.0.1:8188"


def nodo_en_disco():
    """True si la carpeta de Advanced LivePortrait está en los custom_nodes del servidor local."""
    base = config_ai()[0]
    for sub in (("ComfyUI", "custom_nodes"), ("custom_nodes",)):
        carpeta = os.path.join(base, *sub)
        try:
            if any("liveportrait" in d.lower() for d in os.listdir(carpeta)):
                return True
        except OSError:
            pass
    return False


class ErrorServidor(Exception):
    pass


class Comfy:
    def __init__(self, url=None):
        url = url or config_ai()[1]
        self.url = url if url.startswith("http") else "http://" + url
        self.cliente = uuid.uuid4().hex

    def pedir(self, ruta, datos=None, crudo=False, timeout=30):
        cab = {"Content-Type": "application/json"} if datos is not None else {}
        req = urllib.request.Request(self.url + ruta, headers=cab,
                                     data=json.dumps(datos).encode() if datos is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                cuerpo = r.read()
        except urllib.error.HTTPError as e:   # ComfyUI explica en el cuerpo qué nodo falla
            try:
                d = json.loads(e.read())
                fallos = ["%s: %s" % (v.get("class_type"), x.get("details") or x.get("message"))
                          for v in d.get("node_errors", {}).values() for x in v.get("errors", [])]
                detalle = "; ".join(fallos) or d.get("error", {}).get("message", "")
            except Exception:
                detalle = ""
            raise ErrorServidor("HTTP %s %s" % (e.code, detalle)) from None
        return cuerpo if crudo else json.loads(cuerpo or b"{}")

    def vivo(self):
        try:
            self.pedir("/system_stats", timeout=3)
            return True
        except Exception:
            return False

    def tiene_nodo(self):
        try:
            return NODO in self.pedir("/object_info/" + NODO, timeout=20)
        except Exception:
            return False

    def subir_imagen(self, datos, nombre):
        limite = uuid.uuid4().hex
        cuerpo = ("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"%s\"\r\n"
                  "Content-Type: image/png\r\n\r\n" % (limite, nombre)).encode() + datos + \
                 ("\r\n--%s\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue"
                  "\r\n--%s--\r\n" % (limite, limite)).encode()
        req = urllib.request.Request(self.url + "/upload/image", data=cuerpo,
                                     headers={"Content-Type": "multipart/form-data; boundary=" + limite})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())["name"]

    def ejecutar(self, flujo, nodo_salida, alto=lambda: False, limite=600, todas=False):
        """Encola el flujo, espera a que termine y devuelve los bytes PNG de la imagen de `nodo_salida`
        (con «todas», la lista de todas las imágenes de ese nodo)."""
        pid = self.pedir("/prompt", {"prompt": flujo, "client_id": self.cliente})["prompt_id"]
        fin = time.time() + limite
        espera = 0.15
        while time.time() < fin:
            if alto():
                self.detener(pid)
                return None
            historia = self.pedir("/history/" + pid).get(pid)
            if historia:
                estado = historia.get("status", {})
                if estado.get("status_str") == "error":
                    mensajes = [m[1].get("exception_message", "") for m in estado.get("messages", [])
                                if m and m[0] == "execution_error"]
                    raise ErrorServidor("; ".join(x.strip() for x in mensajes if x) or "error")
                imagenes = historia.get("outputs", {}).get(nodo_salida, {}).get("images", [])
                if imagenes:
                    datos = []
                    for img in imagenes if todas else imagenes[:1]:
                        q = urllib.parse.urlencode({"filename": img["filename"], "subfolder": img.get("subfolder", ""),
                                                    "type": img.get("type", "temp")})
                        datos.append(self.pedir("/view?" + q, crudo=True, timeout=60))
                    return datos if todas else datos[0]
                if estado.get("completed"):
                    raise ErrorServidor("sin imagen")
            time.sleep(espera)
            espera = min(espera * 1.5, 1.0)
        raise ErrorServidor("tiempo agotado")

    def detener(self, prompt_id=None):
        try:
            if prompt_id:
                self.pedir("/queue", {"delete": [prompt_id]})
            self.pedir("/interrupt", {})
        except Exception:
            pass


GIROS = ("rotate_pitch", "rotate_yaw", "rotate_roll")


def _entradas(v, origen):
    entradas = {k: float(v.get(k, NEUTRO[k])) for k in NODO_ENTRADAS}
    entradas.update({"src_ratio": 1.0, "sample_ratio": 1.0, "src_image": origen})
    return entradas


# Valor máximo que LivePortrait aguanta bien en una sola pasada. Si se pide más, se reparte en varias
# pasadas encadenadas (cada una parte del resultado anterior): así la boca se abre del todo sin romperse
# y las cejas se marcan más de lo que permite el nodo.
POR_PASADA = {"aaa": 40.0, "eee": 6.0, "woo": 6.0, "eyebrow": 10.0}
LIMITE_NODO = {"eyebrow": (-10.0, 15.0), "aaa": (-30.0, 120.0)}


def pasadas_de(v):
    """Lista de valores para cada pasada: [gesto 1, gesto 2…, giro]."""
    giros = {k: float(v.get(k, 0)) for k in GIROS}
    gesto = {k: float(x) for k, x in v.items() if k not in GIROS and k in NEUTRO}
    n = 1
    for k, maximo in POR_PASADA.items():
        n = max(n, int(math.ceil(abs(gesto.get(k, 0)) / maximo - 1e-9)))
    lista = []
    for i in range(n):
        paso = dict(NEUTRO, crop_factor=gesto.get("crop_factor", CROP))
        if i == 0:
            paso.update(gesto)                       # lo que no se reparte va entero en la primera
        for k in POR_PASADA:
            parte = gesto.get(k, 0) / n
            lo, hi = LIMITE_NODO.get(k, (-1e9, 1e9))
            paso[k] = min(hi, max(lo, parte))
        lista.append(paso)
    if any(giros.values()):
        # El giro va al final y solo: con giros fuertes y el gesto a la vez LivePortrait coloca mal la boca
        lista.append(dict(NEUTRO, crop_factor=gesto.get("crop_factor", CROP), **giros))
    return lista


def flujo_expresion(imagen, v):
    """LoadImage -> ExpressionEditor (una o varias pasadas encadenadas) -> PreviewImage."""
    flujo = {"1": {"class_type": "LoadImage", "inputs": {"image": imagen}}}
    anterior = ["1", 0]
    for i, paso in enumerate(pasadas_de(v)):
        nodo = str(10 + i)
        flujo[nodo] = {"class_type": NODO, "inputs": _entradas(paso, anterior)}
        anterior = [nodo, 0]
    flujo["3"] = {"class_type": "PreviewImage", "inputs": {"images": anterior}}
    return flujo


# ---------------------------------------------------------------- retoque con IA (Stable Diffusion local)
# LivePortrait deforma la imagen y rellena con una red entrenada con caras reales: en dibujos deja zonas
# emborronadas. El retoque repinta solo la zona que ha cambiado con el Stable Diffusion del servidor de
# Krita AI Diffusion: ControlNet Tile mantiene la forma (el gesto) e IP-Adapter copia el estilo de la
# imagen original. Si falta alguno de los dos, se hace igual sin él (algo menos fiel).
# ★ Gesto fijo del botón de la estrella (boca abierta, cejas algo fruncidas, cabeza levantada)
FAVORITO = {"aaa": 60, "smile": 1.0, "blink": 5, "eyebrow": -3, "rotate_pitch": -20}

RETOQUE_MODELO = "dreamshaper_8.safetensors"
RETOQUE_FUERZA = 0.62
RETOQUE_TEXTO = "anime expresion, detailed"   # descripción por defecto (se puede cambiar)
RETOQUE_PASOS = 18
BASE_FUERZA = 0.62          # «Generar base»: como tu refinado de Krita AI al 60 %
RETOQUE_FUERZA_GESTOS = 0.35   # gestos: la base ya está refinada, solo se limpia lo que cambió
APLICAR_FUERZA = 0.5   # «Base: cara / estilo»: cuánto repinta la IA el borde para que encaje con lo de alrededor
RETOQUE_MINIMO = 256        # como una casilla del mosaico de «Refinar caras» (512 / 2): solo se amplía lo más pequeño


def _opciones(comfy, nodo, entrada):
    try:
        d = comfy.pedir("/object_info/" + nodo, timeout=10)
        return list(d[nodo]["input"]["required"][entrada][0])
    except Exception:
        return []


def recursos_retoque(comfy):
    """Qué hay en el servidor para el retoque: modelos y extras (Tile, IP-Adapter)."""
    modelos = _opciones(comfy, "CheckpointLoaderSimple", "ckpt_name")
    tile = [m for m in _opciones(comfy, "ControlNetLoader", "control_net_name")
            if "tile" in m.lower() and "sd15" in m.lower()]
    ipas = _opciones(comfy, "IPAdapterModelLoader", "ipadapter_file")
    ipa = [m for m in ipas if m.lower().startswith(("ip-adapter_sd15", "ip-adapter-plus_sd15"))]
    ipa_xl = [m for m in ipas if m.lower().startswith(("ip-adapter_sdxl", "ip-adapter-plus_sdxl"))]
    vision = _opciones(comfy, "CLIPVisionLoader", "clip_name")
    faceid = [m for m in ipas if "faceid" in m.lower() and "sd15" in m.lower()]
    faceid_xl = [m for m in ipas if "faceid" in m.lower() and "sdxl" in m.lower()]
    insight = _opciones(comfy, "IPAdapterInsightFaceLoader", "model_name")
    return {"faceid": faceid[0] if faceid and insight else "", "faceid_xl": faceid_xl[0] if faceid_xl and insight else "",
            "modelos": modelos, "tile": tile[0] if tile else "", "ipa": ipa[0] if ipa else "", "ipa_xl": ipa_xl[0] if ipa_xl else "",
            "vision": next((v for v in vision if "vit-h" in v.lower()), vision[0] if vision else "")}


def es_sdxl(modelo):
    """Los extras (Tile, IP-Adapter) son distintos en SD 1.5 y SDXL: se deduce por el nombre del modelo."""
    return "xl" in modelo.lower()


def _faceid(f, modelo_sd, referencia_nodo, rec, xl):
    """Añade IP-Adapter FaceID (misma cara que la referencia). Devuelve el modelo nuevo, o None si no hay."""
    archivo = rec.get("faceid_xl") if xl else rec.get("faceid")
    if not archivo or not rec.get("vision"):
        return None
    f["50"] = {"class_type": "IPAdapterModelLoader", "inputs": {"ipadapter_file": archivo}}
    f["51"] = {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": rec["vision"]}}
    f["52"] = {"class_type": "IPAdapterInsightFaceLoader", "inputs": {"provider": "CUDA", "model_name": "buffalo_l"}}
    f["53"] = {"class_type": "IPAdapterFaceID",
               "inputs": {"model": modelo_sd, "ipadapter": ["50", 0], "image": referencia_nodo, "weight": 0.85,
                          "weight_faceidv2": 1.0, "weight_type": "linear", "combine_embeds": "concat",
                          "start_at": 0.0, "end_at": 1.0, "embeds_scaling": "V only",
                          "clip_vision": ["51", 0], "insightface": ["52", 0]}}
    return ["53", 0]


def estilo_por_defecto(modelo):
    """Ajustes del retoque cuando no hay estilo de Krita AI (los de antes)."""
    return {"modelo": modelo, "sampler": "dpmpp_2m", "scheduler": "karras", "pasos": 18, "pasos_minimos": 0, "cfg": 5.0,
            "positivo": "{prompt}, high quality, detailed, clean lineart, sharp face, expressive",
            "negativo": "blurry, smeared, deformed, artifacts, low quality", "rescale": 0.0, "resolucion": 0}


def flujo_retoque(imagen, referencia, est, fuerza, texto, rec, semilla=1, negativo=""):
    """img2img de la zona cambiada con los ajustes del estilo de Krita AI («est»: ajustes_estilo), más
    ControlNet Tile e IP-Adapter para no perder el gesto. «imagen»: zona de LivePortrait; «referencia»: la original."""
    modelo = est["modelo"]
    f = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": modelo}},
        "2": {"class_type": "LoadImage", "inputs": {"image": imagen}},
        "3": {"class_type": "VAEEncode", "inputs": {"pixels": ["2", 0], "vae": ["1", 2]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": _texto_estilo(est["positivo"], texto)}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1],
                                                         "text": ", ".join(x for x in (est["negativo"].strip(" ,"), negativo.strip(" ,")) if x)}},
    }
    modelo_sd, pos, neg = ["1", 0], ["4", 0], ["5", 0]
    if est["rescale"] > 0:
        f["9"] = {"class_type": "RescaleCFG", "inputs": {"model": modelo_sd, "multiplier": est["rescale"]}}
        modelo_sd = ["9", 0]
    xl = es_sdxl(modelo)
    tile = "" if xl else rec.get("tile")              # solo hay Tile de SD 1.5
    ipa = rec.get("ipa_xl") if xl else rec.get("ipa")
    if tile:
        f["30"] = {"class_type": "ControlNetLoader", "inputs": {"control_net_name": tile}}
        f["31"] = {"class_type": "ControlNetApplyAdvanced",
                   "inputs": {"positive": pos, "negative": neg, "control_net": ["30", 0], "image": ["2", 0],
                              "strength": 0.8, "start_percent": 0.0, "end_percent": 1.0}}
        pos, neg = ["31", 0], ["31", 1]
    f["40"] = {"class_type": "LoadImage", "inputs": {"image": referencia}}
    con_cara = _faceid(f, modelo_sd, ["40", 0], rec, xl) if rec.get("usar_faceid", True) else None
    if con_cara is not None:   # misma cara que la original
        modelo_sd = con_cara
    elif ipa and rec.get("vision"):
        f["41"] = {"class_type": "IPAdapterModelLoader", "inputs": {"ipadapter_file": ipa}}
        f["42"] = {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": rec["vision"]}}
        f["43"] = {"class_type": "IPAdapterAdvanced",
                   "inputs": {"model": modelo_sd, "ipadapter": ["41", 0], "image": ["40", 0], "clip_vision": ["42", 0],
                              "weight": 0.8, "weight_type": "style transfer", "combine_embeds": "concat",
                              "start_at": 0.0, "end_at": 1.0, "embeds_scaling": "V only"}}
        modelo_sd = ["43", 0]
    pasos, inicio = pasos_krita(float(fuerza), est["pasos"], est["pasos_minimos"])   # como Krita AI
    f["6"] = {"class_type": "KSamplerAdvanced",
              "inputs": {"model": modelo_sd, "positive": pos, "negative": neg, "latent_image": ["3", 0],
                         "add_noise": "enable", "noise_seed": semilla, "steps": pasos, "cfg": est["cfg"],
                         "sampler_name": est["sampler"], "scheduler": est["scheduler"], "start_at_step": inicio,
                         "end_at_step": 10000, "return_with_leftover_noise": "disable"}}
    f["7"] = {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}}
    f["8"] = {"class_type": "PreviewImage", "inputs": {"images": ["7", 0]}}
    return f


# ---------------------------------------------------------------- Base con un estilo de Krita AI
def _carpeta_krita():
    return os.path.join(os.environ.get("APPDATA", ""), "krita")


def _ajustes_krita_ai():
    try:
        with open(os.path.join(_carpeta_krita(), "ai_diffusion", "settings.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def estilos_krita():
    """{nombre: datos} de los estilos de Krita AI Diffusion: los tuyos (…/krita/ai_diffusion/styles) y,
    si Krita AI los muestra, los que trae de serie (…/pykrita/ai_diffusion/styles)."""
    carpetas = [os.path.join(_carpeta_krita(), "ai_diffusion", "styles")]
    if _ajustes_krita_ai().get("show_builtin_styles", True):
        carpetas.append(os.path.join(_carpeta_krita(), "pykrita", "ai_diffusion", "styles"))
    estilos = {}
    for carpeta in carpetas:
        try:
            archivos = sorted(os.listdir(carpeta))
        except OSError:
            continue
        for f in archivos:
            if f.endswith(".json"):
                try:
                    with open(os.path.join(carpeta, f), encoding="utf-8") as fh:
                        d = json.load(fh)
                except (OSError, ValueError):
                    continue
                nombre = d.get("name") or f[:-5]
                if d.get("checkpoints") and nombre not in estilos:
                    estilos[nombre] = dict(d, _archivo=f)
    return estilos


def seleccion_krita():
    """Cómo trata Krita AI la selección al generar (en %, como en sus ajustes): ampliar, difuminar, margen de
    contexto alrededor y transición mínima en píxeles."""
    a = _ajustes_krita_ai()
    def num(k, d):
        try:
            return float(a.get(k, d))
        except (TypeError, ValueError):
            return d
    return {"crecer": num("selection_grow_offset", 5), "difuminar": num("selection_feather", 5),
            "margen": num("selection_padding", 7), "transicion": num("selection_min_transition", 40)}


def estilo_krita_activo():
    """El estilo que estás usando en Krita AI (el más reciente); si no se sabe, el primero que haya."""
    estilos = estilos_krita()
    for f in _ajustes_krita_ai().get("recent_styles") or []:
        for nombre, d in estilos.items():
            if d["_archivo"] == f:
                return nombre
    return next(iter(estilos), "")


def _samplers_krita():
    ruta = os.path.join(_carpeta_krita(), "pykrita", "ai_diffusion", "presets", "samplers.json")
    try:
        with open(ruta, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def ajustes_estilo(nombre, modelos=None):
    """Lo que usa Krita AI con ese estilo: modelo, sampler, pasos, CFG, textos y resolución. None si no existe.
    Con «modelos» (los del servidor), como Krita AI: el primero de los del estilo que esté instalado."""
    d = estilos_krita().get(nombre)
    if d is None:
        return None
    smp = _samplers_krita().get(d.get("sampler", ""), {})
    modelo = next((m for m in d["checkpoints"] if modelos is None or m in modelos), d["checkpoints"][0])
    return {"modelo": modelo, "pasos_minimos": int(smp.get("minimum_steps") or 0),
            "sampler": smp.get("sampler", "dpmpp_2m"), "scheduler": smp.get("scheduler", "karras"),
            "pasos": int(d.get("sampler_steps") or smp.get("steps") or 20),
            "cfg": float(d.get("cfg_scale") or smp.get("cfg") or 5.0),
            "positivo": d.get("style_prompt") or "{prompt}", "negativo": d.get("negative_prompt") or "",
            "rescale": float(d.get("rescale_cfg") or 0.0),
            "resolucion": int(d.get("preferred_resolution") or 0)}


def tamano_modelo(ancho, alto, sdxl, preferida=0):
    """Como Krita AI: escala la zona para que tenga los píxeles con los que trabaja bien el modelo."""
    if preferida:
        minimo = maximo = preferida ** 2
    elif sdxl:
        minimo, maximo = 800 ** 2, 1024 ** 2
    else:
        minimo, maximo = 512 ** 2, 512 * 768
    px = float(ancho * alto)
    esc = math.sqrt(minimo / px) if px < minimo else (math.sqrt(maximo / px) if px > maximo else 1.0)
    return max(64, round(ancho * esc / 8) * 8), max(64, round(alto * esc / 8) * 8)


def _texto_estilo(plantilla, texto):
    t = re.sub(r"\{\(?prompt\)?\}", lambda _m: texto, plantilla) if "prompt" in plantilla else plantilla + ", " + texto
    return re.sub(r"<[^>]*>", "", t).replace(", ,", ",").strip(" ,")   # los <lora:…> de Krita AI no se usan aquí


def variantes_krita(ancho, alto):
    """Cuántas caras saca Krita AI de una vez (compute_batch_size con su ajuste «batch_size»).
    En SD 1.5 suelen salir varias; en XL, al trabajar a más resolución, normalmente una."""
    try:
        maximo = int(_ajustes_krita_ai().get("batch_size", 4))
    except (ValueError, TypeError):
        maximo = 4
    return max(1, min(maximo, 512 * 512 * maximo // max(1, ancho * alto)))


def pasos_krita(fuerza, pasos, minimos=0):
    """Igual que Krita AI (apply_strength): (pasos totales, paso en el que empieza)."""
    inicio = round(pasos * (1 - fuerza))
    if minimos and pasos - inicio < minimos:
        pasos = math.floor(minimos / fuerza)
        inicio = pasos - minimos
    return pasos, inicio


def flujo_base(imagen, est, fuerza, texto, semilla=1, negativo="", variantes=3, rec=None, referencia=None, guia=None):
    """Refinado de la cara como lo hace Krita AI con un estilo: sus pasos, sampler, CFG y textos, a la
    resolución del modelo, y todas las variantes en una sola tanda. FaceID usa como cara de referencia
    «referencia» (otra imagen subida) o, si no se da, la propia imagen."""
    f = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": est["modelo"]}},
        "2": {"class_type": "LoadImage", "inputs": {"image": imagen}},
        "3": {"class_type": "VAEEncode", "inputs": {"pixels": ["2", 0], "vae": ["1", 2]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": _texto_estilo(est["positivo"], texto)}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1],
                                                         "text": ", ".join(x for x in (est["negativo"].strip(" ,"), negativo.strip(" ,")) if x)}},
    }
    modelo = ["1", 0]
    if est["rescale"] > 0:
        f["9"] = {"class_type": "RescaleCFG", "inputs": {"model": modelo, "multiplier": est["rescale"]}}
        modelo = ["9", 0]
    if guia == "reference" and rec and referencia:   # como la capa «Reference» de Krita AI: IP-Adapter normal
        xl = es_sdxl(est["modelo"])
        ipa = rec.get("ipa_xl") if xl else rec.get("ipa")
        if ipa and rec.get("vision"):
            f["40"] = {"class_type": "LoadImage", "inputs": {"image": referencia}}
            f["41"] = {"class_type": "IPAdapterModelLoader", "inputs": {"ipadapter_file": ipa}}
            f["42"] = {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": rec["vision"]}}
            f["43"] = {"class_type": "IPAdapterAdvanced",
                       "inputs": {"model": modelo, "ipadapter": ["41", 0], "image": ["40", 0], "clip_vision": ["42", 0],
                                  "weight": 0.8, "weight_type": "linear", "combine_embeds": "concat",
                                  "start_at": 0.0, "end_at": 1.0, "embeds_scaling": "V only"}}
            modelo = ["43", 0]
    elif rec and rec.get("usar_faceid", True):   # que la cara refinada siga siendo la misma persona (capa «Face»)
        if referencia:
            f["40"] = {"class_type": "LoadImage", "inputs": {"image": referencia}}
        con_cara = _faceid(f, modelo, ["40" if referencia else "2", 0], rec, es_sdxl(est["modelo"]))
        if con_cara is not None:
            modelo = con_cara
    pasos, inicio = pasos_krita(float(fuerza), est["pasos"], est["pasos_minimos"])
    f["10"] = {"class_type": "RepeatLatentBatch", "inputs": {"samples": ["3", 0], "amount": int(variantes)}}
    f["6"] = {"class_type": "KSamplerAdvanced",
              "inputs": {"model": modelo, "positive": ["4", 0], "negative": ["5", 0], "latent_image": ["10", 0],
                         "add_noise": "enable", "noise_seed": semilla, "steps": pasos, "cfg": est["cfg"],
                         "sampler_name": est["sampler"], "scheduler": est["scheduler"], "start_at_step": inicio,
                         "end_at_step": 10000, "return_with_leftover_noise": "disable"}}
    f["7"] = {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}}
    f["8"] = {"class_type": "PreviewImage", "inputs": {"images": ["7", 0]}}
    return f


# ---------------------------------------------------------------- dónde guardar
def ruta_galeria_ajustes():
    return os.path.join(os.environ.get("APPDATA", ""), "krita", "galeria_referencias.json")


def galeria_instalada():
    return os.path.isfile(os.path.join(os.environ.get("APPDATA", ""), "krita", "pykrita",
                                       "galeria_referencias", "galeria.py"))


def kriton_instalado():
    """Kriton Video Editor usa las bocas y los giros de «Preparar para animar…»: sin él, ese botón no sale."""
    return os.path.isfile(os.path.join(_carpeta_krita(), "pykrita", "animador", "__init__.py"))


def galeria_activa():
    """(nombre, carpeta) de la galería activa del plugin Galería de referencias, sin importarlo:
    se lee su archivo de ajustes. ("", "") si no está o no tiene galería."""
    try:
        with open(ruta_galeria_ajustes(), encoding="utf-8") as fh:
            datos = json.load(fh)
    except (OSError, ValueError):
        return "", ""
    activa = datos.get("galeria_activa", "")
    for g in datos.get("galerias") or []:
        if isinstance(g, dict) and g.get("nombre") == activa and isinstance(g.get("carpeta"), str):
            return activa, g["carpeta"]
    carpeta = datos.get("carpeta", "")   # versiones de la galería con una sola carpeta
    return (os.path.basename(carpeta), carpeta) if isinstance(carpeta, str) and carpeta else ("", "")
