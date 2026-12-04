"""Operaciones de impresión completa e impresión rápida para PaperDock."""

from __future__ import annotations

from pathlib import Path

import pymupdf
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import QDialog, QMessageBox, QWidget

SUPPORTED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}
SUPPORTED_PRINT_EXTENSIONS = {".pdf"} | SUPPORTED_IMAGE_EXTENSIONS


def _notify_status(parent: QWidget | None, message: str) -> None:
    if parent is None:
        return
    status_bar = getattr(parent, "status_bar", None)
    if status_bar is not None and hasattr(status_bar, "showMessage"):
        status_bar.showMessage(message, 5000)
        return
    if hasattr(parent, "statusBar") and callable(parent.statusBar):
        sb = parent.statusBar()
        if sb is not None:
            sb.showMessage(message, 5000)
            return
    status_label = getattr(parent, "status_label", None)
    if status_label is not None and hasattr(status_label, "setText"):
        status_label.setText(message)


def _count_printable_pages(rutas: list[Path]) -> int:
    total = 0
    for ruta in rutas:
        if ruta.suffix.lower() == ".pdf":
            with pymupdf.open(str(ruta)) as doc:
                total += len(doc)
        else:
            total += 1
    return total


def _iter_rendered_pages(rutas: list[Path]):
    """Genera QImage a 300 DPI por cada página de PDF o imagen soportada."""
    matrix = pymupdf.Matrix(300 / 72, 300 / 72)
    for ruta in rutas:
        ext = ruta.suffix.lower()
        if ext == ".pdf":
            with pymupdf.open(str(ruta)) as doc:
                for page in doc:
                    pix = page.get_pixmap(matrix=matrix, alpha=False)
                    img = QImage(
                        pix.samples,
                        pix.width,
                        pix.height,
                        pix.stride,
                        QImage.Format.Format_RGB888,
                    ).copy()
                    yield img
        elif ext in SUPPORTED_IMAGE_EXTENSIONS:
            img = QImage(str(ruta))
            if img.isNull():
                raise ValueError(f"No se pudo cargar la imagen para imprimir: {ruta.name}")
            yield img


def _draw_centered_image(painter: QPainter, img: QImage) -> None:
    viewport = painter.viewport()
    if viewport.width() <= 0 or viewport.height() <= 0 or img.isNull():
        return
    scaled_size = img.size().scaled(viewport.size(), Qt.AspectRatioMode.KeepAspectRatio)
    x = viewport.x() + (viewport.width() - scaled_size.width()) // 2
    y = viewport.y() + (viewport.height() - scaled_size.height()) // 2
    painter.drawImage(QRect(x, y, scaled_size.width(), scaled_size.height()), img)


def imprimir_archivos(
    parent: QWidget | None,
    rutas_archivos: list[Path],
    rapido: bool = False,
) -> bool:
    """Imprime PDFs e imágenes (300 DPI) con diálogo completo o directo a impresora predeterminada."""
    rutas = [
        Path(p)
        for p in rutas_archivos
        if Path(p).is_file() and Path(p).suffix.lower() in SUPPORTED_PRINT_EXTENSIONS
    ]
    if not rutas:
        QMessageBox.information(
            parent,
            "Nada para imprimir",
            "Selecciona un archivo PDF o imagen válido para imprimir.",
        )
        return False

    try:
        total_pages = _count_printable_pages(rutas)
    except Exception as exc:
        QMessageBox.critical(parent, "Error de lectura", f"No se pudo leer el documento:\n{exc}")
        return False

    if total_pages <= 0:
        QMessageBox.warning(parent, "Documento vacío", "El archivo seleccionado no contiene páginas.")
        return False

    printer: QPrinter
    if rapido:
        default_info = QPrinterInfo.defaultPrinter()
        if default_info.isNull() or not default_info.printerName():
            QMessageBox.warning(
                parent,
                "Sin impresora predeterminada",
                "No se encontró ninguna impresora predeterminada válida en Windows.\n"
                "Se abrirá el diálogo de impresión para que elijas una impresora.",
            )
            rapido = False
        else:
            printer = QPrinter(default_info, QPrinter.PrinterMode.HighResolution)

    if not rapido:
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        dialog = QPrintDialog(printer, parent)
        dialog.setWindowTitle("Imprimir")
        dialog.setMinMax(1, total_pages)
        dialog.setOption(QPrintDialog.PrintDialogOption.PrintPageRange, total_pages > 1)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False

    printer_name = printer.printerName() or "Impresora"
    printer.setDocName(rutas[0].name if len(rutas) == 1 else f"PaperDock ({len(rutas)} documentos)")
    _notify_status(parent, f"Enviando a {printer_name}...")

    if printer.printRange() == QPrinter.PrintRange.PageRange:
        from_page = max(1, printer.fromPage())
        to_page = min(total_pages, printer.toPage() or total_pages)
    else:
        from_page = 1
        to_page = total_pages

    painter = QPainter()
    if not painter.begin(printer):
        QMessageBox.critical(
            parent,
            "Error al imprimir",
            f"No se pudo iniciar el trabajo de impresión en '{printer_name}'.",
        )
        return False

    try:
        printed_any = False
        for page_num, img in enumerate(_iter_rendered_pages(rutas), start=1):
            if page_num < from_page or page_num > to_page:
                continue
            if printed_any:
                if not printer.newPage():
                    break
            _draw_centered_image(painter, img)
            printed_any = True
    except Exception as exc:
        QMessageBox.critical(parent, "Error al imprimir", f"Falló la impresión:\n{exc}")
        return False
    finally:
        painter.end()

    _notify_status(parent, f"Enviando a {printer_name}...")
    return True
