\# Reglas del Proyecto: PaperPort Moderno (Offline / LAN)



1\. \*\*Restricción Offline Estricta:\*\* Prohibido usar APIs en la nube, CDNs externos o dependencias que requieran internet en tiempo de ejecución. Todo modelo (OCR) o librería debe empaquetarse localmente.

2\. \*\*Arquitectura Híbrida:\*\*

&#x20;  - `app\_ui/`: Python 3.12 usando `PySide6` para UI, `PyMuPDF` (`fitz`) para manipulación de PDFs y `rapidocr-onnxruntime` para OCR local.

&#x20;  - `scan\_worker/`: C# (.NET 8 Windows) usando `NAPS2.Sdk` para captura de escáneres (garantiza puente automático x86/x64 para ADFs antiguos TWAIN y soporte WIA/eSCL moderno).

3\. \*\*Almacenamiento en Red Local (SMB):\*\* Nunca usar bases de datos propietarias bloqueantes para almacenar archivos. Los documentos viven como PDFs reales en carpetas locales o rutas UNC (`\\\\SERVIDOR\\...`). Toda modificación de PDF debe escribirse en `.tmp.pdf` y aplicarse con `os.replace()`.

4\. \*\*Empaquetado:\*\* El proyecto final se distribuye como carpeta autocontenida (`--onedir` / `--standalone`) con `ScanWorker.exe` dentro de `bin/`.

