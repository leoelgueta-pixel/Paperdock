<div align="center">

# PaperDock

**100% Offline, Open-Source Document Management, Scanning & Workflow Automation for Windows**  
*A modern, multi-brand alternative to PaperPort and Kyocera DMConnect.*

[![Latest Release](https://img.shields.io/github/v/release/leoelgueta-pixel/Paperdock?style=flat-square&color=2563eb)](https://github.com/leoelgueta-pixel/Paperdock/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?style=flat-square&logo=windows)](https://github.com/leoelgueta-pixel/Paperdock/releases)
[![Privacy](https://img.shields.io/badge/OCR-100%25%20Offline-orange?style=flat-square)](#english)

[🇺🇸 English](#english) • [🇪🇸 Español](#español) • [⬇️ Download Latest (`v1.3.0`)](https://github.com/leoelgueta-pixel/Paperdock/releases/latest)

</div>

---

<!-- Save your Dark Mode screenshot as docs/paperdock-ui.png to display it here -->
![PaperDock Main Interface](docs/paperdock-ui.png)

---

<a id="english"></a>
## 🇺🇸 English

**PaperDock** is a fast, free, and completely offline desktop application for Windows designed to scan, organize, OCR, split, convert, and route documents automatically—without subscriptions, cloud lock-in, or brand restrictions.

Built with **Python (PySide6)**, **RapidOCR**, **PyMuPDF**, and a native **.NET 8 scanning worker**, PaperDock works with virtually any TWAIN/WIA scanner or network multifunction printer (Kyocera, Brother, HP, Lexmark, Ricoh, Epson, Canon, Xerox).

### ✨ Key Features (up to `v1.3.0`)

* **Visual Document Workspace & Multi-Brand Scanning (`v1.0.0`)**
  * Scan directly to PDF via TWAIN/WIA (Simplex/Duplex ADF, Flatbed, DPI & Color controls).
  * Browse local folders and **SMB network shares** (`\\server\share`) from the sidebar.
  * Drag & drop to stack/merge PDFs, rename (`F2`), quick-print, and search full text inside scanned PDFs using offline **RapidOCR**.
  * Clean **Dark Mode** and **Light Mode** UI.
* **Hot Folders & Auto-Classification (`v1.1.0`)**
  * Monitor local or shared SMB folders in the background for incoming `.pdf`, `.png`, `.jpg`, and `.tif` files from network MFPs.
  * Automatically converts images to searchable PDFs, evaluates **keyword or RegEx rules**, renames files dynamically, and routes them to destination folders.
  * Built-in activity log and clean rule manager.
* **Batch QR Splitting & Office Export (`v1.2.0`)**
  * **QR Separator Sheets:** Scan a multi-document stack with QR separator pages and automatically split it into individual PDFs (optionally naming each file using the QR payload). Works both manually and inside Hot Folder rules.
  * **1-Click Office Export:** Convert OCR'd PDFs directly to editable **Word (`.docx`)** or extract tables to **Excel (`.xlsx`)**.
* **Zonal OCR Templates & Automated SMTP Routing (`v1.3.0`)**
  * **Zonal OCR:** Load a sample invoice or form, draw a bounding box over a fixed region (e.g., invoice number, ID, date), save it as a reusable template with optional RegEx filtering, and inject the extracted value into Hot Folder filenames via `{zona}` (e.g., `Invoice_{zona}_{fecha}.pdf`).
  * **Automated SMTP Email:** Configure any SMTP server (SSL, STARTTLS, or **local anonymous SMTP relays** on port 25/2525) to send documents manually or automatically after Hot Folder processing.

### ⬇️ Installation (Windows)

1. Go to the [Releases](https://github.com/leoelgueta-pixel/Paperdock/releases/latest) page and download `PaperDock_Setup_*.exe`.
2. Run the installer.
3. *SmartScreen notice:* Because PaperDock is a new open-source project without a commercial signing certificate yet, Windows Defender SmartScreen may display a warning. Click **More info → Run anyway** (or verify the SHA-256 digest / build from source below).

### 🛠️ Running from Source

**Requirements:** Windows 10/11, Python 3.10+, and .NET 8 SDK (if rebuilding `scan_worker`).

```powershell
git clone [https://github.com/leoelgueta-pixel/Paperdock.git](https://github.com/leoelgueta-pixel/Paperdock.git)
cd Paperdock
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r app_ui\requirements.txt
python app_ui\main.py
```

### 🔒 Privacy & Code Signing Policy

* **100% Local Processing:** All OCR, QR detection, and Office conversions run strictly on your machine. No documents are uploaded to external servers unless you explicitly configure SMTP forwarding.
* **Code Signing:** Binary builds are produced transparently via GitHub Actions directly from this repository's source code. *(See repository commit history and workflow definitions in `.github/workflows/build.yml`.)*

---

<a id="español"></a>
## 🇪🇸 Español

**PaperDock** es una aplicación de escritorio gratuita, open-source y **100% offline** para Windows, diseñada para escanear, organizar, aplicar OCR, dividir lotes, convertir a Office y enrutar documentos automáticamente, sin licencias costosas ni depender de la nube.

Desarrollado con **Python (PySide6)**, **RapidOCR**, **PyMuPDF** y un motor nativo de escaneo en **.NET 8**, funciona con prácticamente cualquier escáner TWAIN/WIA o multifuncional en red (Kyocera, Brother, HP, Lexmark, Ricoh, Epson, Canon, Xerox), ofreciendo un flujo de trabajo moderno inspirado en **PaperPort** y **Kyocera DMConnect**.

### ✨ Funciones principales (hasta `v1.3.0`)

* **Espacio de trabajo visual y escaneo multimarca (`v1.0.0`)**
  * Escaneo directo a PDF vía TWAIN/WIA (ADF Simple/Dúplex, cama plana, DPI y color).
  * Navegación rápida de carpetas locales y **carpetas compartidas en red SMB** (`\\servidor\carpeta`).
  * Apilado de PDFs arrastrando y soltando, renombrado rápido (`F2`), impresión rápida y buscador de texto dentro de PDFs escaneados con **RapidOCR offline**.
  * Interfaz moderna en **Modo Oscuro** y **Modo Claro**.
* **Carpeta Vigilada (Hot Folder) y auto-clasificación (`v1.1.0`)**
  * Monitorea en segundo plano carpetas locales o compartidas donde escanean tus multifuncionales (`.pdf`, `.png`, `.jpg`, `.tif`).
  * Convierte imágenes a PDF con capa de texto buscable, evalúa **reglas por palabra clave o RegEx**, renombra automáticamente y mueve cada archivo a su carpeta destino.
  * Incluye gestor visual de reglas y registro (log) de actividad.
* **División de lotes por QR y exportación a Office (`v1.2.0`)**
  * **Hojas separadoras QR:** Escanea un lote completo de documentos separados por hojas con código QR y PaperDock lo divide automáticamente en PDFs individuales (usando el contenido del QR como prefijo). Disponible en menú contextual y en reglas de Hot Folder.
  * **Exportación a Word y Excel:** Convierte PDFs con OCR a **Word (`.docx`)** editable o extrae tablas a **Excel (`.xlsx`)** con un clic.
* **OCR Zonal por plantillas y envío automático por SMTP (`v1.3.0`)**
  * **OCR Zonal:** Carga una factura o formulario de muestra, dibuja un recuadro sobre el campo fijo que deseas leer (folio, RUT, código), guarda la plantilla con filtro RegEx opcional y usa la variable `{zona}` en tus reglas de renombrado (ej. `Factura_{zona}_{fecha}.pdf`).
  * **Correo SMTP automático:** Compatible con servidores SSL, STARTTLS y **relays SMTP locales sin autenticación** (puerto 25/2525) para enviar documentos manualmente o de forma automática al procesarse en una Carpeta Vigilada.

### ⬇️ Instalación en Windows

1. Ingresa a la sección de [Releases](https://github.com/leoelgueta-pixel/Paperdock/releases/latest) y descarga `PaperDock_Setup_*.exe`.
2. Ejecuta el instalador.
3. *Aviso de Windows SmartScreen:* Al ser un proyecto Open Source reciente sin certificado comercial aún, Windows puede mostrar una alerta preventiva. Haz clic en **Más información → Ejecutar de todas formas**, o compílalo directamente desde el código fuente.

### 🛠️ Ejecutar desde el código fuente

```powershell
git clone [https://github.com/leoelgueta-pixel/Paperdock.git](https://github.com/leoelgueta-pixel/Paperdock.git)
cd Paperdock
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r app_ui\requirements.txt
python app_ui\main.py
```

---

## 📄 License / Licencia

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.