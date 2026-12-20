"""Textos y preferencias de Expresiones.

Cada archivo de la carpeta «idiomas» (es.json, en.json…) es una lista de {identificador: texto}. Para añadir
un idioma basta con copiar en.json, renombrarlo (fr.json…) y traducir los textos de la derecha.
Las preferencias se guardan en un archivo propio (…/krita/expresiones.json).
"""
import json
import os
import weakref

CARPETA_IDIOMAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "idiomas")
RUTA_AJUSTES = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                            "expresiones.json")
_IDIOMA = None
PANELES = weakref.WeakSet()   # paneles abiertos: se retraducen al cambiar de idioma


def _leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def leer_ajuste(clave, defecto=""):
    valor = _leer(RUTA_AJUSTES).get(clave)
    return defecto if valor is None else valor


def guardar_ajuste(clave, valor):
    datos = _leer(RUTA_AJUSTES)
    datos[clave] = valor
    try:
        with open(RUTA_AJUSTES, "w", encoding="utf-8") as fh:
            json.dump(datos, fh, ensure_ascii=False, indent=4)
    except OSError:
        pass


def _normalizar(codigo):
    return str(codigo).strip().lower().replace("-", "_")


def idiomas_disponibles():
    """{código: nombre visible} de los archivos de la carpeta de idiomas."""
    res = {}
    try:
        archivos = sorted(os.listdir(CARPETA_IDIOMAS))
    except OSError:
        return res
    for archivo in archivos:
        if archivo.lower().endswith(".json"):
            codigo = _normalizar(archivo[:-5])
            res[codigo] = _leer(os.path.join(CARPETA_IDIOMAS, archivo)).get("_language", codigo)
    return res


def idiomas_de_krita():
    """Idiomas de la interfaz de Krita por orden de preferencia (Krita puede estar en otro idioma que Windows)."""
    lista = []
    try:
        from PyQt5.QtCore import QLocale, QSettings, QStandardPaths
        config = QStandardPaths.writableLocation(QStandardPaths.GenericConfigLocation)
        valor = QSettings(os.path.join(config, "klanguageoverridesrc"), QSettings.IniFormat).value("Language/krita", "")
        if isinstance(valor, (list, tuple)):
            valor = ":".join(valor)
        lista += [v for v in str(valor or "").split(":") if v]
        lista += [v for v in os.environ.get("LANGUAGE", "").split(":") if v]
        lista.append(QLocale().name())
        lista += list(QLocale.system().uiLanguages())
    except Exception:  # noqa: BLE001 — sin Qt
        lista += [v for v in os.environ.get("LANGUAGE", "").split(":") if v]
    return lista


def codigo_idioma():
    disponibles = idiomas_disponibles()
    manual = leer_ajuste("idioma", "")
    for candidato in ([manual] if manual else []) + idiomas_de_krita():
        c = _normalizar(candidato)
        for prueba in (c, c.split("_")[0]):
            if prueba in disponibles:
                return prueba
    return "en" if "en" in disponibles else "es"


def idioma():
    """{"codigo", "textos"} del idioma activo. Lo que falte en un archivo incompleto sale en inglés."""
    global _IDIOMA
    if _IDIOMA is None:
        codigo = codigo_idioma()
        textos = {}
        for c in ("es", "en", codigo):              # el último manda
            datos = _leer(os.path.join(CARPETA_IDIOMAS, c + ".json"))
            textos.update({k: v for k, v in datos.items() if not k.startswith("_") and isinstance(v, str)})
        _IDIOMA = {"codigo": codigo, "textos": textos}
    return _IDIOMA


def cambiar(codigo):
    """Guarda el idioma elegido ("" = automático) y retraduce los paneles abiertos."""
    global _IDIOMA
    guardar_ajuste("idioma", codigo)
    _IDIOMA = None
    for panel in list(PANELES):
        try:
            panel.retraducir()
        except RuntimeError:   # panel ya cerrado por Krita
            PANELES.discard(panel)


def t(clave, **datos):
    """Texto traducido; los {nombre} del texto se rellenan con «datos»."""
    texto = idioma()["textos"].get(clave, clave)
    if datos:
        try:
            return texto.format(**datos)
        except (KeyError, IndexError, ValueError):
            return texto
    return texto
