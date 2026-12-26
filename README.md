# 🙂 Expressions for Krita

*(En español: [LEEME.md](LEEME.md))*

![Krita](https://img.shields.io/badge/Krita-5.2%2B-3860A8?logo=krita&logoColor=white)
![Platform](https://img.shields.io/badge/platform-Windows-0078D6?logo=windows&logoColor=white)

An unofficial Krita plugin that adds an **🙂 Expressions** panel: change the mouth, eyes, eyebrows and head turn of a face on the canvas with **Advanced LivePortrait** (*Expression Editor* node), using the local server from Krita AI Diffusion. No need to switch to the custom workflow mode.

## ✨ Features

- 🖼️ **Take from canvas**: uses the selection (or the whole canvas) as the base face. If the selection has a shape (lasso, ellipse…), the result keeps that transparency.
- 🎚️ **Controls** in tabs: *Mouth* (open, stretch, round, smile), *Eyes* (eyelids, wink, gaze), *Eyebrows* and *Head* (turn, nod, tilt).
- ⚡ **Live**: the preview updates as you move a control (≈0.5 s per change after the first load). Hold the mouse down on the preview to compare with the original.
- 🎭 **Quick gestures**: mouths named with **Rhubarb Lip Sync** letters (A…H, X), eyes, eyebrows and three-quarter head turns.
- 😊 **Expressions**: a grid of thumbnails that sets the whole face in one click. Save your own and right-click to update their image or values, rename or delete them.
- 👁️ **Eye color**: lock it so the AI doesn't make one up.
- 🤖 **AI retouch** *(optional)*: repaints only what changed with your Krita AI style, the base's seed and FaceID to keep the same face.
- 🌟 **Base**: refines the face with your Krita AI style; you pick among the variants and it's saved (with its seed) in the 'Personajes' folder as `Name_base_01.png`.
- 🔁 **Base: face** and **Base: style**: pick a face from 'Personajes' (any character) or another image and AI refines the selected face to have it, without pasting anything, so it works on turned faces too. *Base: face* takes only the features (like Krita AI's Face layer); *Base: style* also takes its style (like the Reference layer). You see each variant on the canvas before applying it and can recalculate them.
- 🧩 **Apply as layer**: adds the result in the same place the face came from.
- 💾 **Save…** with a name and category, to the **active gallery** of [Reference Gallery](https://github.com/Abuelitovip/krita-reference-gallery), or to **your own folder** if you don't have it.
- 👄 **Prepare for animation**: the mouth for each letter for any of the character's expressions, made from its own image so only the mouth changes, plus the same expression looking left and right.
- 🏢 **Office collection**: 24 expressions with intent (“Monday, 8 a.m.”, “Holding back laughter”, “Not convinced”…) that work for any character.
- 🗂️ **Generate all gestures**: one image per gesture of the same face (mouths, eyes, eyebrows, your expressions, head), each in its category — material for animating characters and syncing the mouth to audio.
- ❓ **Help and status**: checks the server, node and gallery. English and Spanish; more languages can be added without touching the code.

## 🧰 Requirements

- 🖌️ Krita 5.2+ with [Krita AI Diffusion](https://github.com/Acly/krita-ai-diffusion) and its local server (or your own ComfyUI set up in AI Diffusion).
- 🧠 The [Advanced LivePortrait](https://github.com/PowerHouseMan/ComfyUI-AdvancedLivePortrait) node on that server (the installer offers to install it if missing). It downloads its models the first time.
- 🤖 Only for AI retouch, Base, Base: face and Base: style: a Stable Diffusion model in Krita AI (SD 1.5 or SDXL) and, to keep the face, IP-Adapter FaceID with insightface (Krita AI's «Face» package).
- ✅ The installer checks all of this and says what's missing; it never downloads anything without asking.
- 🗂️ Optional: [Reference Gallery](https://github.com/Abuelitovip/krita-reference-gallery) to save straight into your galleries. Without it, the panel uses its own folder.

## 📦 Installation

1. Close Krita completely.
2. Unzip this project into any folder.
3. *(Optional)* Double-click `COMPROBAR.bat` ("check") to see what's missing, without changing anything.
4. Double-click `INSTALAR.bat` ("install"). It copies the plugin to `%APPDATA%\krita\pykrita\expresiones` and enables it (an earlier version is backed up first to `%APPDATA%\krita\copias_plugin`).
5. Open Krita. If the panel doesn't show up: **Settings → Dockers → Expressions**.

To remove it: close Krita and double-click `DESINSTALAR.bat` ("uninstall"). Your saved images are not deleted.

## 🧩 ComfyUI workflow (without the plugin)

The [comfyui/cambia_gestos_cara.json](comfyui/cambia_gestos_cara.json) workflow does the same basic job by hand, so you can see how it works, use it without the plugin or change it for your own tests.

- **In Krita AI Diffusion:** open the *Custom workflow* mode, choose *Import from file…* and pick the JSON. It changes the face inside your selection, and the controls (head, eyes, gaze, brows, mouth) appear as sliders.
- **In ComfyUI:** drag the JSON onto the window to see and edit the nodes. It uses the Krita nodes (`ETN_*`), so to run it outside Krita, replace the canvas and output nodes with *Load Image* and *Preview Image*.
- **Nodes needed:** [ComfyUI-AdvancedLivePortrait](https://github.com/PowerHouseMan/ComfyUI-AdvancedLivePortrait) and [comfyui-inpaint-nodes](https://github.com/Acly/comfyui-inpaint-nodes); the Krita AI Diffusion server already includes the second one.

## 🌐 Languages

Copy `plugin/expresiones/idiomas/en.json`, rename it with your language code (`fr.json`…) and translate only the text on the right. Anything missing falls back to English.

## 🙏 Credits

- [Krita AI Diffusion](https://github.com/Acly/krita-ai-diffusion) by Acly.
- [ComfyUI-AdvancedLivePortrait](https://github.com/PowerHouseMan/ComfyUI-AdvancedLivePortrait) by PowerHouseMan, based on [LivePortrait](https://github.com/KwaiVGI/LivePortrait).
