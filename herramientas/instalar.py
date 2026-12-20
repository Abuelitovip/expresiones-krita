"""Instalador de "Expresiones (LivePortrait)" para Krita.  /  Installer for "Expressions (LivePortrait)" for Krita.

Copia el plugin a la carpeta de plugins de Python de Krita y lo activa. No toca el plugin
AI Diffusion ni descarga nada: solo comprueba si el servidor tiene Advanced LivePortrait.
Los mensajes salen en español si Windows está en español, y si no en inglés.

Uso / usage:  python instalar.py [--desinstalar] [--probar] [--krita-datos RUTA] [--kritarc RUTA]
"""

import argparse
import ctypes
import datetime
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent  # carpeta del paquete
APPDATA = Path(os.environ.get("APPDATA", ""))
LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", ""))
NOMBRE = "expresiones"
CLAVE = f"enable_{NOMBRE}"

sys.dont_write_bytecode = True   # no dejar __pycache__ en el paquete
sys.path.insert(0, str(HERE / "plugin" / NOMBRE))
import nucleo  # noqa: E402  (solo biblioteca estándar: sirve fuera de Krita)


def _windows_en_espanol():
    try:
        return ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x0A
    except Exception:
        return True


ES = _windows_en_espanol()


def say(es="", en=None):
    """Escribe el mensaje en español, o en inglés si Windows no está en español."""
    print(es if ES or en is None else en, flush=True)


def krita_running():
    if os.name != "nt":
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq krita.exe"], capture_output=True, text=True).stdout
        return "krita.exe" in out.lower()
    except Exception:
        return False


def activar(kritarc: Path, valor: bool, probar: bool):
    """Pone enable_expresiones=true/false en la sección [python] de kritarc."""
    linea = f"{CLAVE}={'true' if valor else 'false'}"
    if not kritarc.exists():
        say(f"AVISO: no encuentro {kritarc} (¿Krita no se ha abierto nunca?).",
            f"WARNING: {kritarc} not found (has Krita never been opened?).")
        say("Actívalo a mano: Preferencias > Configurar Krita > Gestor de complementos de Python > Expresiones.",
            "Enable it by hand: Settings > Configure Krita > Python Plugin Manager > Expresiones.")
        return
    texto = kritarc.read_text(encoding="utf-8-sig", errors="surrogateescape")
    if re.search(rf"^{CLAVE}=", texto, flags=re.M):
        nuevo = re.sub(rf"^{CLAVE}=.*$", linea, texto, flags=re.M)
    elif re.search(r"^\[python\]\s*$", texto, flags=re.M):
        nuevo = re.sub(r"^(\[python\]\s*)$", rf"\1\n{linea}", texto, count=1, flags=re.M)
    else:
        nuevo = texto.rstrip("\n") + f"\n\n[python]\n{linea}\n"
    if nuevo == texto:
        say(f"Krita: el complemento ya estaba {'activado' if valor else 'desactivado'}.",
            f"Krita: the plugin was already {'enabled' if valor else 'disabled'}.")
        return
    if probar:
        say(f"Krita: se {'activaría' if valor else 'desactivaría'} el complemento en {kritarc}",
            f"Krita: the plugin would be {'enabled' if valor else 'disabled'} in {kritarc}")
        return
    copia = kritarc.with_name(kritarc.name + f".antes_{NOMBRE}")
    shutil.copy2(kritarc, copia)
    kritarc.write_text(nuevo, encoding="utf-8", errors="surrogateescape", newline="")
    say(f"Krita: complemento {'activado' if valor else 'desactivado'} (copia de la configuración: {copia.name}).",
        f"Krita: plugin {'enabled' if valor else 'disabled'} (settings backup: {copia.name}).")


NODO_CARAS = "krita_face_boxes"   # el mismo nodo que instala «Refinar caras»: si ya está, no se toca
URL_LIVEPORTRAIT = "https://github.com/PowerHouseMan/ComfyUI-AdvancedLivePortrait/archive/refs/heads/main.zip"
URL_YOLO = "https://huggingface.co/Bingsu/adetailer/resolve/main/face_yolov8n.pt"


def preguntar(es, en):
    """Sí/no en la consola. Sin consola (instalación automática) es «no»: nunca se descarga sin preguntar."""
    if not sys.stdin or not sys.stdin.isatty():
        return False
    try:
        r = input((es if ES else en) + (" [s/N] " if ES else " [y/N] ")).strip().lower()
    except EOFError:
        return False
    return r in ("s", "si", "sí", "y", "yes")


def descargar(url, destino):
    import urllib.request
    say(f"  Descargando {url} …", f"  Downloading {url} …")
    tmp = Path(str(destino) + ".part")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as fh:
        shutil.copyfileobj(r, fh)
    tmp.replace(destino)


def python_servidor(base):
    for p in (base / "venv" / "Scripts" / "python.exe", base / "python" / "python.exe", base / "venv" / "bin" / "python"):
        if p.exists():
            return p
    return None


def tiene_paquete(py, paquete):
    if py is None:
        return True   # no se puede comprobar: no se molesta
    return subprocess.run([str(py), "-c", "import " + paquete], capture_output=True).returncode == 0


def pip_install(base, py, args):
    """Instala con el pip del servidor (o con uv, que es lo que usa AI Diffusion)."""
    uv = base / "uv" / "uv.exe"
    ordenes = [[str(py), "-m", "pip", "install"] + args]
    if uv.exists():
        ordenes.append([str(uv), "pip", "install", "--python", str(py)] + args)
    for orden in ordenes:
        if subprocess.run(orden).returncode == 0:
            return True
    return False


def comprobar_servidor(probar):
    """Todo lo que usa el plugin en el servidor de AI Diffusion: lo que falta y se puede instalar, se ofrece
    (preguntando antes de descargar nada); lo que instala AI Diffusion, se explica cómo conseguirlo."""
    say("")
    base = Path(nucleo.config_ai()[0] or "")
    comfy = base / "ComfyUI" if (base / "ComfyUI" / "custom_nodes").exists() else base
    if not (comfy / "custom_nodes").exists():
        say("Servidor: no encuentro el servidor local de AI Diffusion; no puedo comprobar ni instalar lo que usa.",
            "Server: the local AI Diffusion server was not found; can't check or install what it uses.")
        say("  El panel necesita Krita AI Diffusion con su servidor (o un ComfyUI con Advanced LivePortrait).",
            "  The panel needs Krita AI Diffusion with its server (or a ComfyUI with Advanced LivePortrait).")
        return
    say(f"Servidor: {base}", f"Server: {base}")
    nodos = comfy / "custom_nodes"
    py = python_servidor(base)
    cambiado = False

    # 1) Advanced LivePortrait: imprescindible (gestos)
    if nucleo.nodo_en_disco():
        say("  ✓ Advanced LivePortrait (gestos): instalado.", "  ✓ Advanced LivePortrait (gestures): installed.")
    else:
        say("  ✗ Advanced LivePortrait (gestos): NO está. Sin él el panel no funciona.",
            "  ✗ Advanced LivePortrait (gestures): MISSING. The panel doesn't work without it.")
        if not probar and preguntar("    ¿Lo descargo de GitHub y lo instalo ahora?", "    Download it from GitHub and install it now?"):
            import zipfile
            zip_ = nodos / "_liveportrait.zip"
            try:
                descargar(URL_LIVEPORTRAIT, zip_)
                with zipfile.ZipFile(zip_) as z:
                    raiz = z.namelist()[0].split("/")[0]
                    z.extractall(nodos)
                (nodos / raiz).rename(nodos / "comfyui-advancedliveportrait")
                zip_.unlink()
                req = nodos / "comfyui-advancedliveportrait" / "requirements.txt"
                if py is not None and req.exists():
                    pip_install(base, py, ["-r", str(req)])
                say("    Instalado. Sus modelos se descargan solos la primera vez que generes un gesto.",
                    "    Installed. Its models download by themselves the first time you generate a gesture.")
                cambiado = True
            except Exception as e:
                say(f"    No se pudo: {e}\n    Instálalo con ComfyUI Manager o desde {nucleo.REPO_NODO}",
                    f"    Failed: {e}\n    Install it with ComfyUI Manager or from {nucleo.REPO_NODO}")
        else:
            say(f"    Instálalo con ComfyUI Manager o desde {nucleo.REPO_NODO}",
                f"    Install it with ComfyUI Manager or from {nucleo.REPO_NODO}")

    # 2) Paquete ultralytics (lo usan LivePortrait y el detector de caras)
    if not tiene_paquete(py, "ultralytics"):
        say("  ✗ Paquete de Python «ultralytics» (detectar caras): falta en el servidor.",
            "  ✗ Python package «ultralytics» (face detection): missing on the server.")
        if not probar and preguntar("    ¿Lo instalo ahora con pip?", "    Install it now with pip?"):
            if pip_install(base, py, ["ultralytics"]):
                say("    Instalado.", "    Installed.")
                cambiado = True
    else:
        say("  ✓ Paquete «ultralytics»: instalado.", "  ✓ Package «ultralytics»: installed.")

    # 3) Detector de caras (YOLO): opcional, para «Aplicar base» con selecciones grandes
    destino = nodos / NODO_CARAS
    modelo = comfy / "models" / "ultralytics" / "face_yolov8n.pt"
    if destino.exists() and modelo.exists():
        say("  ✓ Detector de caras (YOLO): instalado.", "  ✓ Face detector (YOLO): installed.")
    else:
        say("  · Detector de caras (YOLO): no está. Es opcional: hace que «Aplicar base» funcione con selecciones\n"
            "    grandes (cuerpo entero); sin él, selecciona ajustado a la cara.",
            "  · Face detector (YOLO): not installed. Optional: lets «Apply base» work with large selections\n"
            "    (whole body); without it, select tight to the face.")
        if not probar and preguntar("    ¿Lo instalo ahora? (descarga el modelo face_yolov8n.pt, unos 6 MB)",
                                    "    Install it now? (downloads the face_yolov8n.pt model, about 6 MB)"):
            try:
                if not modelo.exists():
                    modelo.parent.mkdir(parents=True, exist_ok=True)
                    descargar(URL_YOLO, modelo)
                if not destino.exists():
                    shutil.copytree(HERE / "nodo_comfyui" / NODO_CARAS, destino, ignore=shutil.ignore_patterns("__pycache__"))
                say("    Instalado.", "    Installed.")
                cambiado = True
            except Exception as e:
                say(f"    No se pudo: {e}", f"    Failed: {e}")

    # 4) Retoque con IA: modelos y FaceID los instala AI Diffusion (no se tocan aquí)
    modelos = [base / "models", comfy / "models"]
    def hay(sub, filtro):
        return any(f for m in modelos if (m / sub).exists() for f in os.listdir(m / sub) if filtro(f.lower()))
    if hay("checkpoints", lambda f: f.endswith((".safetensors", ".ckpt"))):
        say("  ✓ Modelos de imagen (retoque con IA, Base): instalados.", "  ✓ Image models (AI retouch, Base): installed.")
    else:
        say("  · Modelos de imagen: no hay. Solo hacen falta para la IA (retoque, Base, Aplicar base).\n"
            "    Se instalan desde Krita AI Diffusion > Configurar > Conexión.",
            "  · Image models: none. Only needed for AI (retouch, Base, Apply base).\n"
            "    Install them from Krita AI Diffusion > Configure > Connection.")
    faceid = hay("ipadapter", lambda f: "faceid" in f)
    insight = any((m / "insightface" / "models" / "buffalo_l").exists() for m in modelos)
    if faceid and insight:
        say("  ✓ FaceID (mantener la misma cara con IA): instalado.", "  ✓ FaceID (keep the same face with AI): installed.")
    else:
        say("  · FaceID (mantener la misma cara con IA): no está. Es opcional; se instala desde Krita AI Diffusion >\n"
            "    Configurar > Conexión > paquete «Face».",
            "  · FaceID (keep the same face with AI): not installed. Optional; install it from Krita AI Diffusion >\n"
            "    Configure > Connection > «Face» package.")

    # 5) Galería de referencias: opcional
    if nucleo.galeria_instalada():
        say("  ✓ Galería de referencias: instalada.", "  ✓ Reference Gallery: installed.")
    else:
        say(f"  · Galería de referencias: no está. Opcional; sin ella se guarda en una carpeta propia.\n"
            f"    {nucleo.REPO_GALERIA}",
            f"  · Reference Gallery: not installed. Optional; without it, images go to your own folder.\n"
            f"    {nucleo.REPO_GALERIA}")
    if cambiado:
        say("  Reinicia el servidor de AI Diffusion (o Krita) para que use lo nuevo.",
            "  Restart the AI Diffusion server (or Krita) so it uses the new parts.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--desinstalar", action="store_true")
    ap.add_argument("--probar", action="store_true", help="solo comprobar, sin cambiar nada / only check")
    ap.add_argument("--krita-datos", default=str(APPDATA / "krita"), help="carpeta de recursos de Krita")
    ap.add_argument("--kritarc", default=str(LOCALAPPDATA / "kritarc"))
    ap.add_argument("--sin-comprobar-krita", action="store_true")
    args = ap.parse_args()
    if args.probar:
        say("=== Comprobar 'Expresiones' para Krita ===", "=== Check 'Expressions' for Krita ===")
    elif args.desinstalar:
        say("=== Desinstalar 'Expresiones' para Krita ===", "=== Uninstall 'Expressions' for Krita ===")
    else:
        say("=== Instalar 'Expresiones' para Krita ===", "=== Install 'Expressions' for Krita ===")

    datos = Path(args.krita_datos)
    pykrita = datos / "pykrita"
    if not datos.exists():
        say(f"ERROR: no encuentro la carpeta de Krita en {datos}", f"ERROR: Krita's folder not found at {datos}")
        say('Abre Krita una vez o indica la ruta con --krita-datos "RUTA\\krita".',
            'Open Krita once or give the path with --krita-datos "PATH\\krita".')
        return 1
    say(f"Carpeta de plugins de Krita: {pykrita}", f"Krita plugins folder: {pykrita}")
    if not (pykrita / "ai_diffusion" / "__init__.py").exists():
        say("AVISO: no encuentro el plugin Krita AI Diffusion. Expresiones usa su servidor: instálalo antes\n"
            "       (https://github.com/Acly/krita-ai-diffusion).",
            "WARNING: the Krita AI Diffusion plugin was not found. Expressions uses its server: install it first\n"
            "         (https://github.com/Acly/krita-ai-diffusion).")

    if not args.probar and not args.sin_comprobar_krita and krita_running():
        say("ERROR: Krita está abierto. Ciérralo del todo y vuelve a ejecutar esto.",
            "ERROR: Krita is open. Close it completely and run this again.")
        return 1

    destino = pykrita / NOMBRE
    escritorio = pykrita / f"{NOMBRE}.desktop"
    kritarc = Path(args.kritarc)

    if args.desinstalar:
        if args.probar:
            if destino.exists():
                say(f"Se borraría: {destino}", f"Would delete: {destino}")
            else:
                say("Se borraría: (nada, no está instalado)", "Would delete: (nothing, it is not installed)")
        else:
            if destino.exists():
                shutil.rmtree(destino)
            if escritorio.exists():
                escritorio.unlink()
            say(f"Plugin eliminado de {pykrita}", f"Plugin removed from {pykrita}")
        activar(kritarc, False, args.probar)
        say("")
        say("No se borran las imágenes que hayas guardado ni el nodo de LivePortrait del servidor.",
            "Your saved images and the server's LivePortrait node are not deleted.")
        return 0

    if args.probar:
        if destino.exists():
            say(f"Plugin: ya instalado, se actualizaría en {destino}", f"Plugin: already installed, would be updated in {destino}")
        else:
            say(f"Plugin: se instalaría en {destino}", f"Plugin: would be installed in {destino}")
    else:
        pykrita.mkdir(parents=True, exist_ok=True)
        copia = None
        if destino.exists():
            sello = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            copia = datos / "copias_plugin" / f"{NOMBRE}_antes_{sello}"
            copia.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(destino, copia, ignore=shutil.ignore_patterns("__pycache__"))
            shutil.rmtree(destino)
            say(f"Copia de la versión anterior: {copia}", f"Backup of the previous version: {copia}")
        shutil.copytree(HERE / "plugin" / NOMBRE, destino, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(HERE / "plugin" / f"{NOMBRE}.desktop", escritorio)
        if copia is not None:
            # idiomas que añadiste tú (fr.json…): se conservan; los que trae el paquete se actualizan
            propios = [f for f in (copia / "idiomas").glob("*.json") if not (destino / "idiomas" / f.name).exists()]
            for f in propios:
                shutil.copy2(f, destino / "idiomas" / f.name)
            if propios:
                nombres = ", ".join(f.name for f in propios)
                say(f"Idiomas añadidos por ti: conservados ({nombres}).", f"Languages you added: kept ({nombres}).")
        say(f"Plugin instalado en {destino}", f"Plugin installed in {destino}")
    activar(kritarc, True, args.probar)
    comprobar_servidor(args.probar)
    if not args.probar:
        say("")
        say("Listo. Abre Krita: el panel 'Expresiones' sale a la derecha (si no, Preferencias > Paneles > Expresiones).",
            "Done. Open Krita: the 'Expressions' panel appears on the right (if not, Settings > Dockers > Expressions).")
        aviso_windows()
    return 0


def aviso_windows():
    """Ventana de aviso de Windows al terminar: cómo activar el complemento si Krita lo deja desmarcado."""
    if ES:
        titulo = "Expresiones para Krita: instalado"
        texto = ("El complemento se ha instalado.\n\n"
                 "Si al abrir Krita no ves el panel en Preferencias > Paneles > Expresiones, actívalo así:\n\n"
                 "1. Preferencias > Configurar Krita > Gestor de complementos de Python.\n"
                 "2. Marca «Expresiones (LivePortrait)» y pulsa Aceptar.\n"
                 "3. Cierra Krita y vuelve a abrirlo.\n"
                 "4. Abre el panel en Preferencias > Paneles > Expresiones.")
    else:
        titulo = "Expressions for Krita: installed"
        texto = ("The plugin has been installed.\n\n"
                 "If after opening Krita you can't see the panel in Settings > Dockers > Expressions, enable it:\n\n"
                 "1. Settings > Configure Krita > Python Plugin Manager.\n"
                 "2. Tick \"Expresiones (LivePortrait)\" and click OK.\n"
                 "3. Close Krita and open it again.\n"
                 "4. Open the panel from Settings > Dockers > Expressions.")
    try:
        # MB_OK | MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST
        ctypes.windll.user32.MessageBoxW(None, texto, titulo, 0x0 | 0x30 | 0x10000 | 0x40000)
    except Exception:
        pass


if __name__ == "__main__":
    sys.exit(main())
