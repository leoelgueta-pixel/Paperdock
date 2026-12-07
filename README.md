# PaperDock

**PaperDock** es un gestor documental de escritorio **100% offline** para Windows y redes locales (LAN/SMB), diseñado como una alternativa moderna, rápida y sin suscripciones ni dependencias en la nube a **PaperPort**.

Todo el procesamiento —escaneo, manipulación de PDFs, reconocimiento óptico de caracteres (OCR), búsqueda e impresión— se ejecuta de forma local en tu equipo, guardando los documentos como archivos `.pdf` reales directamente en tus carpetas locales o recursos compartidos de red (`\\SERVIDOR\Carpeta`).

---

## Características principales

- **Interfaz moderna de 2 paneles con Tema Claro / Oscuro**:
  - **Panel izquierdo (Espacios de Trabajo)**: accesos rápidos a carpetas del usuario (`Documentos`, `Escritorio`, `Descargas`), detección automática de unidades de red conectadas (`Y:\`, `Z:\`, etc.), carpetas favoritas o rutas UNC (`\\SERVIDOR\...`) persistidas por usuario y explorador directo de subcarpetas.
  - **Escritorio central de miniaturas**: tarjetas visuales con vista previa de la primera página, conteo de páginas, alternancia entre **Modo Claro** y **Modo Oscuro** e iconos vectoriales nítidos (`QtAwesome`).
- **Escaneo directo por red/IP y USB (`eSCL`, `TWAIN`, `WIA`)**:
  - Motor híbrido en **.NET 8 (`scan_worker.exe` con `NAPS2.Sdk`)** con puente automático x86/x64 para escáneres antiguos TWAIN y soporte moderno WIA / eSCL (AirScan).
  - Selector de origen (**ADF Simple**, **ADF Dúplex**, **Cama Plana**), resolución (**150 / 300 DPI**) y modo de color (**Color**, **Grises**, **B/N**).
  - **Gestor persistente de escáneres por IP** (botón de engranaje): permite descubrir escáneres de red manualmente mediante `--probe-ip <ip>`, guardarlos de forma persistente y editar su IP cuando cambian de dirección en la red.
- **Organización visual Drag & Drop y edición rápida**:
  - **Apilado de PDFs**: arrastra una miniatura sobre otra para fusionar ambos documentos en un único PDF multipágina.
  - **Mover a carpetas**: arrastra cualquier miniatura hacia una carpeta o unidad de red del panel izquierdo para mover el archivo.
  - **Renombrado en línea (`F2`)**: presiona `F2` o usa el menú contextual para renombrar directamente sobre la tarjeta sin recargar la carpeta.
  - Escritura atómica en `.tmp.pdf` + `os.replace()` para trabajar con seguridad sobre carpetas compartidas SMB.
- **Visor emergente multipágina**:
  - Haz doble clic sobre cualquier documento (o elige **Abrir / Editar páginas**) para abrir el visor dedicado con tira lateral de miniaturas, zoom/scroll, rotación `-90°` / `90°`, eliminación individual de páginas y aplicación de OCR.
- **OCR 100% offline y búsqueda instantánea**:
  - Reconocimiento óptico de caracteres local mediante **`RapidOCR` (`rapidocr-onnxruntime`)** + **`PyMuPDF`**, ejecutado en segundo plano tras cada escaneo o bajo demanda desde el menú contextual (**Aplicar OCR (Hacer PDF buscable)**), incrustando una capa de texto invisible en el PDF.
  - Barra de búsqueda rápida (`Buscar texto dentro de los PDFs...`) para filtrar al instante los documentos de la carpeta actual según su contenido.
- **Impresión nativa completa e Impresión rápida**:
  - **Imprimir... (`Ctrl+P`)**: abre el diálogo nativo de impresión de Windows (impresora, copias, orientación y rango de páginas).
  - **Impresión rápida (`Ctrl+Shift+P`)**: envía el documento directamente a la impresora predeterminada sin diálogos intermedios, renderizando PDFs a 300 DPI y soportando imágenes `.png`, `.jpg`, `.jpeg`, `.tif` y `.bmp`.

---

## Descarga e Instalación rápida

Descarga la última versión desde la sección oficial de **Releases**:

👉 **[https://github.com/leoelgueta-pixel/Paperdock/releases](https://github.com/leoelgueta-pixel/Paperdock/releases)**

Tienes dos formas de instalar **PaperDock** en Windows 10 / Windows 11 (64 bits):

### Opción 1: Instalador estándar (`PaperDock_Setup_v1.0.0.exe`)
1. Descarga `PaperDock_Setup_v1.0.0.exe` desde [Releases](https://github.com/leoelgueta-pixel/Paperdock/releases).
2. Ejecuta el asistente de instalación y completa los pasos.
3. Abre **PaperDock** desde el Escritorio o el Menú Inicio.

### Opción 2: Kit de instalación para entornos corporativos (`PaperDock_Kit_Instalacion.zip`)
Recomendado si distribuyes la aplicación en PCs de oficina o sucursales sin permisos de administrador y deseas evitar avisos de Windows Defender SmartScreen por archivos descargados de red:

1. Descarga y extrae todo el contenido de **`PaperDock_Kit_Instalacion.zip`** en una carpeta local (por ejemplo en el Escritorio).
2. Haz doble clic en **`Instalar_PaperDock.bat`**. Este script realiza automáticamente:
   - El desbloqueo de todos los archivos extraídos (`Unblock-File`).
   - El registro del certificado público **`PaperDock_Cert.cer`** en el almacén raíz de confianza del usuario actual (`certutil -user -addstore "Root"`), sin solicitar clave de administrador.
   - El inicio automático de `PaperDock_Setup_v1.0.0.exe`.
3. Completa el asistente y abre **PaperDock**.

> Los archivos de configuración del usuario (`scanners.json`, `workspaces.json`, `config.json`) se almacenan automáticamente en `%APPDATA%\PaperDock`.

---

## Guía de uso rápido

1. **Seleccionar carpeta o ruta de red**: En el panel izquierdo (**Espacios de Trabajo**), haz clic en una carpeta de usuario, una unidad de red conectada o pulsa **+ Agregar carpeta/red** para fijar una carpeta local o ruta UNC (`\\SERVIDOR\Escaneos`).
2. **Configurar escáner**:
   - Los escáneres USB/WIA/TWAIN/eSCL detectados aparecen automáticamente en el desplegable superior.
   - Si tu multifuncional de red no aparece por mDNS, haz clic en el botón de engranaje (**Gestor de Escáneres**), ingresa la IP del equipo y pulsa **Probar y Agregar**.
3. **Escanear a PDF con OCR**: Elige **Origen**, **DPI** y **Color**, y pulsa **Escanear a PDF**. Al finalizar, PaperDock aplica OCR offline en segundo plano y guarda `Escaneo_YYYYMMDD_HHMMSS.pdf` en la carpeta activa.
4. **Apilar, mover, renombrar e imprimir**:
   - Arrastra una tarjeta PDF sobre otra para apilar sus páginas.
   - Arrastra una tarjeta sobre una carpeta del panel izquierdo para moverla.
   - Presiona **`F2`** para renombrar el archivo seleccionado.
   - Haz doble clic para abrir el visor multipágina (rotar, eliminar páginas, zoom, OCR).
   - Usa **`Ctrl+P`** para imprimir con diálogo o **`Ctrl+Shift+P`** para **Impresión rápida**.

---

## Compilación desde el código fuente

### Requisitos previos
- **Windows 10 / 11 (x64)**
- **Python 3.11+** (probado con Python 3.12)
- **.NET 8 SDK** (`dotnet` CLI)
- **Inno Setup 6** (`ISCC.exe`, necesario para generar el instalador `.exe`)

### 1. Preparar entorno de desarrollo
```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r app_ui\requirements.txt
.venv\Scripts\python.exe -m pip install pyinstaller pillow
```

Para ejecutar la interfaz directamente desde el código fuente (requiere haber compilado `scan_worker` en `dist_offline\bin\`):
```powershell
dotnet publish scan_worker\scan_worker.csproj -c Release -r win-x64 --self-contained true -o dist_offline\bin
.venv\Scripts\python.exe app_ui\main.py
```

### 2. Generar paquete autocontenido, firma digital, instalador y ZIP
El script `build_paperdock.ps1` automatiza todo el flujo de compilación y distribución offline:

```powershell
.\build_paperdock.ps1
```

Este script ejecuta:
1. Publicación autocontenida de `scan_worker/` (.NET 8 `win-x64`) en `release_paperdock\bin\`.
2. Empaquetado de `app_ui\main.py` con **PyInstaller** (`--onedir --windowed --name PaperDock`) incluyendo los modelos `.onnx` de `rapidocr_onnxruntime`, los iconos de `qtawesome` y el icono oficial `build\paperdock.ico`.
3. Generación/selección del certificado autofirmado `CN=PaperDock Local`, exportación de `build\PaperDock_Cert.cer` y firma digital (`Set-AuthenticodeSignature`) de `PaperDock.exe`, `scan_worker.exe` y del instalador final.
4. Compilación del instalador con **Inno Setup 6** (`build\paperdock_installer.iss`) en `installer_output\PaperDock_Setup_v1.0.0.exe`.
5. Actualización de `kit_instalacion\` (`Instalar_PaperDock.bat`, `LEEME.txt`, `PaperDock_Cert.cer`, `PaperDock_Setup_v1.0.0.exe`) y empaquetado final en `installer_output\PaperDock_Kit_Instalacion.zip`.

---

## Firma de código (Code Signing)
Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).

### Política de firma
Este programa no transfiere información a otros sistemas en red a menos que el usuario lo solicite explícitamente (por ejemplo, escaneo por red local o envío a carpetas SMB).
* **Committers y revisores:** Leonel Elgueta (`@leoelgueta-pixel`).
* **Aprobadores de lanzamientos:** Leonel Elgueta (`@leoelgueta-pixel`).
