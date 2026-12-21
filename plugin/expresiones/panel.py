"""Panel «Expresiones» para Krita: cambia boca, ojos, cejas y giro de cabeza de una cara con Advanced
LivePortrait (nodo Expression Editor) en el servidor de Krita AI Diffusion, sin usar el modo de flujos
personalizados. Puede guardar los gestos en la galería activa de «Galería de referencias» o en una carpeta propia.
"""
import hashlib
import html
import json
import os

from krita import DockWidget, DockWidgetFactory, DockWidgetFactoryBase, Krita  # type: ignore
from PyQt5.QtCore import QBuffer, QByteArray, QRect, QFileSystemWatcher, QIODevice, QPointF, QRectF, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                             QFrame, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMenu, QMessageBox, QScrollArea, QSizePolicy,
                             QSlider, QStackedWidget, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from . import nucleo
from .idiomas import CARPETA_IDIOMAS, PANELES, cambiar, guardar_ajuste, idiomas_disponibles, leer_ajuste, t

NO_VALIDOS = '<>:"/\\|?*'


def limpiar_nombre(texto):
    limpio = "".join("_" if (c in NO_VALIDOS or ord(c) < 32) else c for c in texto)
    return limpio.strip().rstrip(". ")


def png_de(img):
    datos = QByteArray()
    buf = QBuffer(datos)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(datos)


def margen_de(img, proporcion):
    return int(max(img.width(), img.height()) * proporcion)


def sobre_blanco(img, m):
    """Copia sin transparencia (fondo blanco) y con margen alrededor: LivePortrait encuentra mejor la cara así,
    y si la cara está pegada al borde (pelo arriba), al girar la cabeza no se corta lo que queda fuera."""
    plano = QImage(img.width() + 2 * m, img.height() + 2 * m, QImage.Format_RGB32)
    plano.fill(Qt.white)
    p = QPainter(plano)
    p.drawImage(m, m, img)
    p.end()
    return plano


def con_alfa_de(resultado, origen):
    """El nodo devuelve la imagen sin transparencia: se le devuelve la forma (alfa) de la original."""
    res = resultado.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    if origen is not None and origen.hasAlphaChannel() and origen.size() == res.size():
        p = QPainter(res)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.drawImage(0, 0, origen)
        p.end()
    return res


def capturar(doc):
    """Imagen visible del documento: el recuadro de la selección (con su forma) o el lienzo completo.
    Devuelve (imagen, x, y, origen) o (None, 0, 0, origen)."""
    sel = doc.selection()
    if sel is not None and sel.width() > 0 and sel.height() > 0:
        x0, y0 = max(0, sel.x()), max(0, sel.y())
        x1, y1 = min(doc.width(), sel.x() + sel.width()), min(doc.height(), sel.y() + sel.height())
        origen = t("from_selection")
    else:
        sel = None
        x0, y0, x1, y1 = 0, 0, doc.width(), doc.height()
        origen = t("from_canvas")
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return None, 0, 0, origen
    doc.waitForDone()
    img = doc.projection(x0, y0, w, h)
    if img is None or img.isNull():
        return None, 0, 0, origen
    img = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    if sel is not None:
        mascara = QImage(sel.pixelData(x0, y0, w, h).data(), w, h, w, QImage.Format_Alpha8).copy()
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.drawImage(0, 0, mascara)
        p.end()
    return img, x0, y0, origen


class Trabajo(QThread):
    """Genera en segundo plano una lista de gestos [(categoría, nombre, valores)] a partir de la cara base."""
    imagen = pyqtSignal(int, object)      # índice de la tarea, QImage del tamaño de la cara base (sin alfa)
    progreso = pyqtSignal(int, int)
    fallo = pyqtSignal(str, str)          # tipo (server, node, error), detalle
    aviso = pyqtSignal(str)               # texto de estado (p. ej. «retocando…»)

    def __init__(self, base, margen, tareas, retoque=None, cara_base=None, contexto=None, alrededor=None):
        super().__init__()
        self.contexto = contexto   # «Aplicar base»: (lienzo alrededor del recorte, x, y del recorte en él, forma)
        self.tareas, self.retoque, self.alto = tareas, retoque, False
        self.base, self.margen = base, margen
        self.cara_base = cara_base   # «Aplicar base»: la cara base que sustituye a la del recorte
        # Con margen alrededor para que al girar la cabeza no se corte; el margen es lo que hay en el lienzo
        # alrededor del recorte (si se puede leer), no blanco, para que al girar no entren bordes blancos.
        self.png = png_de(alrededor if alrededor is not None else sobre_blanco(base, margen))

    def run(self):
        comfy = nucleo.Comfy()
        try:
            if not comfy.vivo():
                self.fallo.emit("server", comfy.url)
                return
            if not comfy.tiene_nodo():
                self.fallo.emit("node", "")
                return
            rec = None
            if self.retoque:
                rec = nucleo.recursos_retoque(comfy)
                if not rec["modelos"]:
                    self.fallo.emit("error", t("err_no_models"))
                    return
            # El nombre depende del contenido: con la misma cara, ComfyUI reutiliza lo ya calculado (más rápido).
            nombre = comfy.subir_imagen(self.png, "expresiones_%s.png" % hashlib.md5(self.png).hexdigest()[:16])
            m, w, h = self.margen, self.base.width(), self.base.height()
            if self.cara_base is not None:
                self._aplicar_base(comfy, nombre, rec)
                return
            for i, (_cat, _nom, valores) in enumerate(self.tareas):
                if self.alto:
                    return
                self.progreso.emit(i, len(self.tareas))
                datos = comfy.ejecutar(nucleo.flujo_expresion(nombre, valores), "3", alto=lambda: self.alto)
                if datos is None:
                    return
                img = QImage.fromData(datos, "PNG")
                if img.isNull():
                    continue
                img = img.copy(m, m, w, h).convertToFormat(QImage.Format_RGB32)   # quita el margen añadido
                if self.retoque and self.retoque.get("estilo"):   # Base: varias variantes con el estilo de Krita AI
                    if not self._variantes_base(comfy, img):
                        return
                    continue
                if rec is not None:
                    self.aviso.emit(t("st_retouch"))
                    img = self._retocar(comfy, img, rec)
                    if img is None:
                        return
                self.imagen.emit(i, img)
        except nucleo.ErrorServidor as e:
            self.fallo.emit("error", str(e))
        except OSError as e:   # conexión cortada, servidor cerrado a medias…
            self.fallo.emit("server", "%s (%s)" % (comfy.url, e))

    def _variantes_base(self, comfy, img):
        """Refina la cara entera como Krita AI con el estilo elegido y emite cada variante (índice = variante)."""
        rec = nucleo.recursos_retoque(comfy)
        est = nucleo.ajustes_estilo(self.retoque["estilo"], rec["modelos"])
        if est is None:
            self.fallo.emit("error", t("err_no_style", name=self.retoque["estilo"]))
            return False
        if est["modelo"] not in rec["modelos"]:
            self.fallo.emit("error", t("err_style_model", name=self.retoque["estilo"], model=est["modelo"]))
            return False
        w, h = nucleo.tamano_modelo(img.width(), img.height(), nucleo.es_sdxl(est["modelo"]), est["resolucion"])
        datos = png_de(img.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        nombre = comfy.subir_imagen(datos, "expresiones_base_%s.png" % hashlib.md5(datos).hexdigest()[:16])
        total = nucleo.variantes_krita(w, h)   # las que sacaría Krita AI con tu configuración
        self.aviso.emit(t("st_base_variant", total=total))
        self.semilla = int.from_bytes(os.urandom(4), "little")
        self.datos_base = {"estilo": self.retoque["estilo"], "modelo": est["modelo"], "semilla": self.semilla,
                           "fuerza": self.retoque.get("fuerza", nucleo.BASE_FUERZA),
                           "texto": self.retoque.get("texto", ""), "tamano": "%dx%d" % (w, h)}

        def lanzar(r):
            flujo = nucleo.flujo_base(nombre, est, self.retoque.get("fuerza", nucleo.BASE_FUERZA),
                                      self.retoque.get("texto", ""), semilla=self.semilla,
                                      negativo=self.retoque.get("negativo", ""), variantes=total, rec=r)
            return comfy.ejecutar(flujo, "8", alto=lambda: self.alto, todas=True)
        res = sin_faceid_si_falla(lanzar, rec)
        if res is None:
            return False
        for v, datos_v in enumerate(res):
            nuevo = QImage.fromData(datos_v, "PNG")
            if not nuevo.isNull():
                self.imagen.emit(v, nuevo.scaled(img.size(), Qt.IgnoreAspectRatio,
                                                 Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB32))
        return True

    def _caja_cara(self, comfy, img):
        """QRect de la cara más grande de «img» (detector de caras del servidor) o None. Si no la encuentra,
        prueba otra vez con la imagen ampliada con margen: en un primer plano la cara llena todo y el
        detector no la ve."""
        caja = self._detectar_cara(comfy, img)
        if caja is None and img is not None and not img.isNull():
            m = max(img.width(), img.height()) // 2
            zona = QRect(-m, -m, img.width() + 2 * m, img.height() + 2 * m)
            caja = self._detectar_cara(comfy, ampliar_bordes(img.convertToFormat(QImage.Format_RGB32), zona))
            if caja is not None:
                caja = caja.translated(-m, -m)
        return caja

    def _detectar_cara(self, comfy, img):
        try:
            if nucleo.NODO_CARAS not in comfy.pedir("/object_info/" + nucleo.NODO_CARAS, timeout=20):
                return None
            png = png_de(img.convertToFormat(QImage.Format_RGB32))
            nombre = comfy.subir_imagen(png, "expresiones_%s.png" % hashlib.md5(png).hexdigest()[:16])
            datos = comfy.ejecutar(nucleo.flujo_cajas_caras(nombre), "3", alto=lambda: self.alto)
        except nucleo.ErrorServidor:
            return None
        if not datos:
            return None
        return caja_mayor(QImage.fromData(datos, "PNG"))

    def _aplicar_base(self, comfy, nombre, rec):
        """La cara base con la pose y el gesto del recorte, pegada con el borde difuminado; después la IA
        repinta la zona de la cara (limpia lo que LivePortrait emborrona al girar y funde el borde con lo de
        alrededor). Si el recuadro es más grande que la cara (cuerpo, fondo), solo se trabaja la zona de la cara."""
        completo = self.base.convertToFormat(QImage.Format_RGB32)
        def subir(im):
            png = png_de(im)
            return comfy.subir_imagen(png, "expresiones_%s.png" % hashlib.md5(png).hexdigest()[:16])
        metodo = (self.retoque or {}).get("metodo", "pegar")
        if metodo != "pegar":
            # «Face» / «Reference»: no se pega nada; la IA refina tu dibujo tal cual, con la base como
            # referencia de cara (IP-Adapter FaceID) o de aspecto (IP-Adapter), como esas capas de Krita AI.
            if rec is None:
                self.fallo.emit("error", t("err_no_models"))
                return
            img, w, h, caja = completo, completo.width(), completo.height(), None
            zona = QRect(0, 0, w, h)
        else:
            zona = QRect(0, 0, completo.width(), completo.height())
            caja = self._caja_cara(comfy, completo)
            ovalo, centro, escala = APLICAR_OVALO, (0.0, 0.0), (1.0, 1.0)
            f = 1.0
            if caja is not None:
                zona = zona_de_cara(caja, completo.width(), completo.height())
                # De la base solo la cara (no su pelo ni su fondo): un óvalo centrado en la cara y de su forma,
                # que llega hasta su borde (centrado en la zona, la boca y la barbilla quedaban a medio mezclar)
                # (algo más abajo y más alto que la caja: así la barbilla de la base entra entera y no quedan
                #  dos barbillas a medio mezclar cuando las caras tienen distinta proporción)
                centro = ((caja.center().x() - zona.x()) / (zona.width() / 2.0) - 1.0,
                          (caja.center().y() + caja.height() * 0.12 - zona.y()) / (zona.height() / 2.0) - 1.0)
                escala = (caja.width() / float(zona.width()), caja.height() * 1.2 / float(zona.height()))
                f = max(escala)
                ovalo = (0.75, 1.05)   # la cara entera, sin coger más de fuera; la transición la hace el refinado
            recorte = completo.copy(zona)
            w, h = recorte.width(), recorte.height()
            m = margen_de(recorte, self.margen / float(max(completo.width(), completo.height())))
            # La cara base con el mismo encuadre: su cara ocupa en su zona lo mismo que la del recorte en la suya
            caja_b = self._caja_cara(comfy, self.cara_base)
            fuente_b = self.cara_base
            if caja_b is not None:
                # Sin recortar a la imagen: si la base es un primer plano, se amplía con margen para que su cara
                # quede del mismo tamaño que la del recorte (si no, se estira y sale enorme y emborronada).
                if caja is not None:
                    # mismo encuadre que la zona del recorte (aunque esa se haya pegado al borde): misma escala y
                    # la cara en el mismo sitio, para que las dos caras coincidan
                    k = max(caja_b.width(), caja_b.height()) / float(max(caja.width(), caja.height()))
                    zb = QRect(int(caja_b.center().x() - (caja.center().x() - zona.x()) * k),
                               int(caja_b.center().y() - (caja.center().y() - zona.y()) * k),
                               int(zona.width() * k), int(zona.height() * k))
                else:
                    zb = zona_de_cara(caja_b, 10 ** 6, 10 ** 6, w / float(h), dentro=False)
                fuente_b = ampliar_bordes(self.cara_base.convertToFormat(QImage.Format_RGB32), zb)
                # El óvalo no pasa de donde la base tiene imagen de verdad (lo ampliado no sirve)
                bw, bh = self.cara_base.width(), self.cara_base.height()
                fx = min(-zb.x() + bw - zb.width() / 2.0, zb.width() / 2.0 + zb.x()) / (zb.width() / 2.0)
                fy = min(-zb.y() + bh - zb.height() / 2.0, zb.height() / 2.0 + zb.y()) / (zb.height() / 2.0)
                limite = max(0.15, min(fx, fy)) / f   # en las unidades del óvalo
                if limite < ovalo[1]:
                    ovalo = (min(ovalo[0], limite * 0.7), limite)
            base = cubrir(fuente_b, w, h)
            self.aviso.emit(t("st_apply_base"))
            crop = self.tareas[0][2].get("crop_factor", nucleo.CROP)
            flujo = nucleo.flujo_aplicar_base(subir(sobre_blanco(base, m)), subir(base), subir(recorte), crop)
            datos = comfy.ejecutar(flujo, "3", alto=lambda: self.alto, todas=True)
            if not datos:
                return None
            cara = QImage.fromData(datos[-1], "PNG")
            if cara.isNull():
                return None
            cara = cara.copy(m, m, w, h).convertToFormat(QImage.Format_RGB32)
            cara = igualar_color(cara, recorte, w, h)   # con el tono de piel del recorte (cuello, alrededor)
            # Solo la cara (un óvalo en el centro) es de la base: el pelo y lo que rodea al recorte se conservan,
            # y el paso entre las dos es un degradado ancho para que no se note el corte.
            img = mezclar(recorte, cara, mascara_ovalo(w, h, lambda r: 1 - suave(ovalo[0], ovalo[1], r),
                                                       centro=centro, escala=escala))
            if rec is None:
                todo = QImage(completo)
                p = QPainter(todo)
                p.drawImage(zona.topLeft(), img)
                p.end()
                self.imagen.emit(0, todo)
                return
        # Después, como hacerlo a mano en «Image Generation» de Krita AI con la selección: tu estilo, sin texto,
        # a la fuerza de «Aplicar base» (50 %), generando con lo que rodea a la selección a la vista (su margen de
        # contexto) y pegando con la selección ampliada y difuminada como en tus ajustes de Krita AI.
        if self.contexto is not None:
            lienzo, ox, oy, forma = self.contexto
            ox, oy = ox + zona.x(), oy + zona.y()
            if forma is not None and zona.size() != forma.size():
                forma = forma.copy(zona)
        else:
            lienzo, ox, oy, forma = img, 0, 0, None
        trabajo = QImage(lienzo).convertToFormat(QImage.Format_RGB32)
        capa = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        if forma is not None and forma.hasAlphaChannel():
            p = QPainter(capa)
            p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            p.drawImage(0, 0, forma)
            p.end()
        p = QPainter(trabajo)
        p.drawImage(ox, oy, capa)
        p.end()
        cw, ch = trabajo.width(), trabajo.height()
        masc = mascara_seleccion(cw, ch, ox, oy, w, h, forma, APLICAR_CRECER)
        est = nucleo.ajustes_estilo(self.retoque.get("estilo_ia", ""), rec["modelos"])
        if est is None:
            self.fallo.emit("error", t("err_no_style", name=self.retoque.get("estilo_ia", "")))
            return
        if est["modelo"] not in rec["modelos"]:
            self.fallo.emit("error", t("err_style_model", name=self.retoque.get("estilo_ia", ""), model=est["modelo"]))
            return
        w2, h2 = nucleo.tamano_modelo(cw, ch, nucleo.es_sdxl(est["modelo"]), est["resolucion"])
        nombre_ia = subir(trabajo.scaled(w2, h2, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        total = nucleo.variantes_krita(w2, h2)
        self.aviso.emit(t("st_apply_variants", total=total))
        semilla = int.from_bytes(os.urandom(4), "little")

        flujo = nucleo.flujo_base(nombre_ia, est, self.retoque.get("fuerza", nucleo.APLICAR_FUERZA),
                                  self.retoque.get("color_ojos", ""),   # sin texto, salvo el color de ojos elegido
                                  semilla=semilla, variantes=total,
                                  negativo=", ".join(x for x in (APLICAR_NEGATIVO, self.retoque.get("negativo", "")) if x),
                                  rec=rec if metodo != "pegar" else None, guia=metodo if metodo != "pegar" else None,
                                  referencia=subir(self.cara_base.convertToFormat(QImage.Format_RGB32))
                                  if metodo != "pegar" else None)
        res = comfy.ejecutar(flujo, "8", alto=lambda: self.alto, todas=True)
        if not res:
            return
        for v, datos_v in enumerate(res):   # solo dentro de la selección ampliada y difuminada (transparente fuera)
            nuevo = QImage.fromData(datos_v, "PNG")
            if not nuevo.isNull():
                nuevo = nuevo.scaled(cw, ch, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(
                    QImage.Format_ARGB32_Premultiplied)
                p = QPainter(nuevo)
                p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
                p.drawImage(0, 0, masc)
                p.end()
                self.imagen.emit(v, nuevo)

    def _retocar(self, comfy, img, rec, zona=None, referencia=None, pegar=True):
        if zona is None:
            zona = zona_cambiada(self.base, img)
        if zona is None:
            return img
        referencia = referencia if referencia is not None else self.base
        # El estilo de Krita AI elegido (modelo, sampler, pasos, CFG y textos); si no existe, los ajustes de siempre
        est = nucleo.ajustes_estilo(self.retoque.get("estilo_ia", ""), rec["modelos"])
        if est is None or est["modelo"] not in rec["modelos"]:
            modelos = rec["modelos"]
            est = nucleo.estilo_por_defecto(nucleo.RETOQUE_MODELO if nucleo.RETOQUE_MODELO in modelos else modelos[0])
        else:   # solo se refina: los textos del estilo no hacen falta, solo tu descripción
            est = dict(est, positivo="{prompt}", negativo=nucleo.estilo_por_defecto("")["negativo"])
        modelo = est["modelo"]
        minimo = nucleo.RETOQUE_MINIMO * (2 if nucleo.es_sdxl(modelo) else 1)   # SDXL necesita más píxeles
        esc = max(1.0, minimo / float(max(zona.width(), zona.height())))   # solo amplía lo pequeño
        tam = QSize(max(64, round(zona.width() * esc / 8) * 8), max(64, round(zona.height() * esc / 8) * 8))

        def subir(im):
            datos = png_de(im.copy(zona).scaled(tam, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
            return comfy.subir_imagen(datos, "expresiones_sd_%s.png" % hashlib.md5(datos).hexdigest()[:16])

        nueva, original = subir(img), subir(referencia)

        def lanzar(r):
            flujo = nucleo.flujo_retoque(nueva, original, est, self.retoque.get("fuerza", nucleo.RETOQUE_FUERZA_GESTOS),
                                         self.retoque.get("texto", ""), r, negativo=self.retoque.get("negativo", ""),
                                         semilla=int(self.retoque.get("semilla", 1)))
            return comfy.ejecutar(flujo, "8", alto=lambda: self.alto)
        datos = sin_faceid_si_falla(lanzar, rec)
        if datos is None:
            return None
        nuevo = QImage.fromData(datos, "PNG")
        if nuevo.isNull():
            return img
        if not pegar:
            return nuevo.scaled(zona.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(
                QImage.Format_RGB32)
        pegar_suave(img, nuevo.scaled(zona.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation), zona.topLeft())
        return img


def sin_faceid_si_falla(lanzar, rec):
    """Con FaceID (misma cara); si no encuentra la cara en la referencia, repite sin él."""
    try:
        return lanzar(rec)
    except nucleo.ErrorServidor as e:
        if not (rec.get("faceid") or rec.get("faceid_xl")) or "face" not in str(e).lower():
            raise
        return lanzar(dict(rec, usar_faceid=False))


def zona_cambiada(antes, despues, umbral=40, paso=4):
    """Rectángulo donde la imagen ha cambiado (con algo de margen), o None si no ha cambiado nada."""
    x0 = y0 = 10 ** 9
    x1 = y1 = -1
    for y in range(0, antes.height(), paso):
        for x in range(0, antes.width(), paso):
            a, b = antes.pixel(x, y), despues.pixel(x, y)
            if a == b:
                continue
            d = abs((a >> 16 & 255) - (b >> 16 & 255)) + abs((a >> 8 & 255) - (b >> 8 & 255)) + abs((a & 255) - (b & 255))
            if d > umbral:
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
    if x1 < 0:
        return None
    extra = max(24, int(max(x1 - x0, y1 - y0) * 0.08))
    return QRect(x0, y0, x1 - x0 + 1, y1 - y0 + 1).adjusted(-extra, -extra, extra, extra).intersected(antes.rect())


def cubrir(img, w, h):
    """Escala para cubrir w×h sin deformar y recorta el centro (sobre blanco si tiene transparencia)."""
    esc = img.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    plano = QImage(w, h, QImage.Format_RGB32)
    plano.fill(Qt.white)
    p = QPainter(plano)
    p.drawImage(0, 0, esc, (esc.width() - w) // 2, (esc.height() - h) // 2, w, h)
    p.end()
    return plano


def suave(a, b, x):
    x = min(1.0, max(0.0, (x - a) / (b - a)))
    return x * x * (3 - 2 * x)


def caja_mayor(mapa):
    """La caja blanca más grande de la imagen del detector de caras (negra con rectángulos blancos)."""
    if mapa is None or mapa.isNull():
        return None
    w, h = mapa.width(), mapa.height()
    paso = max(1, max(w, h) // 200)
    gw, gh = (w + paso - 1) // paso, (h + paso - 1) // paso
    blanco = [[QColor(mapa.pixel(min(w - 1, x * paso), min(h - 1, y * paso))).red() > 128 for x in range(gw)]
              for y in range(gh)]
    visto, mejor = set(), None
    for y in range(gh):
        for x in range(gw):
            if not blanco[y][x] or (x, y) in visto:
                continue
            pila, x0, y0, x1, y1 = [(x, y)], x, y, x, y
            visto.add((x, y))
            while pila:
                cx, cy = pila.pop()
                x0, y0, x1, y1 = min(x0, cx), min(y0, cy), max(x1, cx), max(y1, cy)
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < gw and 0 <= ny < gh and blanco[ny][nx] and (nx, ny) not in visto:
                        visto.add((nx, ny))
                        pila.append((nx, ny))
            r = QRect(x0 * paso, y0 * paso, (x1 - x0 + 1) * paso, (y1 - y0 + 1) * paso)
            if mejor is None or r.width() * r.height() > mejor.width() * mejor.height():
                mejor = r
    return mejor


def ampliar_bordes(img, zona):
    """La parte «zona» de la imagen; lo que se sale se rellena alargando sus bordes (no blanco)."""
    w, h = img.width(), img.height()
    res = QImage(zona.width(), zona.height(), QImage.Format_RGB32)
    p = QPainter(res)
    ox, oy = -zona.x(), -zona.y()
    izq, arr = max(0, ox), max(0, oy)
    der, aba = max(0, zona.width() - (ox + w)), max(0, zona.height() - (oy + h))
    def tira(origen, destino):
        if destino.width() > 0 and destino.height() > 0:
            p.drawImage(destino, img, origen)
    tira(QRect(0, 0, 1, h), QRect(0, oy, izq, h))                                  # izquierda
    tira(QRect(w - 1, 0, 1, h), QRect(ox + w, oy, der, h))                         # derecha
    tira(QRect(0, 0, w, 1), QRect(ox, 0, w, arr))                                  # arriba
    tira(QRect(0, h - 1, w, 1), QRect(ox, oy + h, w, aba))                         # abajo
    tira(QRect(0, 0, 1, 1), QRect(0, 0, izq, arr))                                 # esquinas
    tira(QRect(w - 1, 0, 1, 1), QRect(ox + w, 0, der, arr))
    tira(QRect(0, h - 1, 1, 1), QRect(0, oy + h, izq, aba))
    tira(QRect(w - 1, h - 1, 1, 1), QRect(ox + w, oy + h, der, aba))
    p.drawImage(ox, oy, img)
    p.end()
    return res


ZONA_CARA = 2.2   # lado de la zona de trabajo respecto al de la caja de la cara (cabe el pelo de alrededor)


def zona_de_cara(caja, w, h, proporcion=1.0, dentro=True):
    """Zona alrededor de la cara (centrada, algo hacia arriba por el pelo), metida dentro de la imagen
    (o, con «dentro=False», del tamaño justo aunque se salga)."""
    lado = max(caja.width(), caja.height()) * ZONA_CARA
    zw = int(min(w, lado * max(1.0, proporcion)))
    zh = int(min(h, lado / min(1.0, proporcion)))
    cx, cy = caja.center().x(), caja.center().y() - caja.height() * 0.1
    if not dentro:
        return QRect(int(cx - zw / 2.0), int(cy - zh / 2.0), zw, zh)
    x = int(min(max(0, cx - zw / 2.0), w - zw))
    y = int(min(max(0, cy - zh / 2.0), h - zh))
    return QRect(x, y, zw, zh)


def mascara_seleccion(cw, ch, ox, oy, w, h, forma=None, extra=0):
    """Máscara de la selección dentro del contexto, como la usa Krita AI: ampliada y difuminada según sus ajustes
    (y «extra» % más)."""
    s = nucleo.seleccion_krita()
    lado = max(w, h)
    crecer = int(round(lado * (s["crecer"] + extra) / 100.0))
    difuminar = max(int(s["transicion"]), int(round(lado * s["difuminar"] / 100.0)))
    masc = QImage(cw, ch, QImage.Format_ARGB32_Premultiplied)
    masc.fill(Qt.transparent)
    p = QPainter(masc)
    destino = QRect(ox - crecer, oy - crecer, w + 2 * crecer, h + 2 * crecer)
    if forma is not None and forma.hasAlphaChannel():
        p.drawImage(destino, forma)
    else:
        p.fillRect(destino, Qt.white)
    p.end()
    # difuminado: reducir y volver a ampliar suaviza el borde unos «difuminar» píxeles
    paso = max(2, difuminar // 2)
    peq = masc.scaled(max(1, cw // paso), max(1, ch // paso), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return peq.scaled(cw, ch, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


APLICAR_OVALO = (0.55, 0.85)   # lo que se pega de la base (sin cara detectada)
APLICAR_CRECER = 12   # % que el refinado de «Aplicar base» se sale de la selección, para fundir mejor el borde
# Lo que el modelo tiende a inventar en caras de anime al refinar sin texto
APLICAR_NEGATIVO = "face paint, facial marks, facial tattoo, scars, lines on face, stripes on face, war paint"


def igualar_color(img, ref, w, h):
    """Pasa a «img» el tono de piel de «ref»: media y contraste de cada canal, medidos en el centro de la cara
    de las dos (un óvalo), para que la cara puesta tenga el color del cuello y de lo de alrededor."""
    def bytes_de(im):
        im = im.convertToFormat(QImage.Format_RGB32)
        return im, bytearray(im.constBits().asstring(im.sizeInBytes())), im.bytesPerLine()

    def medidas(datos, bpl):
        paso = max(1, int((w * h / 4000.0) ** 0.5))
        suma, suma2, n = [0.0] * 3, [0.0] * 3, 0
        for y in range(0, h, paso):
            dy = (y - h / 2.0) / (h / 2.0)
            for x in range(0, w, paso):
                dx = (x - w / 2.0) / (w / 2.0)
                if dx * dx + dy * dy > 0.45 ** 2:
                    continue
                i = y * bpl + x * 4
                for c in range(3):
                    v = datos[i + c]
                    suma[c] += v
                    suma2[c] += v * v
                n += 1
        if n == 0:
            return None
        med = [s / n for s in suma]
        return med, [max(1.0, (s2 / n - m * m) ** 0.5) for s2, m in zip(suma2, med)]
    img, datos, bpl = bytes_de(img)
    _r, dref, bplr = bytes_de(ref)
    a, b = medidas(datos, bpl), medidas(dref, bplr)
    if a is None or b is None:
        return img
    for c in range(3):   # B, G, R en memoria
        k = min(1.4, max(0.7, b[1][c] / a[1][c]))
        tabla = bytes(max(0, min(255, int(round((v - a[0][c]) * k + b[0][c])))) for v in range(256))
        datos[c::4] = bytes(datos[c::4]).translate(tabla)
    nueva = QImage(bytes(datos), img.width(), img.height(), bpl, QImage.Format_RGB32)
    return nueva.copy()   # «Aplicar base»: la base entera hasta 0.55 del óvalo y se funde hasta 0.85


def mascara_ovalo(w, h, forma, n=64, centro=(0.0, 0.0), escala=(1.0, 1.0)):
    """Como «mascara», pero según la distancia al centro en un óvalo del tamaño del recorte (0 centro, 1 borde).
    «centro» (−1…1) y «escala» mueven y encogen el óvalo (p. ej. al de la caja de la cara)."""
    cw, ch = (n, max(8, n * h // max(1, w))) if w >= h else (max(8, n * w // max(1, h)), n)
    peq = QImage(cw, ch, QImage.Format_ARGB32)
    for y in range(ch):
        dy = ((y + 0.5 - ch / 2.0) / (ch / 2.0) - centro[1]) / escala[1]
        for x in range(cw):
            dx = ((x + 0.5 - cw / 2.0) / (cw / 2.0) - centro[0]) / escala[0]
            a = int(round(255 * min(1.0, max(0.0, forma((dx * dx + dy * dy) ** 0.5)))))
            peq.setPixel(x, y, (a << 24) | 0xFFFFFF)
    return peq.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def mezclar(abajo, arriba, masc):
    """«arriba» sobre «abajo» con la transparencia de la máscara."""
    capa = arriba.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    p = QPainter(capa)
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    p.drawImage(0, 0, masc)
    p.end()
    res = QImage(abajo).convertToFormat(QImage.Format_RGB32)
    p = QPainter(res)
    p.drawImage(0, 0, capa)
    p.end()
    return res


def pegar_suave(destino, trozo, pos):
    """Pega «trozo» en «destino» con los bordes difuminados, para que no se note el recuadro."""
    capa = trozo.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    w, h = capa.width(), capa.height()
    borde = max(8, min(w, h) // 8)
    p = QPainter(capa)
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    for horizontal in (True, False):
        largo = w if horizontal else h
        g = QLinearGradient(0, 0, largo, 0) if horizontal else QLinearGradient(0, 0, 0, largo)
        f = borde / float(largo)
        g.setColorAt(0.0, QColor(0, 0, 0, 0))
        g.setColorAt(f, QColor(0, 0, 0, 255))
        g.setColorAt(1.0 - f, QColor(0, 0, 0, 255))
        g.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(capa.rect(), g)
    p.end()
    p = QPainter(destino)
    p.drawImage(pos, capa)
    p.end()


class Vista(QLabel):
    """Vista previa; mientras se mantiene pulsada enseña la cara original para comparar."""

    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(160)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setFrameShape(QFrame.StyledPanel)
        self.antes = self.despues = None

    def poner(self, antes, despues):
        self.antes, self.despues = antes, despues
        self._pintar(despues or antes)

    def _pintar(self, img):
        if img is None or img.isNull():
            self.setPixmap(QPixmap())
            return
        pm = QPixmap.fromImage(img).scaled(self.width() - 4, self.height() - 4, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.setPixmap(pm)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._pintar(self.despues or self.antes)

    def mousePressEvent(self, e):
        if self.antes is not None:
            self._pintar(self.antes)

    def mouseReleaseEvent(self, e):
        self._pintar(self.despues or self.antes)


class PanelExpresiones(DockWidget):
    def __init__(self):
        super().__init__()
        PANELES.add(self)
        self.origen = None            # QImage de la cara base (con su transparencia)
        self.origen_doc = None
        self.origen_pos = (0, 0)
        self.origen_texto = ""
        self.resultado = None
        self.gesto = ("", "")         # (categoría, nombre) del último gesto rápido, para proponer nombre al guardar
        self.trabajo = None
        self.tareas = []
        self.modo = ""                # "vista", "juego", "base" o "miniaturas"
        self.variantes = []           # caras de «Generar base» para elegir una
        self.juego_carpeta = ""
        self.juego_hechas = 0
        self.pendiente = False
        self.valores = dict(nucleo.NEUTRO)

        self.retardo = QTimer(self)
        self.retardo.setSingleShot(True)
        self.retardo.setInterval(450)
        self.retardo.timeout.connect(self.generar)
        self.fin_aviso = QTimer(self)
        self.fin_aviso.setSingleShot(True)
        self.fin_aviso.setInterval(5000)
        self.fin_aviso.timeout.connect(lambda: self.estado.setText(""))
        # Si cambia la galería activa en el otro panel, el destino se actualiza solo.
        self.vigilante = QFileSystemWatcher(self)
        self.vigilante.fileChanged.connect(self._galeria_cambiada)
        self._vigilar_galeria()
        self._construir()

    def canvasChanged(self, canvas):
        pass

    # --- interfaz
    def _construir(self):
        self.setWindowTitle(t("app_title"))
        anterior = self.widget()
        base = QWidget()
        capa = QVBoxLayout(base)
        capa.setContentsMargins(3, 3, 3, 3)
        capa.setSpacing(4)

        fila = QHBoxLayout()
        self.boton_tomar = boton(t("btn_take"), t("tip_take"), self.tomar, "lienzo")
        self.info_origen = QLabel()
        self.info_origen.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.info_origen.setEnabled(False)
        self.boton_ayuda = boton("", t("tip_help"), self.mostrar_ayuda, "ayuda")
        self.boton_aplicar_base = boton(t("btn_apply_base"), t("tip_apply_base"), self.aplicar_base, "aplicar_base")
        self.boton_base_face = boton(t("btn_apply_face"), t("tip_apply_face"), lambda: self.aplicar_base("face"))
        self.boton_base_ref = boton(t("btn_apply_ref"), t("tip_apply_ref"), lambda: self.aplicar_base("reference"))
        fila.addWidget(self.boton_tomar)
        fila.addWidget(self.boton_aplicar_base)
        fila.addWidget(self.boton_base_face)
        fila.addWidget(self.boton_base_ref)
        fila.addWidget(self.info_origen, 1)
        fila.addWidget(self.boton_ayuda)
        capa.addLayout(fila)

        self.vista = Vista()
        self.vista.setToolTip(t("tip_preview"))
        capa.addWidget(self.vista, 1)

        # Gestos rápidos: una fila de iconos (categorías) y debajo botones cortos del gesto
        fila = QHBoxLayout()
        fila.setSpacing(2)
        self.paginas_gestos = QStackedWidget()
        self.botones_cat = []
        todos = dict(nucleo.JUEGO + [("cabeza", nucleo.CABEZA)])
        for i, (cat, juntas) in enumerate(PESTANAS):
            # sin botones de mirada: para eso ya están los deslizadores de pupila
            gestos = [(c, nom) for c in juntas for nom, v in todos[c] if not any(k.startswith("pupil") for k in v)]
            b = QToolButton()
            b.setIcon(icono(ICONO_CATEGORIA.get(cat, cat)))
            b.setIconSize(QSize(22, 22))
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setAutoRaise(True)
            b.setToolTip(t("tab_" + cat))
            b.clicked.connect(lambda _=False, i=i, c=cat: self._elegir_categoria(i, c))
            fila.addWidget(b)
            self.botones_cat.append(b)
            if cat == "emociones":
                self.paginas_gestos.addWidget(self._crear_expresiones())
                continue
            hoja = QWidget()
            rejilla = QGridLayout(hoja)
            rejilla.setContentsMargins(0, 0, 0, 0)
            rejilla.setSpacing(2)
            for j, (c, nom) in enumerate(gestos):
                g = QToolButton()
                g.setText(nombre_corto(c, nom))
                g.setToolTip(nombre_gesto(c, nom))
                g.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                g.clicked.connect(lambda _=False, c=c, n=nom: self._gesto_rapido(c, n))
                rejilla.addWidget(g, j // 3, j % 3)
            self.paginas_gestos.addWidget(hoja)
        self.botones_cat[0].setChecked(True)
        fila.addStretch(1)
        capa.addLayout(fila)
        capa.addWidget(self.paginas_gestos)

        # Controles finos: una página por parte de la cara; la elige la misma fila de iconos de arriba
        pestanas = self.paginas_controles = QTabWidget()
        pestanas.setDocumentMode(True)
        pestanas.tabBar().hide()
        self.deslizadores = {}
        for pagina, grupos in PAGINAS:
            hoja = QWidget()
            rejilla = QGridLayout(hoja)
            rejilla.setContentsMargins(4, 4, 4, 4)
            rejilla.setVerticalSpacing(2)
            # En el orden de «grupos» (en Ojos, las cejas van primero)
            for clave, minimo, maximo, paso, g in sorted((c for c in nucleo.CONTROLES if c[4] in grupos),
                                                         key=lambda c: grupos.index(c[4])):
                n = rejilla.rowCount()
                etiqueta = QLabel(t("ctl_" + clave))
                d = QSlider(Qt.Horizontal)
                d.setRange(round(minimo / paso), round(maximo / paso))
                d.setValue(round(self.valores[clave] / paso))
                d.setToolTip(t("tip_ctl_" + clave))
                valor = QLabel()
                valor.setMinimumWidth(34)
                valor.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                d.valueChanged.connect(lambda _v, c=clave: self._cambio_control(c))
                rejilla.addWidget(etiqueta, n, 0)
                for col, maximo in ((1, False), (3, True)):
                    ext = QToolButton()
                    ext.setAutoRaise(True)
                    ext.setIcon(icono_extremo(clave, maximo))
                    ext.setIconSize(QSize(22, 22))
                    ext.setToolTip(t("tip_to_max" if maximo else "tip_to_min"))
                    ext.clicked.connect(lambda _=False, d=d, m=maximo: d.setValue(d.maximum() if m else d.minimum()))
                    rejilla.addWidget(ext, n, col)
                rejilla.addWidget(d, n, 2)
                rejilla.addWidget(valor, n, 4)
                self.deslizadores[clave] = (d, valor, paso)
                self._pintar_valor(clave)
            if pagina == "ojos":
                rejilla.addWidget(QLabel(t("eye_color")), rejilla.rowCount(), 0)
                rejilla.addLayout(self._selector_color_ojos(), rejilla.rowCount() - 1, 1, 1, 4)
            rejilla.setRowStretch(rejilla.rowCount(), 1)
            pestanas.addTab(hoja, icono(pagina), t("cat_" + pagina))
        # Que ni los gestos ni los controles se estiren: todo el espacio libre es para la vista previa
        pestanas.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.paginas_gestos.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        def ajustar_altura(_i=0):
            # Cada página ocupa solo lo suyo (las ocultas no cuentan): sobra más alto para la vista previa
            for k in range(pestanas.count()):
                pestanas.widget(k).setSizePolicy(QSizePolicy.Preferred,
                                                 QSizePolicy.Preferred if k == pestanas.currentIndex() else QSizePolicy.Ignored)
            pestanas.setFixedHeight(pestanas.currentWidget().sizeHint().height() + 4)
        pestanas.currentChanged.connect(ajustar_altura)
        ajustar_altura()

        gestos = self.paginas_gestos
        def ajustar_gestos(_i=0):
            # Igual con los gestos: la cuadrícula de expresiones no debe hacer más altas las otras páginas
            for k in range(gestos.count()):
                gestos.widget(k).setSizePolicy(QSizePolicy.Preferred,
                                               QSizePolicy.Preferred if k == gestos.currentIndex() else QSizePolicy.Ignored)
            gestos.setFixedHeight(gestos.currentWidget().sizeHint().height())
        gestos.currentChanged.connect(ajustar_gestos)
        ajustar_gestos()
        capa.addWidget(pestanas)

        def ancho(b):
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            return b

        # --- Bloque «Generar»: opciones arriba, acciones abajo
        grupo = QGroupBox(t("grp_generate"))
        caja = QVBoxLayout(grupo)
        caja.setSpacing(4)
        fila = QHBoxLayout()
        self.en_directo = QCheckBox(t("chk_live"))
        self.en_directo.setToolTip(t("tip_live"))
        self.en_directo.setIcon(icono("directo"))
        self.en_directo.setChecked(bool(leer_ajuste("directo", True)))
        self.en_directo.toggled.connect(lambda v: guardar_ajuste("directo", v))
        self.retocar = QCheckBox(t("chk_retouch"))
        self.retocar.setToolTip(t("tip_retouch"))
        self.retocar.setIcon(icono("retoque"))
        self.retocar.setChecked(bool(leer_ajuste("retoque", False)))
        self.retocar.toggled.connect(lambda v: guardar_ajuste("retoque", v))
        self.boton_neutro = boton(t("btn_reset"), t("tip_reset"), self.neutro)
        self.boton_generar = ancho(boton(t("btn_generate"), t("tip_generate"), self.generar, "generar"))
        self.boton_detener = ancho(boton(t("btn_stop"), t("btn_stop"), self.detener, "detener"))
        self.boton_detener.hide()
        self.boton_base = boton("", t("tip_base"), self.generar_base, "retoque")

        # Todo en una fila: opciones (en directo, IA y su rueda) y acciones (Neutro, Generar, Base)
        self.en_directo.setText(t("chk_live_short"))
        self.retocar.setText(t("chk_retouch_short"))
        fila.setSpacing(3)
        fila.addWidget(self.en_directo)
        fila.addWidget(self.retocar)
        fila.addWidget(boton("", t("tip_retouch_opts"), self.opciones_retoque, "controles"))
        fila.addWidget(self.boton_neutro)
        fila.addWidget(self.boton_generar, 1)
        fila.addWidget(self.boton_detener, 1)
        fila.addWidget(self.boton_base)
        caja.addLayout(fila)
        capa.addWidget(grupo)

        # --- Bloque «Resultado»: usarlo en el lienzo o guardarlo
        grupo = QGroupBox(t("grp_result"))
        caja = QVBoxLayout(grupo)
        caja.setSpacing(4)
        fila = QHBoxLayout()
        self.boton_capa = ancho(boton(t("btn_apply"), t("tip_apply"), self.aplicar_capa, "capa"))
        self.boton_guardar = ancho(boton(t("btn_save"), t("tip_save"), self.guardar, "guardar"))
        fila.addWidget(self.boton_capa, 1)
        fila.addWidget(self.boton_guardar, 1)
        caja.addLayout(fila)
        fila = QHBoxLayout()
        fila.addWidget(QLabel(t("char_label")))
        self.personaje = QComboBox()   # los personajes que ya tienen base en «Personajes», y «Nuevo personaje…»
        self.personaje.setToolTip(t("tip_char"))
        self.personaje.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.personaje.setMinimumContentsLength(8)
        self.personaje.activated.connect(self._cambio_personaje)
        fila.addWidget(self.personaje, 1)
        caja.addLayout(fila)
        fila = QHBoxLayout()
        fila.addWidget(QLabel(t("dest_label")))
        self.combo_destino = QComboBox()
        self.combo_destino.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo_destino.setMinimumContentsLength(8)
        self.combo_destino.activated.connect(self._cambio_destino)
        self.boton_carpeta = boton("", t("tip_dest_folder"), self.elegir_carpeta, "carpeta")
        fila.addWidget(self.combo_destino, 1)
        fila.addWidget(self.boton_carpeta)
        caja.addLayout(fila)
        self.boton_juego = ancho(boton(t("btn_set"), t("tip_set"), self.juego_completo, "juego"))
        caja.addWidget(self.boton_juego)
        capa.addWidget(grupo)

        self.estado = QLabel()
        self.estado.setWordWrap(True)
        self.estado.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        capa.addWidget(self.estado)

        self.setWidget(base)
        if anterior is not None:
            anterior.deleteLater()
        self._actualizar_destino()
        self._actualizar_origen()
        self._actualizar_botones()

    def retraducir(self):
        self._construir()
        self.vista.poner(self.origen, self.resultado)

    def _pintar_valor(self, clave):
        d, etiqueta, paso = self.deslizadores[clave]
        v = d.value() * paso
        self.valores[clave] = round(v, 3)
        etiqueta.setText(("%.2f" if paso < 0.1 else "%g") % v)

    def _cambio_control(self, clave):
        self._pintar_valor(clave)
        if not self._poniendo:
            self.gesto = ("", "")
            if self.en_directo.isChecked() and self.origen is not None:
                self.retardo.start()

    _poniendo = False

    def poner_valores(self, valores):
        self._poniendo = True
        try:
            for clave, (d, _e, paso) in self.deslizadores.items():
                d.setValue(round(valores.get(clave, 0) / paso))
        finally:
            self._poniendo = False

    def neutro(self):
        v = dict(nucleo.NEUTRO)
        v.update({k: self.valores[k] for k in nucleo.AJUSTES})   # el encuadre se conserva
        self.poner_valores(v)
        self.gesto = ("", "")
        if self.en_directo.isChecked() and self.origen is not None:
            self.retardo.start()

    def _selector_color_ojos(self):
        """Color de ojos para el retoque con IA: «auto» deja el que tenga la cara."""
        fila = QHBoxLayout()
        fila.setSpacing(3)
        actual = leer_ajuste("color_ojos", "")
        self.botones_color = []
        for clave in [""] + list(COLORES_OJOS):
            b = QToolButton()
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setFixedSize(22, 22)
            b.setToolTip(t("eye_" + (clave or "auto")) + " · " + t("tip_eye_color"))
            if clave:
                b.setStyleSheet("QToolButton { background: %s; border: 1px solid #555; border-radius: 11px; }"
                                "QToolButton:checked { border: 3px solid white; }" % COLORES_OJOS[clave])
            else:
                b.setText("A")
                b.setStyleSheet("QToolButton { border: 1px dashed #888; border-radius: 11px; }"
                                "QToolButton:checked { border: 2px solid white; }")
            b.setChecked(clave == actual)
            b.clicked.connect(lambda _=False, c=clave: guardar_ajuste("color_ojos", c))
            fila.addWidget(b)
            self.botones_color.append(b)
        fila.addStretch(1)
        return fila

    def opciones_retoque(self):
        DialogoRetoque(self).exec_()

    def _elegir_categoria(self, indice, cat):
        """Un icono de arriba cambia a la vez los gestos y los controles de esa parte de la cara."""
        self.paginas_gestos.setCurrentIndex(indice)
        pagina = PAGINA_CONTROLES.get(cat, cat)
        nombres = [n for n, _g in PAGINAS]
        self.paginas_controles.setVisible(pagina in nombres)   # Expresiones no repite controles de otras partes
        if cat == "emociones":
            # La cuadrícula se creó oculta (con alto 0): al enseñarla hay que recolocar las miniaturas o sale en blanco
            QTimer.singleShot(0, self.lista_expresiones.doItemsLayout)
            self.miniaturas_que_faltan()
        if pagina in nombres:
            self.paginas_controles.setCurrentIndex(nombres.index(pagina))

    # --- Expresiones: cuadrícula con miniaturas (las de serie y las guardadas) ---

    def _crear_expresiones(self):
        lista = self.lista_expresiones = QListWidget()
        lista.setViewMode(QListWidget.IconMode)
        lista.setResizeMode(QListWidget.Adjust)
        lista.setMovement(QListWidget.Static)
        lista.setWordWrap(True)
        lista.setVerticalScrollMode(QListWidget.ScrollPerPixel)   # con muchas, sale la barra de desplazamiento
        lista.setContextMenuPolicy(Qt.CustomContextMenu)
        lista.itemClicked.connect(self._expresion_elegida)
        lista.customContextMenuRequested.connect(self._menu_expresion)
        self._rellenar_expresiones()
        # Tamaño de las miniaturas, como en la Galería (las capturas son de 64×64; solo cambia cómo se ven)
        tam = QSlider(Qt.Horizontal)
        tam.setRange(32, 96)
        tam.setMaximumWidth(110)
        tam.setToolTip(t("tip_thumb_size"))
        tam.valueChanged.connect(self._tamano_expresiones)
        hoja = self.hoja_expresiones = QWidget()
        capa = QVBoxLayout(hoja)
        capa.setContentsMargins(0, 0, 0, 0)
        capa.setSpacing(1)
        capa.addWidget(lista)
        fila = QHBoxLayout()
        fila.addStretch(1)
        fila.addWidget(tam)
        capa.addLayout(fila)
        tam.setValue(int(leer_ajuste("tam_expresiones", MINI)))
        self._tamano_expresiones(tam.value())
        return hoja

    def _tamano_expresiones(self, lado):
        lista = self.lista_expresiones
        lista.setIconSize(QSize(lado, lado))
        lista.setGridSize(QSize(max(lado + 12, 56), lado + 22))
        lista.setFixedHeight(2 * (lado + 22) + 8)   # dos filas a la vista; el resto, con la barra
        guardar_ajuste("tam_expresiones", lado)
        if self.paginas_gestos.currentWidget() is getattr(self, "hoja_expresiones", None):
            self.paginas_gestos.setFixedHeight(self.hoja_expresiones.sizeHint().height())

    def _rellenar_expresiones(self):
        lista = self.lista_expresiones
        lista.clear()
        for nom in expresiones_guardadas():
            it = QListWidgetItem(miniatura(nom), nom)
            it.setData(Qt.UserRole, ("propia", nom))
            lista.addItem(it)
        mas = QListWidgetItem(icono_mas(), t("expr_add"))
        mas.setToolTip(t("tip_expr_add"))
        mas.setData(Qt.UserRole, ("nueva", ""))
        lista.addItem(mas)

    def _expresion_elegida(self, item):
        tipo, nom = item.data(Qt.UserRole)
        if tipo == "nueva":
            self.guardar_expresion()
            return
        # Lo ajusta todo (boca, ojos, cejas y cabeza); zona y margen se conservan
        v = dict(nucleo.NEUTRO)
        v.update({k: self.valores[k] for k in nucleo.AJUSTES})
        v.update({k: float(x) for k, x in expresiones_guardadas().get(nom, {}).items() if k in v})
        self.poner_valores(v)
        self.gesto = ("emociones", nom)
        if self.origen is None:
            self.tomar()
        if self.origen is not None:
            self.generar()

    def _menu_expresion(self, pos):
        item = self.lista_expresiones.itemAt(pos)
        if item is None or item.data(Qt.UserRole)[0] != "propia":
            return
        nom = item.data(Qt.UserRole)[1]
        menu = QMenu(self)
        imagen = menu.addAction(t("expr_update_image"))
        imagen.setEnabled(self.resultado is not None or self.origen is not None)
        valores = menu.addAction(t("expr_update_values"))
        renombrar = menu.addAction(t("expr_rename"))
        menu.addSeparator()
        borrar = menu.addAction(t("expr_delete"))
        elegida = menu.exec_(self.lista_expresiones.viewport().mapToGlobal(pos))
        guardadas = expresiones_guardadas()
        if elegida is imagen:
            guardar_miniatura(nom, self.resultado if self.resultado is not None else self.origen)
        elif elegida is valores:
            guardadas[nom] = valores_de_expresion(self.valores)
            guardar_ajuste("expresiones", guardadas)
            self._avisar(t("st_expr_saved", name=nom))
        elif elegida is renombrar:
            nuevo, ok = QInputDialog.getText(self, t("expr_rename"), t("expr_name"), text=nom)
            nuevo = limpiar_nombre(nuevo)
            if not ok or not nuevo or nuevo == nom:
                return
            if nuevo in guardadas:
                QMessageBox.warning(self, t("expr_rename"), t("expr_exists", name=nuevo))
                return
            guardar_ajuste("expresiones", {(nuevo if k == nom else k): v for k, v in guardadas.items()})
            try:
                os.replace(ruta_miniatura(nom), ruta_miniatura(nuevo))
            except OSError:
                pass
        elif elegida is borrar:
            if QMessageBox.question(self, t("expr_delete"), t("expr_delete_ask", name=nom)) != QMessageBox.Yes:
                return
            guardadas.pop(nom, None)
            guardar_ajuste("expresiones", guardadas)
            if not CARPETA_EXPRESIONES["ruta"]:   # las imágenes de la galería no se borran: son tuyas
                try:
                    os.remove(ruta_miniatura(nom))
                except OSError:
                    pass
        else:
            return
        self._rellenar_expresiones()

    def base_del_personaje(self):
        """La cara base más reciente del personaje elegido (QImage), o None si aún no tiene."""
        nombre = self.nombre_personaje().lower()
        if not nombre:
            return None
        for n, ruta in bases_guardadas(self.destino()):
            if n.lower() == nombre:
                img = QImage(ruta)
                if not img.isNull():
                    return img.convertToFormat(QImage.Format_RGB32)
        return None

    def miniaturas_que_faltan(self):
        """Las expresiones que el personaje aún no tiene en «<destino>/<Nombre>/emociones» se generan solas
        (sin IA, en segundo plano) con su base; si aún no tiene base, con la cara tomada. Las que ya están no se
        tocan: son su ficha de expresiones (para cambiar una, «Actualizar imagen»)."""
        if self.trabajo is not None:
            return
        fuente = self.base_del_personaje() or self.origen
        if fuente is None:
            return
        encuadre = {k: self.valores[k] for k in nucleo.AJUSTES}
        tareas = [("emociones", nom, dict(nucleo.valores(v), **encuadre))
                  for nom, v in expresiones_guardadas().items() if not os.path.exists(ruta_miniatura(nom))]
        if tareas:
            self._lanzar("miniaturas", tareas, fuente=fuente)

    def guardar_expresion(self):
        guardadas = expresiones_guardadas()
        n = len(guardadas) + 1
        while t("expr_default", n=n) in guardadas:
            n += 1
        nom, ok = QInputDialog.getText(self, t("expr_add"), t("expr_name"), text=t("expr_default", n=n))
        nom = limpiar_nombre(nom)
        if not ok or not nom:
            return
        guardadas[nom] = valores_de_expresion(self.valores)
        guardar_ajuste("expresiones", guardadas)
        img = self.resultado if self.resultado is not None else self.origen
        if img is not None and self.base_del_personaje() is None:   # con base, la miniatura sale de la base
            guardar_miniatura(nom, img)
        self.gesto = ("emociones", nom)
        self._rellenar_expresiones()
        self._avisar(t("st_expr_saved", name=nom))
        self.miniaturas_que_faltan()

    def _gesto_rapido(self, cat, nom):
        gestos = dict(dict(nucleo.JUEGO + [("cabeza", nucleo.CABEZA)])[cat])
        self.poner_valores(nucleo.combinar(self.valores, cat, gestos[nom]))
        self.gesto = (cat, nom)
        if self.origen is None:
            self.tomar()
        if self.origen is not None:
            self.generar()

    def _actualizar_origen(self):
        if self.origen is None:
            self.info_origen.setText(t("src_none_short"))
            self.info_origen.setToolTip(t("src_none"))
            if self.resultado is None:
                self.vista.setText(t("src_none"))
                self.vista.setWordWrap(True)
        else:
            texto = t("src_info", origin=self.origen_texto, w=self.origen.width(), h=self.origen.height())
            self.info_origen.setText(texto)
            self.info_origen.setToolTip(texto)
            self.vista.poner(self.origen, self.resultado)

    def _actualizar_botones(self):
        ocupado = self.trabajo is not None
        hay = self.resultado is not None
        self.boton_capa.setEnabled(hay and not (ocupado and self.modo == "juego"))
        self.boton_guardar.setEnabled(hay and not (ocupado and self.modo == "juego"))
        self.boton_juego.setEnabled(not ocupado)
        self.boton_tomar.setEnabled(not (ocupado and self.modo == "juego"))
        self.boton_generar.setVisible(not ocupado)
        self.boton_base.setVisible(not ocupado)
        self.boton_aplicar_base.setEnabled(not ocupado)
        self.boton_base_face.setEnabled(not ocupado)
        self.boton_base_ref.setEnabled(not ocupado)
        self.boton_detener.setVisible(ocupado)

    def _avisar(self, texto, temporal=True):
        self.estado.setText(texto)
        self.estado.setToolTip(texto)
        if temporal:
            self.fin_aviso.start()
        else:
            self.fin_aviso.stop()

    # --- cara base
    def tomar(self):
        doc = Krita.instance().activeDocument()
        if doc is None:
            QMessageBox.information(self, t("app_title"), t("err_no_doc"))
            return
        img, x, y, origen = capturar(doc)
        if img is None or img.isNull():
            QMessageBox.warning(self, t("app_title"), t("err_empty"))
            return
        self.origen, self.origen_doc, self.origen_pos, self.origen_texto = img, doc, (x, y), origen
        # El mismo recuadro sin la forma de la selección: lo que queda fuera de un óvalo o de un borde difuminado
        # se rellena con lo que hay en el lienzo (no con blanco), para que la IA no pinte bordes blancos.
        lleno = doc.projection(x, y, img.width(), img.height())
        self.origen_lleno = (img, lleno.convertToFormat(QImage.Format_RGB32)) \
            if lleno is not None and not lleno.isNull() else None
        self.resultado = None
        self._actualizar_origen()
        self._actualizar_botones()
        if self.en_directo.isChecked() and any(v for k, v in self.valores.items() if k not in nucleo.AJUSTES):
            self.generar()
        elif self.paginas_gestos.currentWidget() is self.hoja_expresiones:
            self.miniaturas_que_faltan()

    # --- generar
    def generar(self):
        if self.origen is None:
            self.tomar()
            if self.origen is None:
                return
        if self.trabajo is not None:
            if self.modo in ("vista", "miniaturas"):
                self.pendiente = True     # al terminar se genera otra vez con los valores nuevos
            return
        self.pendiente = False
        self._lanzar("vista", [(self.gesto[0], self.gesto[1], dict(self.valores))])

    def generar_base(self):
        """Cara de referencia: genera con IA, lo pone como capa, lo usa como nueva cara base y apaga la IA.
        Con la cara ya retocada como base, los gestos siguientes salen mejor y rápidos (sin IA)."""
        if self.origen is None:
            self.tomar()
            if self.origen is None:
                return
        if self.trabajo is not None:
            return
        if not self.asegurar_personaje():
            return
        self.pendiente = False
        self.variantes = []
        self._lanzar("base", [(self.gesto[0], self.gesto[1], dict(self.valores))])

    def aplicar_base(self, metodo="pegar"):
        """Cambia la cara del recorte por la cara base que se elija (de cualquier personaje, o cualquier imagen),
        con la pose y el gesto del recorte, y mezcla el borde."""
        if self.trabajo is not None:
            return
        self._actualizar_destino()
        ruta = DialogoBases(self, self.destino(), self.nombre_personaje()).elegir()
        if not ruta:
            return
        base = QImage(ruta)
        if base.isNull():
            QMessageBox.warning(self, t("app_title"), t("err_empty"))
            return
        guardar_ajuste("base_ruta", ruta)
        if self.origen is None:
            self.tomar()
            if self.origen is None:
                return
        if self.trabajo is not None:
            return
        self.pendiente = False
        v = dict(nucleo.NEUTRO)                 # solo la pose y el gesto del recorte, sin los deslizadores
        v.update({k: self.valores[k] for k in nucleo.AJUSTES})
        self.metodo_aplicar = metodo if metodo in ("face", "reference") else "pegar"
        self._lanzar("aplicar", [("", "", v)], cara_base=base, contexto=self._contexto_aplicar())

    def _contexto_aplicar(self):
        """Lo que rodea a la cara en el lienzo, con el margen de contexto de Krita AI (como hace Image Generation
        con una selección), para que la IA vea el pelo y el fondo de alrededor. None si no se puede leer."""
        self.ctx_aplicar = None
        doc = self._documento_destino()
        if doc is None or doc != self.origen_doc or self.origen is None:
            return None
        s = nucleo.seleccion_krita()
        x, y = self.origen_pos
        w, h = self.origen.width(), self.origen.height()
        lado = max(w, h)
        m = int(round(lado * (s["crecer"] + APLICAR_CRECER + s["margen"]) / 100.0)) + max(int(s["transicion"]),
                                                                       int(round(lado * s["difuminar"] / 100.0)))
        x0, y0 = max(0, x - m), max(0, y - m)
        x1, y1 = min(doc.width(), x + w + m), min(doc.height(), y + h + m)
        doc.waitForDone()
        lienzo = doc.projection(x0, y0, x1 - x0, y1 - y0)
        if lienzo is None or lienzo.isNull():
            return None
        lienzo = lienzo.convertToFormat(QImage.Format_RGB32)
        self.ctx_aplicar = (lienzo, x0, y0)
        return (lienzo, x - x0, y - y0, self.origen)

    def _base_aplicada(self, img):
        """La variante elegida de «Aplicar base»: se pone como capa y después se toma otra vez del lienzo,
        igual que al pulsar «Tomar del lienzo» (los gestos siguientes parten de lo que ya hay pintado)."""
        ctx = getattr(self, "ctx_aplicar", None)
        pos = self.origen_pos
        if ctx is not None and ctx[0].size() == img.size():   # la capa cubre el contexto, solo con lo generado
            self.origen_pos = (ctx[1], ctx[2])
        self.resultado = img
        self.aplicar_capa()
        self.origen_pos = pos
        self.resultado = None
        v = dict(nucleo.NEUTRO)                 # el gesto ya está en la cara: los controles vuelven a neutro
        v.update({k: self.valores[k] for k in nucleo.AJUSTES})
        self.poner_valores(v)
        self.gesto = ("", "")

        def retomar():
            doc = self._documento_destino()
            if doc is not None:
                doc.waitForDone()
            self.tomar()
            self._avisar(t("st_apply_done"), temporal=False)
        QTimer.singleShot(300, retomar)       # deja que Krita pinte la capa nueva antes de leer el lienzo

    def _base_lista(self, img):
        self.resultado = img
        self.aplicar_capa()
        self.origen = img                       # la cara retocada pasa a ser la base (mismo sitio del lienzo)
        self.origen_texto = t("src_base_ai")
        self.resultado = None
        v = dict(nucleo.NEUTRO)                 # el gesto ya está en la base: los controles vuelven a neutro
        v.update({k: self.valores[k] for k in nucleo.AJUSTES})
        self.poner_valores(v)
        self.gesto = ("", "")
        self.retocar.setChecked(False)
        self._actualizar_origen()
        ruta = self._guardar_base(img)
        if ruta:
            guardar_ajuste("base_ruta", ruta)
            self._rellenar_personajes()
            QTimer.singleShot(0, self._expresiones_del_personaje)
            self._avisar(t("st_base_saved", file=ruta), temporal=False)
        else:
            self._avisar(t("st_base_ready"), temporal=False)

    def _guardar_base(self, img):
        """Guarda la base en «Personajes/» del destino (la galería activa, si es el destino), todas juntas,
        con nombre numerado (Jinx_base_01, Jinx_base_02…; sin personaje, base_01…), para no sustituir nunca
        una base anterior. Devuelve la ruta o ""."""
        self._actualizar_destino()
        carpeta = self.destino()
        if not carpeta or not os.path.isdir(carpeta):
            return ""
        carpeta = os.path.join(carpeta, CARPETA_BASES)
        try:
            os.makedirs(carpeta, exist_ok=True)
        except OSError:
            return ""
        prefijo = (self.nombre_personaje() + "_base") if self.nombre_personaje() else "base"
        n = 1
        while os.path.exists(os.path.join(carpeta, "%s_%02d.png" % (prefijo, n))):
            n += 1
        ruta = os.path.join(carpeta, "%s_%02d.png" % (prefijo, n))
        img = QImage(img)
        for clave, valor in getattr(self, "datos_base", {}).items():   # semilla, estilo, fuerza… (texto del PNG)
            img.setText(clave, str(valor))
        if not img.save(ruta, "PNG"):
            return ""
        if getattr(self, "datos_base", None):
            try:   # y al lado, legible: base_01.json
                with open(ruta[:-4] + ".json", "w", encoding="utf-8") as fh:
                    json.dump(self.datos_base, fh, ensure_ascii=False, indent=2)
            except OSError:
                pass
        return ruta

    def _lanzar(self, modo, tareas, cara_base=None, fuente=None, contexto=None):
        self.modo, self.tareas = modo, tareas
        self.ultimo_lanzar = (modo, tareas, cara_base, fuente, contexto)
        fuente = fuente if fuente is not None else self.origen
        margen = margen_de(fuente, self.valores.get("margen", nucleo.MARGEN))
        retoque = None
        if (self.retocar.isChecked() and modo != "miniaturas") or modo in ("base", "aplicar"):
            retoque = {"estilo_ia": estilo_base(),
                       "fuerza": float(leer_ajuste("base_fuerza", nucleo.BASE_FUERZA)) if modo == "base" else
                                 float(leer_ajuste("aplicar_fuerza", nucleo.APLICAR_FUERZA)) if modo == "aplicar" else
                                 float(leer_ajuste("gestos_fuerza", nucleo.RETOQUE_FUERZA_GESTOS)),
                       "texto": leer_ajuste("retoque_texto", nucleo.RETOQUE_TEXTO)}
            color = leer_ajuste("color_ojos", "")
            semilla = leer_ajuste("semilla_ia", None)   # la de la última cara base elegida: la IA sigue con ella
            if semilla is not None:
                retoque["semilla"] = int(semilla)
            if modo == "base":
                retoque["estilo"] = estilo_base()
            if modo == "aplicar":
                retoque["metodo"] = getattr(self, "metodo_aplicar", "pegar")
            if color in COLORES_OJOS:   # que la IA no se invente el color de los ojos
                # sin peso extra: con peso, SD 1.5 tiñe también el pelo de ese color
                retoque["texto"] = "%s, %s eyes" % (retoque["texto"].strip().rstrip(","), color)
                retoque["texto"] = retoque["texto"].strip(" ,")
                retoque["color_ojos"] = "%s eyes" % color
                # y los otros colores en el negativo, para que no los pinte
                retoque["negativo"] = ", ".join(["%s eyes" % c for c in COLORES_OJOS if c != color] +
                                                ["%s hair" % color])   # que el color no se pase al pelo
        lleno = getattr(self, "origen_lleno", None)
        plano = lleno[1] if lleno is not None and lleno[0] is fuente else sobre_blanco(fuente, 0)
        alrededor = None
        if lleno is not None and lleno[0] is fuente:
            alrededor = self._lienzo_alrededor(plano, margen)
        self.trabajo = Trabajo(plano, margen, tareas, retoque, cara_base, contexto, alrededor)
        self.trabajo.aviso.connect(lambda texto: self._avisar(texto, temporal=False))
        self.trabajo.imagen.connect(self._imagen)
        self.trabajo.progreso.connect(self._progreso)
        self.trabajo.fallo.connect(self._fallo)
        self.trabajo.finished.connect(self._terminado)
        self._avisar(t("st_thumbs") if modo == "miniaturas" else t("st_working"), temporal=False)
        self._actualizar_botones()
        self.trabajo.start()

    def detener(self):
        if self.trabajo is not None:
            self.trabajo.alto = True
            self.pendiente = False
            self._avisar(t("st_cancelled"))

    def _progreso(self, hechas, total):
        if self.modo == "juego":
            self._avisar(t("st_progress", done=hechas + 1, total=total), temporal=False)

    def _imagen(self, indice, datos):
        img = con_alfa_de(datos, self.origen)
        if self.modo in ("base", "aplicar"):   # se juntan las variantes; al terminar se elige una
            self.variantes.append(img)
            return
        if self.modo == "miniaturas":   # solo el icono: la vista previa no se toca
            guardar_miniatura(self.tareas[indice][1], img)
            self._rellenar_expresiones()
            return
        self.resultado = img
        self.vista.poner(self.origen, img)
        if self.modo == "juego":
            cat, nom, _v = self.tareas[indice]
            carpeta = os.path.join(self.juego_carpeta, cat)
            try:
                os.makedirs(carpeta, exist_ok=True)
                if img.save(os.path.join(carpeta, nom + ".png"), "PNG"):
                    self.juego_hechas += 1
            except OSError:
                pass
        else:
            self._avisar(t("st_ready"))

    def _fallo(self, tipo, detalle):
        self.pendiente = False
        self._avisar("", temporal=True)
        if tipo == "server":
            QMessageBox.warning(self, t("app_title"), t("err_no_server", url=detalle))
        elif tipo == "node":
            QMessageBox.warning(self, t("app_title"), t("err_no_node", repo=nucleo.REPO_NODO))
        else:
            QMessageBox.warning(self, t("app_title"), t("err_server", detail=detalle))

    def _terminado(self):
        trabajo, self.trabajo = self.trabajo, None
        if trabajo is not None:
            trabajo.deleteLater()
        if self.modo == "juego":
            total = len(self.tareas)
            if self.juego_hechas:
                self._avisar(t("st_done_set", count=self.juego_hechas, total=total, folder=self.juego_carpeta),
                             temporal=False)
            self.modo = ""
        if self.modo == "miniaturas":
            self.modo = ""
            self._avisar(t("st_thumbs_done"))
        if self.modo in ("aplicar", "base"):
            modo, self.modo = self.modo, ""
            variantes, self.variantes = self.variantes, []
            if variantes and getattr(self, "eleccion", None) is not None:   # «Recalcular»: nuevas en la ventana abierta
                self.eleccion_trabajo = trabajo
                self.eleccion.poner(variantes)
            elif variantes:
                self._elegir_variante(modo, variantes, trabajo)
        self._actualizar_botones()
        if self.pendiente:
            self.pendiente = False
            self.generar()

    def _elegir_variante(self, modo, variantes, trabajo):
        """Ventana con las variantes: al pulsar una se ve puesta en el lienzo (capa de vista previa) sin aplicarla;
        «Aplicar» la deja, «Recalcular» genera otras y «Cancelar» lo deja todo como estaba."""
        self.eleccion_trabajo = trabajo
        titulo, consejo = (t("apply_pick"), t("apply_pick_tip")) if modo == "aplicar" else (t("base_pick"), t("base_pick_tip"))
        self.eleccion = DialogoVariantes(self, variantes, titulo, consejo, al_ver=self._vista_previa,
                                         al_recalcular=self._recalcular)
        try:
            elegida = self.eleccion.elegir()
            variantes = self.eleccion.imagenes
        finally:
            self.eleccion = None
            self._quitar_previa()
            if self.trabajo is not None and self.modo in ("aplicar", "base"):   # se cerró a mitad de recalcular
                self.trabajo.alto = True
        trabajo = self.eleccion_trabajo
        if elegida is None:
            self.vista.poner(self.origen, None)
            self._avisar(t("st_cancelled"))
            return
        if modo == "aplicar":
            self._base_aplicada(elegida)
            return
        if True:
            if True:
                if True:   # (Base)
                    # Semilla y ajustes con los que salió, para poder repetirla (van dentro del PNG de la base)
                    datos = dict(getattr(trabajo, "datos_base", {}))
                    if datos:
                        datos["variante"] = next(i for i, v in enumerate(variantes) if v is elegida) + 1
                        datos["variantes"] = len(variantes)
                        self.datos_base = datos
                        guardar_ajuste("semilla_ia", datos["semilla"])
                    self._base_lista(elegida)

    def _lienzo_alrededor(self, plano, m):
        """El recorte con un margen «m» del lienzo de alrededor (blanco solo fuera del documento)."""
        doc = self._documento_destino()
        if doc is None or doc != self.origen_doc:
            return None
        x, y = self.origen_pos
        w, h = plano.width(), plano.height()
        x0, y0 = max(0, x - m), max(0, y - m)
        x1, y1 = min(doc.width(), x + w + m), min(doc.height(), y + h + m)
        if x1 <= x0 or y1 <= y0:
            return None
        zona = doc.projection(x0, y0, x1 - x0, y1 - y0)
        if zona is None or zona.isNull():
            return None
        res = QImage(w + 2 * m, h + 2 * m, QImage.Format_RGB32)
        res.fill(Qt.white)
        p = QPainter(res)
        p.drawImage(x0 - (x - m), y0 - (y - m), zona.convertToFormat(QImage.Format_RGB32))
        p.drawImage(m, m, plano)   # el recorte tal como se tomó
        p.end()
        return res

    def _recalcular(self):
        """Vuelve a generar las variantes con lo mismo de antes (otra semilla)."""
        if self.trabajo is not None or getattr(self, "ultimo_lanzar", None) is None:
            return False
        modo, tareas, cara_base, fuente, contexto = self.ultimo_lanzar
        self.variantes = []
        self._lanzar(modo, tareas, cara_base=cara_base, fuente=fuente, contexto=contexto)
        return True

    def _vista_previa(self, img):
        """Pone la variante en el lienzo, en una capa temporal, y en la vista del panel; no aplica nada."""
        ctx = getattr(self, "ctx_aplicar", None)
        if ctx is not None and ctx[0].size() == img.size():
            x, y = ctx[1], ctx[2]
            cara = QImage(ctx[0])
            p = QPainter(cara)
            p.drawImage(0, 0, img)
            p.end()
            vista = cara
        else:
            x, y = self.origen_pos
            img = con_alfa_de(img, self.origen)
            vista = img
        if self.origen is not None:
            self.vista.poner(self.origen, vista.scaled(self.origen.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                             if vista.size() != self.origen.size() else vista)
        doc = self._documento_destino()
        if doc is None or doc != self.origen_doc or doc.colorModel() != "RGBA" or doc.colorDepth() != "U8":
            return
        capa = getattr(self, "capa_previa", None)
        if capa is not None and (capa.bounds().width() > img.width() or capa.bounds().height() > img.height()):
            self._quitar_previa()
            capa = None
        if capa is None:
            capa = doc.createNode(t("layer_preview"), "paintlayer")
            activa = doc.activeNode()
            padre = activa.parentNode() if activa is not None and activa.parentNode() is not None else doc.rootNode()
            padre.addChildNode(capa, activa)
            self.capa_previa = capa
        datos = img.convertToFormat(QImage.Format_ARGB32)
        capa.setPixelData(QByteArray(datos.constBits().asstring(datos.sizeInBytes())), x, y, datos.width(), datos.height())
        doc.refreshProjection()

    def _quitar_previa(self):
        capa, self.capa_previa = getattr(self, "capa_previa", None), None
        if capa is not None:
            try:
                capa.remove()
                doc = self._documento_destino()
                if doc is not None:
                    doc.refreshProjection()
            except RuntimeError:
                pass

    # --- usar el resultado
    def _documento_destino(self):
        k = Krita.instance()
        if self.origen_doc is not None and any(d == self.origen_doc for d in k.documents()):
            return self.origen_doc
        return k.activeDocument()

    def aplicar_capa(self):
        doc = self._documento_destino()
        if doc is None or self.resultado is None:
            QMessageBox.information(self, t("app_title"), t("err_no_doc"))
            return
        nombre = (self.nombre_personaje() or t("layer_name")) + (" · " + nombre_gesto(*self.gesto) if self.gesto[1] else "")
        x, y = self.origen_pos if doc == self.origen_doc else (0, 0)
        if doc.colorModel() == "RGBA" and doc.colorDepth() == "U8":
            img = self.resultado.convertToFormat(QImage.Format_ARGB32)   # en memoria: B,G,R,A como Krita
            capa = doc.createNode(nombre, "paintlayer")
            capa.setPixelData(QByteArray(img.constBits().asstring(img.sizeInBytes())), x, y, img.width(), img.height())
        else:   # otros espacios de color: capa de archivo con una copia temporal
            ruta = os.path.join(os.environ.get("TEMP", os.path.expanduser("~")), "expresion_%d.png" % id(self.resultado))
            self.resultado.save(ruta, "PNG")
            capa = doc.createFileLayer(nombre, ruta, "None")
            capa.move(x, y)
        activa = doc.activeNode()
        padre = activa.parentNode() if activa is not None and activa.parentNode() is not None else doc.rootNode()
        padre.addChildNode(capa, activa)
        doc.refreshProjection()
        self._avisar(t("st_applied", name=nombre))

    def carpeta_personaje(self, carpeta):
        """Con nombre de personaje, todo va a «<destino>/<Nombre>»; sin nombre, al destino tal cual."""
        nombre = self.nombre_personaje()
        return os.path.join(carpeta, nombre) if nombre and carpeta else carpeta

    def nombre_personaje(self):
        return limpiar_nombre(leer_ajuste("personaje", "") or "")

    def _fijar_carpeta_expresiones(self):
        nombre, destino = self.nombre_personaje(), self.destino()
        CARPETA_EXPRESIONES["ruta"] = os.path.join(destino, nombre, "emociones") if nombre and destino else ""

    def _rellenar_personajes(self):
        """Desplegable: sin personaje, los que tienen base en «Personajes» (y el actual) y «Nuevo personaje…»."""
        self._fijar_carpeta_expresiones()
        if not hasattr(self, "personaje"):
            return
        actual = self.nombre_personaje()
        nombres = {n for n, _r in bases_guardadas(self.destino()) if n}
        if actual:
            nombres.add(actual)
        self.personaje.clear()
        self.personaje.addItem(t("char_none"), "")
        for n in sorted(nombres, key=str.lower):
            self.personaje.addItem(n, n)
        self.personaje.insertSeparator(self.personaje.count())
        self.personaje.addItem(t("char_new"), None)
        self.personaje.setCurrentIndex(max(0, self.personaje.findData(actual)))

    def _cambio_personaje(self, indice):
        dato = self.personaje.itemData(indice)
        if dato is None:   # «Nuevo personaje…»
            nombre, ok = QInputDialog.getText(self, t("ask_char_title"), t("ask_char"))
            if ok and limpiar_nombre(nombre):
                self.poner_personaje(nombre)
            else:
                self._rellenar_personajes()   # vuelve al que estaba
            return
        guardar_ajuste("personaje", dato)
        self._fijar_carpeta_expresiones()
        self._expresiones_del_personaje()

    def asegurar_personaje(self):
        """Guardar, la base y el juego de gestos son de un personaje: si no hay ninguno elegido, se crea."""
        if self.nombre_personaje():
            return True
        nombre, ok = QInputDialog.getText(self, t("ask_char_title"), t("ask_char"))
        if not ok or not limpiar_nombre(nombre):
            return False
        self.poner_personaje(nombre)
        return True

    def poner_personaje(self, nombre):
        guardar_ajuste("personaje", limpiar_nombre(nombre.strip()) if nombre.strip() else "")
        self._rellenar_personajes()
        self._expresiones_del_personaje()

    def _expresiones_del_personaje(self):
        """Al cambiar de personaje, la cuadrícula enseña sus miniaturas (y genera las que le falten)."""
        if hasattr(self, "lista_expresiones"):
            self._rellenar_expresiones()
            self.miniaturas_que_faltan()

    def destino(self):
        """Carpeta donde se guarda ("" si no hay)."""
        if self.combo_destino.currentData() == "galeria":
            return nucleo.galeria_activa()[1]
        return leer_ajuste("carpeta", "")

    def guardar(self):
        if self.resultado is None:
            QMessageBox.information(self, t("app_title"), t("err_no_result"))
            return
        if not self.asegurar_personaje():
            return
        self._actualizar_destino()
        carpeta = self.destino()
        if not carpeta or not os.path.isdir(carpeta):
            if not self.elegir_carpeta():
                return
            carpeta = self.destino()
        carpeta = self.carpeta_personaje(carpeta)
        try:
            os.makedirs(carpeta, exist_ok=True)
        except OSError:
            pass
        dialogo = DialogoGuardar(self, carpeta, self.gesto)
        while True:
            if dialogo.exec_() != QDialog.Accepted:
                return
            nom = limpiar_nombre(dialogo.nombre.text())
            if nom:
                break
            QMessageBox.information(self, t("app_title"), t("msg_missing_name"))
        seccion = dialogo.seccion.currentText().strip()
        partes = [limpiar_nombre(p) for p in seccion.split("/")] if seccion and seccion != t("save_main") else []
        destino = os.path.join(carpeta, *[p for p in partes if p])
        ruta = os.path.join(destino, nom + ".png")
        if os.path.exists(ruta) and QMessageBox.question(self, t("app_title"), t("msg_exists", name=nom)) != QMessageBox.Yes:
            return
        try:
            os.makedirs(destino, exist_ok=True)
            ok = self.resultado.save(ruta, "PNG")
        except OSError:
            ok = False
        if not ok:
            QMessageBox.warning(self, t("app_title"), t("err_write", folder=destino))
            return
        self._avisar(t("st_saved", name=nom))

    def juego_completo(self):
        if self.origen is None:
            self.tomar()
            if self.origen is None:
                return
        if not self.asegurar_personaje():
            return
        self._actualizar_destino()
        carpeta = self.destino()
        if not carpeta or not os.path.isdir(carpeta):
            if not self.elegir_carpeta():
                return
            carpeta = self.destino()
        carpeta = self.carpeta_personaje(carpeta)
        encuadre = {k: self.valores[k] for k in nucleo.AJUSTES}   # el juego usa la zona y el margen elegidos
        # La carpeta emociones/ sale de la lista de Expresiones del usuario (con sus nombres y valores)
        propias = [(limpiar_nombre(nom), v) for nom, v in expresiones_guardadas().items() if limpiar_nombre(nom)]
        grupos = [(c, propias if c == "emociones" else g) for c, g in nucleo.JUEGO + [("cabeza", nucleo.CABEZA)]]
        tareas = [(cat, nom, dict(nucleo.valores(v), **encuadre)) for cat, gestos in grupos for nom, v in gestos]
        cats = ", ".join(t("cat_" + c) for c, _g in nucleo.JUEGO + [("cabeza", None)])
        if QMessageBox.question(self, t("app_title"), t("msg_set_confirm", count=len(tareas), folder=carpeta,
                                                         cats=cats)) != QMessageBox.Yes:
            return
        self.juego_carpeta, self.juego_hechas = carpeta, 0
        self._lanzar("juego", tareas)

    # --- destino: galería activa o carpeta propia
    def _vigilar_galeria(self):
        ruta = nucleo.ruta_galeria_ajustes()
        if os.path.isfile(ruta) and ruta not in self.vigilante.files():
            self.vigilante.addPath(ruta)

    def _galeria_cambiada(self, _ruta):
        self._vigilar_galeria()   # algunos programas sustituyen el archivo: se vuelve a vigilar
        self._actualizar_destino()

    def _actualizar_destino(self):
        if not hasattr(self, "combo_destino"):
            return
        self._vigilar_galeria()
        modo = leer_ajuste("destino", "galeria")
        self.combo_destino.clear()
        nombre, carpeta = nucleo.galeria_activa()
        if nucleo.galeria_instalada() or carpeta:
            texto = t("dest_gallery", name=nombre) if carpeta else t("dest_gallery_none")
            self.combo_destino.addItem(icono("galeria"), texto, "galeria")
            self.combo_destino.setItemData(0, carpeta or t("tip_gallery_none"), Qt.ToolTipRole)
        propia = leer_ajuste("carpeta", "")
        self.combo_destino.addItem(icono("carpeta"),
                                   t("dest_folder", folder=os.path.basename(propia)) if propia else t("dest_folder_none"),
                                   "carpeta")
        self.combo_destino.setItemData(self.combo_destino.count() - 1, propia or t("tip_dest_folder"), Qt.ToolTipRole)
        QTimer.singleShot(0, self._rellenar_personajes)   # los personajes dependen del destino
        i = self.combo_destino.findData(modo)
        self.combo_destino.setCurrentIndex(i if i >= 0 else 0)
        self.combo_destino.setToolTip(self.destino() or t("tip_dest_folder"))

    def _cambio_destino(self, _indice):
        modo = self.combo_destino.currentData()
        if modo == "carpeta" and not leer_ajuste("carpeta", ""):
            if not self.elegir_carpeta():
                guardar_ajuste("destino", "galeria")
                self._actualizar_destino()
                return
        guardar_ajuste("destino", modo)
        self._actualizar_destino()

    def elegir_carpeta(self):
        inicio = leer_ajuste("carpeta", "") or os.path.join(os.path.expanduser("~"), "Pictures")
        carpeta = QFileDialog.getExistingDirectory(self, t("dlg_folder"), inicio)
        if not carpeta:
            return False
        guardar_ajuste("carpeta", os.path.normpath(carpeta))
        guardar_ajuste("destino", "carpeta")
        self._actualizar_destino()
        return True

    # --- ayuda
    def mostrar_ayuda(self):
        dialogo = DialogoAyuda(self)
        dialogo.exec_()
        if dialogo.reabrir:
            QTimer.singleShot(0, self.mostrar_ayuda)


ICONO_CATEGORIA = {"bocas": "boca", "emociones": "gesto"}
PAGINA_CONTROLES = {"bocas": "boca", "emociones": ""}   # qué controles enseña cada icono
# Iconos de arriba: cada uno junta una o varias categorías de gestos (ojos y cejas van juntos)
PESTANAS = [("bocas", ["bocas"]), ("ojos", ["cejas", "ojos"]), ("cabeza", ["cabeza"]), ("emociones", ["emociones"])]
# Páginas de controles finos: los de cejas se enseñan con los de ojos
PAGINAS = [("boca", ["boca"]), ("ojos", ["cejas", "ojos"]), ("cabeza", ["cabeza"])]


# Colores de ojos para el retoque con IA (clave = palabra del prompt en inglés, valor = color de la muestra)
COLORES_OJOS = {"brown": "#6b3e1f", "blue": "#3b78c4", "green": "#3f8f4a", "gray": "#8a949c", "amber": "#c98a1c"}

def estilo_base():
    """Estilo de Krita AI para la IA del panel: el elegido en sus opciones o, si no, el que usas en Krita AI."""
    return leer_ajuste("base_estilo", "") or nucleo.estilo_krita_activo()

MINI = 64   # las miniaturas de expresiones son capturas de 64×64


def expresiones_guardadas():
    """{nombre: valores} de las expresiones, en orden. La primera vez se crean las de serie (Alegre,
    Sorpresa…) y «Mi gesto» como si las hubiera guardado el usuario: así se pueden cambiar o borrar igual."""
    guardadas = leer_ajuste("expresiones", None)
    if not leer_ajuste("expresiones_iniciadas", False):
        iniciales = {nombre_gesto("emociones", nom): dict(v) for nom, v in nucleo.EMOCIONES}
        iniciales[t("expr_mine")] = dict(nucleo.FAVORITO)
        iniciales.update(guardadas or {})
        guardadas = iniciales
        guardar_ajuste("expresiones", guardadas)
        guardar_ajuste("expresiones_iniciadas", True)
    return dict(guardadas or {})


def valores_de_expresion(valores):
    return {k: v for k, v in valores.items() if k not in nucleo.AJUSTES and v}



CARPETA_EXPRESIONES = {"ruta": ""}   # «<destino>/<Personaje>/emociones» del personaje elegido (la fija el panel)


def carpeta_miniaturas():
    """Con personaje, sus expresiones son imágenes de su carpeta en la galería («<Nombre>/emociones/»,
    la misma de «Generar todos los gestos»); sin personaje, capturas de 64×64 en los ajustes del plugin."""
    if CARPETA_EXPRESIONES["ruta"]:
        return CARPETA_EXPRESIONES["ruta"]
    from .idiomas import RUTA_AJUSTES
    return os.path.join(os.path.dirname(RUTA_AJUSTES), "expresiones_miniaturas")


def ruta_miniatura(nom):
    if CARPETA_EXPRESIONES["ruta"]:
        return os.path.join(CARPETA_EXPRESIONES["ruta"], limpiar_nombre(nom) + ".png")
    return os.path.join(carpeta_miniaturas(), hashlib.md5(nom.encode("utf-8")).hexdigest()[:16] + ".png")


def guardar_miniatura(nom, img):
    ruta = ruta_miniatura(nom)
    try:
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        if CARPETA_EXPRESIONES["ruta"]:   # en la galería: la imagen entera (la cuadrícula la reduce)
            img.save(ruta, "PNG")
            return
        cuadro_mini(img).save(ruta, "PNG")
    except OSError:
        pass


def cuadro_mini(img):
    reducida = img.scaled(MINI, MINI, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    cuadro = QImage(MINI, MINI, QImage.Format_ARGB32)
    cuadro.fill(Qt.white)
    p = QPainter(cuadro)
    p.drawImage((MINI - reducida.width()) // 2, (MINI - reducida.height()) // 2, reducida)
    p.end()
    return cuadro


def miniatura(nom):
    ruta = ruta_miniatura(nom)
    if os.path.exists(ruta):
        pm = QPixmap(ruta)
        if pm.width() > MINI or pm.height() > MINI:   # imagen de la galería: en pequeño, centrada sobre blanco
            pm = QPixmap.fromImage(cuadro_mini(pm.toImage()))
        return QIcon(pm)
    return icono_mas(False)   # aún sin captura: hueco vacío hasta que se genere


def icono_mas(con_mas=True):
    """Hueco de 64×64 (con un + para «Guardar actual»)."""
    pm = QPixmap(MINI, MINI)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(128, 128, 128), 1.5, Qt.DashLine))
    p.drawRoundedRect(2, 2, MINI - 4, MINI - 4, 6, 6)
    if con_mas:
        p.setPen(QPen(QColor(150, 150, 150), 3))
        p.drawLine(MINI // 2, 20, MINI // 2, MINI - 20)
        p.drawLine(20, MINI // 2, MINI - 20, MINI // 2)
    p.end()
    return QIcon(pm)


def nombre_corto(cat, nom):
    """Texto corto del botón: la letra y sonidos en las bocas, una palabra en el resto."""
    if cat == "bocas":
        return nombre_gesto(cat, nom).split(" (")[0].replace(" · ", " ")
    corto = t("gs_%s_%s" % (cat, nom))
    return nombre_gesto(cat, nom) if corto.startswith("gs_") else corto


def nombre_gesto(cat, nom):
    if not nom:
        return ""
    texto = t("gn_%s_%s" % (cat, nom))
    return nom.replace("_", " ") if texto.startswith("gn_") else texto


def categorias(carpeta):
    res = []
    for dirpath, dirnames, _f in os.walk(carpeta):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        rel = os.path.relpath(dirpath, carpeta)
        if rel != ".":
            res.append(rel.replace(os.sep, " / "))
    return sorted(res, key=str.lower)


class DialogoRetoque(QDialog):
    """Modelo, fuerza y descripción del retoque con IA."""

    def __init__(self, padre):
        super().__init__(padre)
        self.setWindowTitle(t("retouch_title"))
        self.setWindowIcon(icono("retoque"))
        capa = QVBoxLayout(self)
        nota = QLabel(t("retouch_note"))
        nota.setWordWrap(True)
        capa.addWidget(nota)
        form = QFormLayout()
        rec = {"modelos": [], "tile": "", "ipa": ""}
        comfy = nucleo.Comfy()
        if comfy.vivo():
            rec = nucleo.recursos_retoque(comfy)
        self.estilo = QComboBox()
        estilos = list(nucleo.estilos_krita())
        actual = estilo_base()
        self.estilo.addItems(estilos or [actual])
        self.estilo.setCurrentText(actual if actual in estilos or not estilos else estilos[0])
        self.estilo.setToolTip(t("tip_base_style"))
        form.addRow(t("base_style"), self.estilo)
        def deslizador(clave, defecto, consejo):
            fila = QHBoxLayout()
            d = QSlider(Qt.Horizontal)
            d.setRange(5, 80)
            d.setValue(round(float(leer_ajuste(clave, defecto)) * 100))
            d.setToolTip(t(consejo))
            valor = QLabel()
            valor.setMinimumWidth(34)
            d.valueChanged.connect(lambda v: valor.setText("%.2f" % (v / 100)))
            valor.setText("%.2f" % (d.value() / 100))
            fila.addWidget(d, 1)
            fila.addWidget(valor)
            return d, fila
        def explicar(clave):   # debajo de cada opción, en pequeño: para qué sirve y dónde se usa
            e = QLabel(t(clave))
            e.setWordWrap(True)
            e.setEnabled(False)
            form.addRow("", e)
        explicar("retouch_style_use")
        self.fuerza, fila = deslizador("gestos_fuerza", nucleo.RETOQUE_FUERZA_GESTOS, "tip_retouch_strength")
        form.addRow(t("retouch_strength"), fila)
        explicar("retouch_strength_use")
        self.fuerza_base, fila = deslizador("base_fuerza", nucleo.BASE_FUERZA, "tip_base_strength")
        form.addRow(t("base_strength"), fila)
        explicar("base_strength_use")
        self.fuerza_aplicar, fila = deslizador("aplicar_fuerza", nucleo.APLICAR_FUERZA, "apply_strength_use")
        form.addRow(t("apply_strength"), fila)
        explicar("apply_strength_use")
        self.texto = QLineEdit(leer_ajuste("retoque_texto", nucleo.RETOQUE_TEXTO))
        self.texto.setPlaceholderText(t("retouch_text_hint"))
        form.addRow(t("retouch_text"), self.texto)
        explicar("retouch_text_use")
        capa.addLayout(form)
        extras = QLabel(t("retouch_extras", tile=t("yes") if rec["tile"] else t("no"),
                          ipa=t("yes") if rec["ipa"] else t("no")) + "\n" +
                        t("retouch_faceid", ok=t("yes") if rec.get("faceid") else t("no")))
        extras.setWordWrap(True)
        extras.setEnabled(False)
        capa.addWidget(extras)
        botones = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        capa.addWidget(botones)
        self.resize(480, 0)

    def accept(self):
        guardar_ajuste("gestos_fuerza", self.fuerza.value() / 100)
        guardar_ajuste("base_fuerza", self.fuerza_base.value() / 100)
        guardar_ajuste("aplicar_fuerza", self.fuerza_aplicar.value() / 100)
        guardar_ajuste("retoque_texto", self.texto.text())
        guardar_ajuste("base_estilo", self.estilo.currentText())
        super().accept()


class DialogoVariantes(QDialog):
    """Las caras de «Generar base»: se pulsa la que se quiere usar."""

    def __init__(self, padre, imagenes, titulo=None, consejo=None, al_ver=None, al_recalcular=None):
        super().__init__(padre)
        self.setWindowTitle(titulo or t("base_pick"))
        self.consejo = consejo or t("base_pick_tip")
        self.al_ver, self.al_recalcular = al_ver, al_recalcular
        self.imagenes, self.elegida, self.actual = [], None, None
        capa = QVBoxLayout(self)
        self.fila = QHBoxLayout()
        capa.addLayout(self.fila)
        self.estado = QLabel(t("pick_hint"))
        self.estado.setEnabled(False)
        capa.addWidget(self.estado)
        botones = QHBoxLayout()
        self.boton_recalcular = boton(t("btn_recalc"), t("tip_recalc"), self._recalcular, "recalcular")
        self.boton_recalcular.setVisible(al_recalcular is not None)
        self.boton_aplicar = boton(t("btn_apply_pick"), t("tip_apply_pick"), self._aplicar, "ok")
        cancelar = boton(t("cancel"), "", self.reject, "mal")
        botones.setSpacing(16)   # centrados y separados
        botones.addStretch(1)
        botones.addWidget(self.boton_aplicar)
        botones.addWidget(self.boton_recalcular)
        botones.addWidget(cancelar)
        botones.addStretch(1)
        capa.addLayout(botones)
        self.poner(imagenes)

    def poner(self, imagenes):
        """Muestra estas variantes (al abrir y al recalcular) y deja vista la primera."""
        while self.fila.count():
            w = self.fila.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.imagenes, self.botones = list(imagenes), []
        for i, img in enumerate(self.imagenes):
            b = QToolButton()
            b.setCheckable(True)
            b.setIcon(QIcon(QPixmap.fromImage(img.scaled(220, 220, Qt.KeepAspectRatio, Qt.SmoothTransformation))))
            b.setIconSize(QSize(220, 220))
            b.setToolTip(self.consejo)
            b.clicked.connect(lambda _=False, i=i: self._ver(i))
            b.setStyleSheet("QToolButton:checked { border: 3px solid #43a047; border-radius: 4px; }")
            self.fila.addWidget(b)
            self.botones.append(b)
        self.estado.setText(t("pick_hint"))
        self.boton_recalcular.setEnabled(True)
        if self.imagenes:
            self._ver(0)
        else:
            self.boton_aplicar.setEnabled(False)

    def _ver(self, i):
        self.actual = i
        for j, b in enumerate(self.botones):
            b.setChecked(j == i)
        self.boton_aplicar.setEnabled(True)
        if self.al_ver is not None:
            self.al_ver(self.imagenes[i])

    def _recalcular(self):
        if self.al_recalcular is not None and self.al_recalcular():
            for b in self.botones:
                b.setEnabled(False)
            self.boton_aplicar.setEnabled(False)
            self.boton_recalcular.setEnabled(False)
            self.estado.setText(t("st_recalc"))

    def _aplicar(self):
        if self.actual is not None:
            self.elegida = self.imagenes[self.actual]
            self.accept()

    def _elegir(self, i):
        self.elegida = self.imagenes[i]
        self.accept()

    def elegir(self):
        return self.elegida if self.exec_() == QDialog.Accepted else None


CARPETA_BASES = "Personajes"   # todas las caras base juntas: Jinx_base_01.png, Ray_base_01.png…


def bases_guardadas(carpeta):
    """[(personaje, ruta)] de las caras base: las de «Personajes/» (el personaje sale del nombre del archivo)
    y, de versiones anteriores, las carpetas «base» del destino y de cada personaje. Ordenadas por personaje
    y, dentro, las más nuevas primero."""
    if not carpeta or not os.path.isdir(carpeta):
        return []
    lista = []

    def pngs(d):
        try:
            return [os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith(".png")]
        except OSError:
            return []
    for ruta in pngs(os.path.join(carpeta, CARPETA_BASES)):
        nom = os.path.splitext(os.path.basename(ruta))[0]
        lista.append((nom.rsplit("_base_", 1)[0] if "_base_" in nom else "", ruta))
    antiguas = [("", os.path.join(carpeta, "base"))]
    try:
        antiguas += [(d, os.path.join(carpeta, d, "base")) for d in os.listdir(carpeta)]
    except OSError:
        pass
    for personaje, d in antiguas:
        personaje = personaje[:-5] if personaje.endswith("_cara") else personaje
        lista += [(personaje, r) for r in pngs(d)]
    lista.sort(key=lambda x: (x[0].lower(), -os.path.getmtime(x[1])))
    return lista


class DialogoBases(QDialog):
    """«Aplicar base»: elige una cara base guardada (de cualquier personaje) u otra imagen cualquiera."""

    def __init__(self, padre, carpeta, personaje):
        super().__init__(padre)
        self.setWindowTitle(t("bases_title"))
        self.carpeta, self.ruta = carpeta, ""
        capa = QVBoxLayout(self)
        self.lista = QListWidget()
        self.lista.setViewMode(QListWidget.IconMode)
        self.lista.setIconSize(QSize(96, 96))
        self.lista.setGridSize(QSize(124, 124))
        self.lista.setResizeMode(QListWidget.Adjust)
        self.lista.setMovement(QListWidget.Static)
        self.lista.setWordWrap(True)
        elegida = None
        ultima = leer_ajuste("base_ruta", "")
        for nombre, ruta in bases_guardadas(carpeta):
            img = QImage(ruta)
            if img.isNull():
                continue
            archivo = os.path.splitext(os.path.basename(ruta))[0]
            numero = archivo.rsplit("_", 1)[-1].lstrip("0") if archivo.rsplit("_", 1)[-1].isdigit() else ""
            etiqueta = ("%s %s" % (nombre or t("bases_no_char"), numero)).strip()   # corto: «Maria 2»
            item = QListWidgetItem(QIcon(QPixmap.fromImage(img.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation))),
                                   etiqueta)
            item.setData(Qt.UserRole, ruta)
            item.setToolTip("%s\n%s" % (archivo, ruta))
            self.lista.addItem(item)
            # marcada: la última del personaje escrito; si no, la última que se usó
            if elegida is None and personaje and nombre.lower() == personaje.lower():
                elegida = item
            if ruta == ultima and not personaje:
                elegida = item
        if self.lista.count():
            self.lista.setCurrentItem(elegida or self.lista.item(0))
            capa.addWidget(self.lista, 1)
        else:
            capa.addWidget(QLabel(t("bases_none")))
        self.lista.itemDoubleClicked.connect(lambda _i: self.accept())
        botones = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        otra = botones.addButton(t("bases_other"), QDialogButtonBox.ActionRole)
        otra.clicked.connect(self._otra)
        botones.button(QDialogButtonBox.Ok).setEnabled(self.lista.count() > 0)
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        capa.addWidget(botones)
        self.resize(560, 420)

    def _otra(self):
        ruta, _f = QFileDialog.getOpenFileName(self, t("bases_other"), self.carpeta or "",
                                               "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if ruta:
            self.ruta = ruta
            self.done(QDialog.Accepted)

    def elegir(self):
        if self.exec_() != QDialog.Accepted:
            return ""
        if self.ruta:
            return self.ruta
        item = self.lista.currentItem()
        return item.data(Qt.UserRole) if item is not None else ""


class DialogoGuardar(QDialog):
    """Pide solo el nombre del GESTO (el archivo): el personaje ya va en la carpeta con su nombre."""

    def __init__(self, padre, carpeta, gesto):
        super().__init__(padre)
        self.setWindowTitle(t("save_title"))
        self.carpeta = carpeta
        form = QFormLayout(self)
        nombre = limpiar_nombre(gesto[1] or "")
        if not nombre:   # sin gesto conocido: gesto_01, gesto_02… (el primero libre)
            n = 1
            while any(os.path.exists(os.path.join(r, "gesto_%02d.png" % n)) for r, _d, _f in os.walk(carpeta)):
                n += 1
            nombre = "gesto_%02d" % n
        self.nombre = QLineEdit(nombre)
        self.nombre.setMinimumWidth(240)
        self.nombre.setToolTip(t("tip_save_name"))
        form.addRow(t("save_name"), self.nombre)
        self.seccion = QComboBox()
        self.seccion.setEditable(True)   # un nombre nuevo crea esa subcarpeta
        self.seccion.addItem(t("save_main"))
        self.seccion.addItems(categorias(carpeta))
        if gesto[0]:
            self.seccion.setCurrentText(gesto[0])
        form.addRow(t("save_category"), self.seccion)
        self.ruta = QLabel()
        self.ruta.setEnabled(False)
        self.ruta.setWordWrap(True)
        form.addRow(self.ruta)
        self.nombre.textChanged.connect(self._ruta)
        self.seccion.currentTextChanged.connect(self._ruta)
        self._ruta()
        botones = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        form.addRow(botones)
        self.nombre.setFocus()
        self.nombre.selectAll()

    def _ruta(self, _texto=""):
        seccion = self.seccion.currentText().strip()
        partes = [limpiar_nombre(p) for p in seccion.split("/")] if seccion and seccion != t("save_main") else []
        nom = limpiar_nombre(self.nombre.text()) or "…"
        self.ruta.setText(os.path.normpath(os.path.join(self.carpeta, *[p for p in partes if p], nom + ".png")))


def estado_instalacion():
    """Filas (tipo, texto) del estado: ok (verde), aviso (naranja), mal (rojo)."""
    filas = []
    comfy = nucleo.Comfy()
    url = html.escape(comfy.url)
    if comfy.vivo():
        filas.append(("ok", t("status_server_ok", url=url)))
        if comfy.tiene_nodo():
            filas.append(("ok", t("status_node_ok")))
        else:
            filas.append(("mal", t("status_node_missing", repo=nucleo.REPO_NODO)))
    else:
        filas.append(("mal", t("status_server_off", url=url)))
        en_disco = nucleo.nodo_en_disco()
        filas.append(("ok" if en_disco else "aviso", t("status_node_disk_ok" if en_disco else "status_node_disk_missing",
                                                     repo=nucleo.REPO_NODO)))
    nombre, carpeta = nucleo.galeria_activa()
    if nucleo.galeria_instalada():
        if carpeta:
            filas.append(("ok", t("status_gallery_ok", name=html.escape(nombre))))
        else:
            filas.append(("aviso", t("status_gallery_noactive")))
    else:
        filas.append(("aviso", t("status_gallery_missing", repo=nucleo.REPO_GALERIA)))
    return filas


class DialogoAyuda(QDialog):
    def __init__(self, padre=None):
        super().__init__(padre)
        self.reabrir = False
        self.setWindowTitle(t("help_title"))
        fuente = QFont(self.font())
        if fuente.pointSizeF() > 0:
            fuente.setPointSizeF(fuente.pointSizeF() * 1.2)
        self.setFont(fuente)
        pestanas = QTabWidget()
        pestanas.setIconSize(QSize(22, 22))

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            estado = estado_instalacion()
        finally:
            QApplication.restoreOverrideCursor()
        tipos = {tipo for tipo, _ in estado}
        resumen = "mal" if "mal" in tipos else ("aviso" if "aviso" in tipos else "ok")
        pagina, capa = self._pagina()
        for tipo, texto in estado:
            capa.addLayout(self._fila(tipo, texto))
        leyenda = QLabel(t("status_legend"))
        leyenda.setEnabled(False)
        capa.addWidget(leyenda)
        capa.addSpacing(10)
        fila = QHBoxLayout()
        fila.addWidget(QLabel(t("lang_label")))
        combo = QComboBox()
        combo.addItem(t("lang_auto"), "")
        for codigo, nombre_idioma in idiomas_disponibles().items():
            combo.addItem("%s (%s)" % (nombre_idioma, codigo), codigo)
        combo.setCurrentIndex(max(0, combo.findData(leer_ajuste("idioma", ""))))
        fila.addWidget(combo, 1)
        abrir = QToolButton()
        abrir.setIcon(icono("carpeta"))
        abrir.setToolTip(t("lang_open_folder"))
        abrir.clicked.connect(lambda: os.startfile(CARPETA_IDIOMAS))
        fila.addWidget(abrir)
        capa.addLayout(fila)

        def cambio(_i):
            cambiar(combo.currentData() or "")
            self.reabrir = True
            self.accept()
        combo.currentIndexChanged.connect(cambio)
        capa.addStretch(1)
        pestanas.addTab(pagina, icono(resumen), t("status_tab"))

        # «Cómo se usa»: pasos numerados, uno por línea.
        pagina, capa = self._pagina()
        for i in range(1, 5):
            capa.addLayout(self._fila("", t("help_%d" % i), numero=i))
        nota = QLabel(t("help_note"))
        nota.setWordWrap(True)
        nota.setEnabled(False)
        capa.addWidget(nota)
        capa.addStretch(1)
        pestanas.addTab(pagina, icono("ayuda"), t("help_tab"))

        # «Controles»: por grupos, cada control con lo que hace en negativo y en positivo.
        pagina, capa = self._pagina()
        colores = {"boca": "#e53935", "ojos": "#1e88e5", "cejas": "#8e24aa", "cabeza": "#00897b"}
        for grupo in nucleo.GRUPOS:
            titulo = QLabel(t("cat_" + grupo))
            f = QFont(self.font())
            f.setBold(True)
            titulo.setFont(f)
            titulo.setStyleSheet("color: white; background: %s; border-radius: 4px; padding: 2px 8px;"
                                 % colores[grupo])
            titulo.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            cabecera = QHBoxLayout()
            dibujo = QLabel()
            dibujo.setPixmap(icono(grupo).pixmap(30, 30))
            cabecera.addWidget(dibujo)
            cabecera.addWidget(titulo)
            cabecera.addStretch(1)
            capa.addSpacing(4)
            capa.addLayout(cabecera)
            for clave, _mi, _ma, _p, g in nucleo.CONTROLES:
                if g == grupo:
                    capa.addLayout(self._fila("", "<b>%s</b> — %s" % (t("ctl_" + clave), t("tip_ctl_" + clave))))
        capa.addStretch(1)
        pestanas.addTab(pagina, icono("controles"), t("controls_tab"))

        # «Botones»: icono + una línea.
        pagina, capa = self._pagina()
        for nombre_icono, clave in (("lienzo", "hb_take"), ("gesto", "hb_quick"), ("gesto", "hb_expr"), ("ojos", "hb_eye_color"),
                                    ("directo", "hb_live"), ("generar", "hb_generate"), ("retoque", "hb_retouch"), ("retoque", "hb_base"),
                                    ("aplicar_base", "hb_apply_base"),
                                    ("detener", "hb_stop"), ("ojos", "hb_preview"), ("capa", "hb_apply"),
                                    ("guardar", "hb_save"), ("galeria", "hb_char"), ("galeria", "hb_dest"), ("juego", "hb_set")):
            capa.addLayout(self._fila(nombre_icono, t(clave)))
        capa.addStretch(1)
        pestanas.addTab(pagina, icono("controles"), t("buttons_tab"))

        botones = QDialogButtonBox(QDialogButtonBox.Ok)
        botones.accepted.connect(self.accept)
        principal = QVBoxLayout(self)
        principal.addWidget(pestanas, 1)
        principal.addWidget(botones)
        self.resize(max(680, pestanas.tabBar().sizeHint().width() + 60), 500)

    def _pagina(self):
        contenido = QWidget()
        capa = QVBoxLayout(contenido)
        capa.setContentsMargins(16, 12, 16, 12)
        capa.setSpacing(10)
        desplazar = QScrollArea()
        desplazar.setWidgetResizable(True)
        desplazar.setFrameShape(QFrame.NoFrame)
        desplazar.setWidget(contenido)
        return desplazar, capa

    def _fila(self, tipo, texto, numero=None):
        fila = QHBoxLayout()
        marca = QLabel()
        marca.setFixedWidth(26)
        marca.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        if numero is not None:
            marca.setText(str(numero))
            marca.setFixedSize(24, 24)
            marca.setAlignment(Qt.AlignCenter)
            marca.setStyleSheet("color: white; background: #3949ab; border-radius: 12px; font-weight: bold;")
        elif tipo:
            marca.setPixmap(icono(tipo).pixmap(22, 22))
        else:
            marca.setText("•")
        etiqueta = QLabel(texto)
        etiqueta.setWordWrap(True)
        etiqueta.setTextFormat(Qt.RichText)
        etiqueta.setOpenExternalLinks(True)
        fila.addWidget(marca)
        fila.addWidget(etiqueta, 1)
        return fila


def boton(texto, ayuda, accion, nombre_icono=None):
    b = QToolButton()
    b.setToolTip(ayuda)
    if nombre_icono:
        b.setIcon(icono(nombre_icono))
        b.setIconSize(QSize(20, 20))
    if texto:
        b.setText(texto)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if nombre_icono else Qt.ToolButtonTextOnly)
    if accion is not None:
        b.clicked.connect(accion)
    return b


def icono_extremo(clave, maximo):
    """Mini dibujo en color de lo que hace un control en su mínimo o su máximo: solo la parte que cambia,
    sobre un trozo de piel, como en las hojas de animación (boca cerrada / abierta, ojo cerrado / abierto…)."""
    pix = QPixmap(48, 48)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    PIEL, SOMBRA, LINEA = QColor("#f6cfa6"), QColor("#e3ad80"), QColor("#4a2c20")
    BLANCO, IRIS, PUPILA = QColor("#ffffff"), QColor("#3d8bfd"), QColor("#14213d")
    LABIO, DENTRO, LENGUA, PELO = QColor("#e0565b"), QColor("#7b1e2b"), QColor("#f28b8b"), QColor("#7a4a2a")

    def lapiz(color=LINEA, grosor=2.2):
        p.setPen(QPen(color, grosor, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))

    def piel(rect=QRect(4, 8, 40, 32)):
        p.setPen(Qt.NoPen)
        p.setBrush(PIEL)
        p.drawRoundedRect(rect, 12, 12)

    def ojo(cx, cy, iris=(0, 0), abierto=1.0, ancho=12):
        """Ojo de anime: blanco, iris azul con pupila y brillo; «abierto» 0 = cerrado."""
        if abierto <= 0:
            lapiz(grosor=2.6)
            p.setBrush(Qt.NoBrush)
            camino = QPainterPath(QPointF(cx - ancho, cy - 1))
            camino.quadTo(QPointF(cx, cy + 6), QPointF(cx + ancho, cy - 1))
            p.drawPath(camino)
            for k in (-0.6, 0.0, 0.6):          # pestañas
                p.drawLine(QPointF(cx + ancho * k, cy + 2.5), QPointF(cx + ancho * k * 1.15, cy + 6))
            return
        alto = 7.5 * abierto
        forma = QPainterPath(QPointF(cx - ancho, cy))
        forma.quadTo(QPointF(cx, cy - alto * 1.7), QPointF(cx + ancho, cy))
        forma.quadTo(QPointF(cx, cy + alto * 1.5), QPointF(cx - ancho, cy))
        p.setPen(Qt.NoPen)
        p.setBrush(BLANCO)
        p.drawPath(forma)
        p.save()
        p.setClipPath(forma)
        r = min(6.5, 3.5 + alto * 0.4)
        c = QPointF(cx + iris[0], cy + iris[1])
        p.setBrush(IRIS)
        p.drawEllipse(c, r, r)
        p.setBrush(PUPILA)
        p.drawEllipse(c, r * 0.5, r * 0.5)
        p.setBrush(BLANCO)
        p.drawEllipse(c + QPointF(-r * 0.35, -r * 0.4), r * 0.25, r * 0.25)
        p.restore()
        lapiz(grosor=2.6)
        p.setBrush(Qt.NoBrush)
        arriba = QPainterPath(QPointF(cx - ancho - 1, cy + 1))
        arriba.quadTo(QPointF(cx, cy - alto * 1.7), QPointF(cx + ancho + 1, cy))
        p.drawPath(arriba)                       # párpado superior más marcado
        lapiz(grosor=1.2)
        abajo = QPainterPath(QPointF(cx - ancho + 2, cy + 1))
        abajo.quadTo(QPointF(cx, cy + alto * 1.5), QPointF(cx + ancho - 2, cy + 1))
        p.drawPath(abajo)

    def ceja(x0, y0, x1, y1, curva=0.0):
        lapiz(PELO, 3.4)
        p.setBrush(Qt.NoBrush)
        camino = QPainterPath(QPointF(x0, y0))
        camino.quadTo(QPointF((x0 + x1) / 2, (y0 + y1) / 2 - curva), QPointF(x1, y1))
        p.drawPath(camino)

    def boca(ancho, abre, curva=0.0, cy=26, dientes=False):
        """Boca: «abre» altura de la abertura; «curva» > 0 sonrisa, < 0 tristeza."""
        izq, der = QPointF(24 - ancho, cy - curva), QPointF(24 + ancho, cy - curva)
        if abre <= 0.5:
            lapiz(LABIO, 3.4)
            p.setBrush(Qt.NoBrush)
            camino = QPainterPath(izq)
            camino.quadTo(QPointF(24, cy + curva * 1.4), der)
            p.drawPath(camino)
            return
        forma = QPainterPath(izq)
        forma.quadTo(QPointF(24, cy - abre * 0.75 + curva), der)
        forma.quadTo(QPointF(24, cy + abre * 1.35 + curva), izq)
        p.setPen(Qt.NoPen)
        p.setBrush(DENTRO)
        p.drawPath(forma)
        p.save()
        p.setClipPath(forma)
        p.setBrush(LENGUA)
        p.drawEllipse(QPointF(24, cy + abre * 0.95 + curva), ancho * 0.6, abre * 0.45)
        if dientes:
            p.setBrush(BLANCO)
            p.drawRect(QRect(int(24 - ancho), int(cy - abre), int(2 * ancho), int(abre * 0.55)))
        p.restore()
        lapiz(LABIO, 2.6)
        p.setBrush(Qt.NoBrush)
        p.drawPath(forma)

    def cara(dx=0.0, dy=0.0, giro=0.0):
        """Cabeza de anime en color con los rasgos desplazados (girar / asentir) o toda girada (ladear)."""
        p.save()
        p.translate(24, 25)
        p.rotate(giro)
        lapiz(grosor=1.8)
        p.setBrush(PIEL)
        p.drawEllipse(QPointF(0, 0), 15, 18)
        p.setPen(Qt.NoPen)
        p.setBrush(PELO)
        flequillo = QPainterPath(QPointF(-16, -2))
        flequillo.cubicTo(QPointF(-18, -24), QPointF(18, -24), QPointF(16, -2))
        flequillo.quadTo(QPointF(8, -12 + dy * 0.3), QPointF(2 + dx * 0.5, -6 + dy * 0.3))
        flequillo.quadTo(QPointF(-6, -13 + dy * 0.3), QPointF(-16, -2))
        p.drawPath(flequillo)
        for x in (-6, 6):
            p.setBrush(BLANCO)
            p.drawEllipse(QPointF(x + dx, 1 + dy), 3.6, 3.0)
            p.setBrush(IRIS)
            p.drawEllipse(QPointF(x + dx * 1.15, 1.2 + dy), 2.0, 2.2)
        p.setBrush(LABIO)
        p.drawEllipse(QPointF(dx, 11 + dy * 0.8), 3.2, 1.4)
        lapiz(SOMBRA, 1.6)
        p.drawLine(QPointF(dx * 1.3, 4.5 + dy), QPointF(dx * 1.3 + (1.2 if dx >= 0 else -1.2), 7.5 + dy))
        p.restore()

    s = 1 if maximo else -1
    if clave == "rotate_yaw":            # + gira hacia la derecha de la imagen
        cara(dx=6 * s)
    elif clave == "rotate_pitch":        # − levanta la cabeza, + la baja
        cara(dy=5 * s)
    elif clave == "rotate_roll":         # + inclina en el sentido de las agujas del reloj
        cara(giro=20 * s)
    elif clave == "blink":               # − cierra, + abre mucho
        piel()
        ojo(24, 25, abierto=1.4 if maximo else 0, ancho=14)
    elif clave == "wink":                # 0 ambos abiertos, máximo un guiño
        piel(QRect(2, 10, 44, 28))
        ojo(13, 25, ancho=9, abierto=0.85)
        ojo(35, 25, ancho=9, abierto=0 if maximo else 0.85)
    elif clave == "pupil_x":
        piel()
        ojo(24, 25, iris=(6 * s, 0), ancho=14)
    elif clave == "pupil_y":             # + mira arriba
        piel()
        ojo(24, 26, iris=(0, -6 * s), abierto=1.6, ancho=14)
    elif clave == "eyebrow":             # − frunce (enfado), + sube (sorpresa): así se ve en los dibujos
        piel(QRect(4, 4, 40, 40))
        ojo(24, 32, abierto=0.85, ancho=13)
        if maximo:
            ceja(9, 15, 39, 14, curva=9)
        else:
            ceja(9, 13, 34, 22)
    elif clave == "aaa":                 # − labios apretados, + muy abierta
        piel()
        if maximo:
            boca(13, 14, cy=19, dientes=True)
        else:
            boca(17, 5, dientes=True)       # labios juntos y estirados (más claro que una simple línea)
    elif clave == "eee":                 # − estrecha, + estirada
        piel()
        if maximo:
            boca(17, 5, dientes=True)
        else:
            boca(7, 4)
    elif clave == "woo":                 # − ancha, + redonda (O)
        piel()
        if maximo:
            lapiz(LABIO, 3.2)
            p.setBrush(DENTRO)
            p.drawEllipse(QPointF(24, 25), 6.5, 8.5)
        else:
            boca(16, 4)
    elif clave == "smile":               # − triste, + sonrisa
        piel()
        boca(15, 0, curva=6 * s, cy=25)
    elif clave == "crop_factor":         # zona pequeña / grande alrededor de la cara
        lapiz(grosor=1.4)
        p.setBrush(PIEL)
        p.drawEllipse(QPointF(24, 25), 7, 9)
        p.setPen(Qt.NoPen)
        p.setBrush(PELO)
        p.drawChord(QRect(16, 15, 16, 12), 0, 180 * 16)
        lado = 21 if maximo else 11
        p.setPen(QPen(QColor("#ffb300"), 2.2, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRect(24 - lado, 25 - lado, 2 * lado, 2 * lado - 1))
    elif clave == "margen":              # sin margen / con margen blanco alrededor
        # el dibujo no cambia; el margen blanco crece hacia fuera
        fuera = 10 if maximo else 1
        p.setPen(QPen(QColor("#9e9e9e"), 2))
        p.setBrush(BLANCO)
        p.drawRect(QRect(13 - fuera, 13 - fuera, 22 + 2 * fuera, 22 + 2 * fuera))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#7fb3e6"))
        p.drawRect(QRect(13, 13, 22, 22))
        p.setBrush(PIEL)
        p.drawEllipse(QPointF(24, 25), 5, 6.5)
    p.end()
    return QIcon(pix)


def icono(nombre):
    """Iconos de color dibujados con código (64x64), con el mismo estilo que los otros plugins."""
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    blanco = QColor(255, 255, 255)

    def circulo(color):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(2, 2, 60, 60)

    def letra(texto, tam):
        f = QFont(QApplication.font())
        f.setPixelSize(tam)
        f.setBold(True)
        p.setFont(f)
        p.setPen(blanco)
        p.drawText(pix.rect(), Qt.AlignCenter, texto)

    if nombre == "ayuda":
        circulo("#f9a825")
        letra("?", 44)
    elif nombre == "lienzo":           # azul con una cara sonriente
        circulo("#1e88e5")
        p.setPen(QPen(blanco, 5, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(14, 14, 36, 36)
        p.drawArc(22, 24, 20, 18, 200 * 16, 140 * 16)
        p.setBrush(blanco)
        p.drawEllipse(24, 24, 3, 3)
        p.drawEllipse(37, 24, 3, 3)
    elif nombre == "boca":             # rojo con unos labios abiertos
        circulo("#e53935")
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        labios = QPainterPath()   # labio superior con «arco de Cupido» y labio inferior
        labios.moveTo(8, 32)
        labios.cubicTo(18, 20, 26, 20, 32, 25)
        labios.cubicTo(38, 20, 46, 20, 56, 32)
        labios.quadTo(32, 54, 8, 32)
        p.drawPath(labios)
        p.setBrush(QColor("#8e1b1b"))
        abertura = QPainterPath()
        abertura.moveTo(14, 32)
        abertura.quadTo(32, 28, 50, 32)
        abertura.quadTo(32, 40, 14, 32)
        p.drawPath(abertura)
    elif nombre == "ojos":             # azul con un ojo
        circulo("#1e88e5")
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        ojo = QPainterPath()
        ojo.moveTo(10, 32)
        ojo.quadTo(32, 12, 54, 32)
        ojo.quadTo(32, 52, 10, 32)
        p.drawPath(ojo)
        p.setBrush(QColor("#0d47a1"))
        p.drawEllipse(24, 24, 16, 16)
        p.setBrush(blanco)
        p.drawEllipse(33, 27, 4, 4)
    elif nombre == "cejas":            # morado con dos cejas y los ojos debajo
        circulo("#8e24aa")
        p.setPen(QPen(blanco, 6, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(12, 18, 18, 14, 30 * 16, 120 * 16)
        p.drawArc(34, 18, 18, 14, 30 * 16, 120 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        p.drawEllipse(17, 34, 8, 8)
        p.drawEllipse(39, 34, 8, 8)
    elif nombre == "cabeza":           # verde azulado con una cabeza y una flecha de giro
        circulo("#00897b")
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        p.drawEllipse(20, 16, 22, 26)
        p.setBrush(QColor("#00897b"))
        p.drawEllipse(34, 26, 4, 4)
        p.setPen(QPen(blanco, 4, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(12, 30, 40, 20, 200 * 16, 140 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        p.drawPolygon(QPolygonF([QPointF(47, 34), QPointF(54, 42), QPointF(44, 44)]))
    elif nombre == "controles":        # índigo con tres deslizadores
        circulo("#3949ab")
        for y, x in ((20, 40), (32, 24), (44, 34)):
            p.setPen(QPen(blanco, 4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(16, y, 48, y)
            p.setPen(Qt.NoPen)
            p.setBrush(blanco)
            p.drawEllipse(QPointF(x, y), 5, 5)
    elif nombre == "directo":          # ámbar con un rayo
        circulo("#fb8c00")
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        p.drawPolygon(QPolygonF([QPointF(36, 10), QPointF(18, 36), QPointF(30, 36), QPointF(26, 54),
                                 QPointF(46, 26), QPointF(34, 26)]))
    elif nombre == "gesto":            # rosa con una cara guiñando
        circulo("#d81b60")
        p.setPen(QPen(blanco, 5, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(20, 28, 24, 16, 200 * 16, 140 * 16)
        p.drawLine(36, 24, 44, 24)
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        p.drawEllipse(20, 20, 7, 7)
    elif nombre == "generar":          # morado con destellos
        circulo("#8e24aa")
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        for cx, cy, r in ((29, 35, 17), (45, 19, 8)):
            c = r * 0.28
            p.drawPolygon(QPolygonF([QPointF(cx, cy - r), QPointF(cx + c, cy - c), QPointF(cx + r, cy),
                                     QPointF(cx + c, cy + c), QPointF(cx, cy + r), QPointF(cx - c, cy + c),
                                     QPointF(cx - r, cy), QPointF(cx - c, cy - c)]))
    elif nombre == "retoque":          # verde con un pincel y un destello
        circulo("#2e7d32")
        p.setPen(QPen(blanco, 7, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(20, 46), QPointF(40, 26))
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        p.drawEllipse(QPointF(18, 48), 6, 6)
        cx, cy, r = 44, 19, 9
        c = r * 0.3
        p.drawPolygon(QPolygonF([QPointF(cx, cy - r), QPointF(cx + c, cy - c), QPointF(cx + r, cy),
                                 QPointF(cx + c, cy + c), QPointF(cx, cy + r), QPointF(cx - c, cy + c),
                                 QPointF(cx - r, cy), QPointF(cx - c, cy - c)]))
    elif nombre == "aplicar_base":     # morado: una cara que entra en el recuadro
        circulo("#7b1fa2")
        p.setPen(QPen(blanco, 4, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(30, 14, 22, 26), 4, 4)
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        p.drawEllipse(QPointF(22, 40), 11, 12)
        p.setPen(QPen(QColor("#7b1fa2"), 3))
        p.drawPoint(QPointF(18, 38))
        p.drawPoint(QPointF(26, 38))
    elif nombre == "recalcular":       # azul con dos flechas en círculo
        circulo("#1e88e5")
        p.setPen(QPen(blanco, 6, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(16, 16, 32, 32), 30 * 16, 150 * 16)
        p.drawArc(QRectF(16, 16, 32, 32), 210 * 16, 150 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        p.drawPolygon(QPolygonF([QPointF(10, 30), QPointF(22, 30), QPointF(16, 39)]))
        p.drawPolygon(QPolygonF([QPointF(54, 34), QPointF(42, 34), QPointF(48, 25)]))
    elif nombre == "detener":
        circulo("#e53935")
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        p.drawRoundedRect(20, 20, 24, 24, 3, 3)
    elif nombre == "capa":             # verde azulado con capas
        circulo("#00897b")
        p.setPen(QPen(QColor("#00897b"), 3))
        p.setBrush(blanco)
        for y in (34, 22):
            p.drawPolygon(QPolygonF([QPointF(32, y - 10), QPointF(50, y), QPointF(32, y + 10), QPointF(14, y)]))
    elif nombre == "guardar":
        circulo("#43a047")
        p.setPen(QPen(blanco, 9, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(32, 17, 32, 47)
        p.drawLine(17, 32, 47, 32)
    elif nombre == "juego":            # índigo con cuadrícula
        circulo("#3949ab")
        p.setPen(Qt.NoPen)
        p.setBrush(blanco)
        for x in (15, 28, 41):
            for y in (15, 28, 41):
                p.drawRoundedRect(x, y, 9, 9, 2, 2)
    elif nombre == "galeria":
        circulo("#00897b")
        p.setPen(QPen(blanco, 4))
        p.setBrush(QColor("#00897b"))
        p.drawRoundedRect(14, 14, 26, 22, 4, 4)
        p.setBrush(blanco)
        p.drawRoundedRect(24, 26, 26, 22, 4, 4)
    elif nombre == "carpeta":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#d99a1e"))
        p.drawRoundedRect(4, 12, 26, 14, 4, 4)
        p.drawRoundedRect(4, 18, 56, 38, 5, 5)
        p.setBrush(QColor("#f6c143"))
        p.drawRoundedRect(4, 25, 56, 31, 5, 5)
    elif nombre == "ok":
        circulo("#43a047")
        p.setPen(QPen(blanco, 8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(QPolygonF([QPointF(18, 33), QPointF(28, 43), QPointF(46, 22)]))
    elif nombre == "aviso":
        circulo("#fb8c00")
        letra("!", 44)
    elif nombre == "mal":
        circulo("#e53935")
        p.setPen(QPen(blanco, 8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(21, 21, 43, 43)
        p.drawLine(43, 21, 21, 43)
    p.end()
    return QIcon(pix)


def registrar():
    Krita.instance().addDockWidgetFactory(
        DockWidgetFactory("expresionesCara", DockWidgetFactoryBase.DockRight, PanelExpresiones))
