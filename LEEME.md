# 🙂 Expresiones para Krita

*(In English: [README.md](README.md))*

![Krita](https://img.shields.io/badge/Krita-5.2%2B-3860A8?logo=krita&logoColor=white)
![Plataforma](https://img.shields.io/badge/plataforma-Windows-0078D6?logo=windows&logoColor=white)

Un plugin no oficial para Krita que añade el panel **🙂 Expresiones**: cambia boca, ojos, cejas y giro de cabeza de una cara del lienzo con **Advanced LivePortrait** (nodo *Expression Editor*), usando el servidor local de Krita AI Diffusion. No hace falta cambiar al modo de flujos personalizados.

## ✨ Funciones

- 🖼️ **Tomar del lienzo**: usa como cara base la selección (o el lienzo entero). Si la selección tiene forma (lazo, elipse…), el resultado conserva esa transparencia.
- 🎚️ **Controles** por pestañas: *Boca* (abrir, estirar, redondear, sonrisa), *Ojos* (párpados, guiño, mirada), *Cejas* y *Cabeza* (girar, asentir, inclinar).
- ⚡ **En directo**: la vista previa se actualiza al mover un control (≈0,5 s por cambio después de la primera carga). Mantén pulsada la vista previa para comparar con la original.
- 🎭 **Gestos rápidos**: bocas con las letras de **Rhubarb Lip Sync** (A…H, X), ojos, cejas y tres cuartos de cabeza.
- 😊 **Expresiones**: cuadrícula con miniaturas que ajusta toda la cara de un clic. Guarda las tuyas y, con clic derecho, actualiza su imagen o sus valores, renómbralas o elimínalas.
- 👁️ **Color de ojos**: fíjalo para que la IA no se lo invente.
- 🤖 **Retoque con IA** *(opcional)*: repinta solo lo que cambió con tu estilo de Krita AI, la semilla de la base y FaceID para mantener la misma cara.
- 🌟 **Base**: refina la cara con tu estilo de Krita AI, eliges entre las variantes y queda guardada (con su semilla) en la carpeta «Personajes» como `Nombre_base_01.png`.
- 🔁 **Base: cara** y **Base: estilo**: eliges una cara de «Personajes» (de cualquier personaje) u otra imagen y la IA refina la cara seleccionada para que tenga esa cara, sin pegar nada, así que funciona también con caras giradas. *Base: cara* coge solo los rasgos (como la capa Face de Krita AI); *Base: estilo* coge también su estilo (como la capa Reference). Ves cada variante en el lienzo antes de aplicarla y puedes recalcularlas.
- 🧩 **Aplicar como capa**: añade el resultado en el mismo sitio de donde salió la cara.
- 💾 **Guardar…** con nombre y categoría, en la **galería activa** de [Galería de referencias](https://github.com/Abuelitovip/krita-reference-gallery) o en una **carpeta propia** si no la tienes.
- 👄 **Preparar para animar**: las bocas de cada letra para cualquier gesto del personaje, sacadas de su propia imagen para que solo cambie la boca, y el mismo gesto mirando a izquierda y derecha.
- 🏢 **Colección de oficina**: 24 expresiones con intención («Lunes a las 8», «Aguantando la risa», «No me convence»…) que valen para cualquier personaje.
- 🗂️ **Generar todos los gestos**: una imagen por gesto de la misma cara (bocas, ojos, cejas, tus expresiones, cabeza), cada una en su categoría. Es el material para animar personajes y sincronizar la boca con el audio.
- ❓ **Ayuda y estado**: comprueba servidor, nodo y galería. Español e inglés; se pueden añadir idiomas sin tocar el código.

## 🧰 Requisitos

- 🖌️ Krita 5.2+ con [Krita AI Diffusion](https://github.com/Acly/krita-ai-diffusion) y su servidor local (o un ComfyUI propio configurado en AI Diffusion).
- 🧠 El nodo [Advanced LivePortrait](https://github.com/PowerHouseMan/ComfyUI-AdvancedLivePortrait) en ese servidor (si falta, el instalador ofrece instalarlo). La primera vez descarga sus modelos.
- 🤖 Solo para el retoque con IA, «Base», «Base: cara» y «Base: estilo»: un modelo de Stable Diffusion en Krita AI (SD 1.5 o SDXL) y, para mantener la cara, IP-Adapter FaceID con insightface (paquete «Face» de Krita AI).
- ✅ El instalador comprueba todo esto y dice lo que falta; nunca descarga nada sin preguntar.
- 🗂️ Opcional: [Galería de referencias](https://github.com/Abuelitovip/krita-reference-gallery) para guardar directamente en tus galerías. Sin ella, el panel usa su propia carpeta.

## 📦 Instalación

1. Cierra Krita del todo.
2. Descomprime este proyecto en cualquier carpeta.
3. *(Opcional)* Doble clic en `COMPROBAR.bat` para ver qué falta, sin cambiar nada.
4. Doble clic en `INSTALAR.bat`. Copia el plugin a `%APPDATA%\krita\pykrita\expresiones` y lo activa (si había una versión anterior, guarda antes una copia en `%APPDATA%\krita\copias_plugin`).
5. Abre Krita. Si no ves el panel: **Preferencias → Paneles → Expresiones**.

Para quitarlo: cierra Krita y doble clic en `DESINSTALAR.bat`. No borra las imágenes que hayas guardado.

## 🧩 Plantilla de ComfyUI (sin el plugin)

La plantilla [comfyui/cambia_gestos_cara.json](comfyui/cambia_gestos_cara.json) hace lo básico a mano, para ver cómo funciona, usarlo sin el plugin o retocarlo a tu gusto para pruebas.

- **En Krita AI Diffusion:** abre el modo *Flujo personalizado*, elige *Importar desde archivo…* y selecciona el JSON. Cambia la cara de tu selección y los controles (cabeza, ojos, mirada, cejas, boca) salen como deslizadores.
- **En ComfyUI:** arrastra el JSON a la ventana para ver y cambiar los nodos. Usa los nodos de Krita (`ETN_*`); para usarla fuera de Krita, cambia los de lienzo y salida por *Load Image* y *Preview Image*.
- **Nodos necesarios:** [ComfyUI-AdvancedLivePortrait](https://github.com/PowerHouseMan/ComfyUI-AdvancedLivePortrait) y [comfyui-inpaint-nodes](https://github.com/Acly/comfyui-inpaint-nodes); el servidor de Krita AI Diffusion ya trae el segundo.

## 🌐 Idiomas

Copia `plugin/expresiones/idiomas/en.json`, renómbralo con el código de tu idioma (`fr.json`…) y traduce solo el texto de la derecha. Lo que falte sale en inglés.

## 🙏 Créditos

- [Krita AI Diffusion](https://github.com/Acly/krita-ai-diffusion) de Acly.
- [ComfyUI-AdvancedLivePortrait](https://github.com/PowerHouseMan/ComfyUI-AdvancedLivePortrait) de PowerHouseMan, basado en [LivePortrait](https://github.com/KwaiVGI/LivePortrait).
