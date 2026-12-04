"""Operaciones atómicas sobre archivos PDF usando PyMuPDF (fitz).

Todas las modificaciones escriben primero en `<archivo>.tmp.pdf` y se aplican
de forma atómica mediante `os.replace()` para ser seguras en carpetas locales
y recursos compartidos de red SMB/UNC.
"""

from __future__ import annotations

import ctypes
import os
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from typing import TypeVar

import pymupdf

T = TypeVar("T")

_BW_THRESHOLD_LUT = bytes([0] * 140 + [255] * 116)


@dataclass(frozen=True)
class PdfThumbnailInfo:
    path: str
    filename: str
    page_count: int
    png_bytes: bytes | None


def _temp_pdf_path(pdf_path: str) -> str:
    directory = os.path.dirname(pdf_path)
    base = os.path.basename(pdf_path)
    return os.path.join(directory, f".{base}.tmp.pdf")


def get_pdf_page_count(pdf_path: str) -> int:
    with pymupdf.open(pdf_path) as doc:
        return len(doc)


def extract_pdf_text(pdf_path: str) -> str:
    """Extrae todo el texto embebido de un PDF para filtrado de búsqueda rápida."""
    with pymupdf.open(pdf_path) as doc:
        return "\n".join(page.get_text("text") for page in doc)


def render_pdf_page_png(
    pdf_path: str,
    page_index: int = 0,
    max_width: int = 280,
    max_height: int | None = None,
    dpi: int | None = None,
) -> tuple[bytes, int]:
    """Renderiza una página a PNG en memoria y devuelve `(png_bytes, total_pages)`."""
    with pymupdf.open(pdf_path) as doc:
        total_pages = len(doc)
        if total_pages == 0:
            raise ValueError(f"El PDF no tiene páginas: {pdf_path}")
        if page_index < 0 or page_index >= total_pages:
            raise IndexError(f"Índice de página fuera de rango: {page_index}")

        page = doc[page_index]
        rect = page.rect
        if dpi is not None:
            zoom = dpi / 72.0
        else:
            scale_w = max_width / max(rect.width, 1.0)
            if max_height is not None:
                scale_h = max_height / max(rect.height, 1.0)
                zoom = min(scale_w, scale_h)
            else:
                zoom = scale_w
            zoom = max(zoom, 0.1)

        matrix = pymupdf.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=matrix, alpha=False)
        return pix.tobytes("png"), total_pages


def get_pdf_thumbnail_info(pdf_path: str, max_width: int = 160, max_height: int = 210) -> PdfThumbnailInfo:
    filename = os.path.basename(pdf_path)
    try:
        png_bytes, page_count = render_pdf_page_png(
            pdf_path,
            page_index=0,
            max_width=max_width,
            max_height=max_height,
        )
        return PdfThumbnailInfo(
            path=pdf_path,
            filename=filename,
            page_count=page_count,
            png_bytes=png_bytes,
        )
    except Exception:
        return PdfThumbnailInfo(
            path=pdf_path,
            filename=filename,
            page_count=0,
            png_bytes=None,
        )


def _atomic_mutate_pdf(pdf_path: str, mutator: Callable[[pymupdf.Document], T]) -> T:
    """Abre `pdf_path`, aplica `mutator`, guarda en `.tmp.pdf` y reemplaza con `os.replace()`."""
    tmp_path = _temp_pdf_path(pdf_path)
    try:
        with pymupdf.open(pdf_path) as doc:
            result = mutator(doc)
            doc.save(tmp_path, garbage=3, deflate=True)
        os.replace(tmp_path, pdf_path)
        return result
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def stack_pdfs(target_pdf: str, source_pdf: str) -> int:
    """Apila todas las páginas de `source_pdf` al final de `target_pdf`.

    Escribe en un `.tmp.pdf`, reemplaza `target_pdf` con `os.replace()` y
    elimina `source_pdf`. Devuelve el nuevo total de páginas de `target_pdf`.
    """
    if os.path.abspath(target_pdf) == os.path.abspath(source_pdf):
        raise ValueError("No se puede apilar un PDF sobre sí mismo.")

    def _append(dest_doc: pymupdf.Document) -> int:
        with pymupdf.open(source_pdf) as src_doc:
            dest_doc.insert_pdf(src_doc)
        return len(dest_doc)

    new_count = _atomic_mutate_pdf(target_pdf, _append)
    os.remove(source_pdf)
    return new_count


def rotate_pdf_page(pdf_path: str, page_index: int, delta_degrees: int = 90) -> int:
    """Rota una página individual en múltiplos de 90 grados y guarda atómicamente."""
    def _rotate(doc: pymupdf.Document) -> int:
        if page_index < 0 or page_index >= len(doc):
            raise IndexError(f"Página {page_index + 1} fuera de rango.")
        page = doc[page_index]
        new_rotation = (page.rotation + delta_degrees) % 360
        page.set_rotation(new_rotation)
        return new_rotation

    return _atomic_mutate_pdf(pdf_path, _rotate)


def delete_pdf_page(pdf_path: str, page_index: int) -> int:
    """Elimina una página individual del PDF y guarda atómicamente.

    Devuelve el nuevo número total de páginas. Impide dejar un PDF con 0 páginas.
    """
    def _delete(doc: pymupdf.Document) -> int:
        if len(doc) <= 1:
            raise ValueError("No se puede eliminar la única página de un PDF.")
        if page_index < 0 or page_index >= len(doc):
            raise IndexError(f"Página {page_index + 1} fuera de rango.")
        doc.delete_page(page_index)
        return len(doc)

    return _atomic_mutate_pdf(pdf_path, _delete)


def _apply_color_mode_png(png_path: str, color_mode: str, fallback_dpi: int) -> tuple[bytes, float, float]:
    """Convierte un PNG al modo de color solicitado y devuelve `(png_bytes, width_pt, height_pt)`."""
    pix = pymupdf.Pixmap(png_path)
    xres = pix.xres if pix.xres and pix.xres >= 72 else fallback_dpi
    yres = pix.yres if pix.yres and pix.yres >= 72 else fallback_dpi
    width_pt = pix.width * 72.0 / xres
    height_pt = pix.height * 72.0 / yres

    mode = color_mode.strip().lower()
    if mode == "color":
        with open(png_path, "rb") as fh:
            return fh.read(), width_pt, height_pt

    gray_pix = pix if pix.colorspace == pymupdf.csGRAY and not pix.alpha else pymupdf.Pixmap(pymupdf.csGRAY, pix)
    if gray_pix.alpha:
        gray_pix = pymupdf.Pixmap(gray_pix, 0)

    if mode == "bw":
        bw_samples = gray_pix.samples.translate(_BW_THRESHOLD_LUT)
        bw_pix = pymupdf.Pixmap(pymupdf.csGRAY, gray_pix.width, gray_pix.height, bw_samples, False)
        return bw_pix.tobytes("png"), width_pt, height_pt

    return gray_pix.tobytes("png"), width_pt, height_pt


def images_to_pdf(
    png_paths: list[str],
    output_pdf_path: str,
    color_mode: str = "color",
    dpi: int = 300,
) -> int:
    """Convierte una lista de imágenes PNG en un único PDF multipágina guardado atómicamente."""
    if not png_paths:
        raise ValueError("No se recibieron imágenes PNG para generar el PDF.")

    tmp_path = _temp_pdf_path(output_pdf_path)
    try:
        with pymupdf.open() as doc:
            for png_path in png_paths:
                img_bytes, width_pt, height_pt = _apply_color_mode_png(png_path, color_mode, dpi)
                page = doc.new_page(width=width_pt, height=height_pt)
                page.insert_image(page.rect, stream=img_bytes)
            page_count = len(doc)
            doc.save(tmp_path, garbage=3, deflate=True)

        os.replace(tmp_path, output_pdf_path)
        return page_count
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def trash_or_delete_file(file_path: str) -> bool:
    """Envía el archivo a la papelera de Windows; si no es posible, lo elimina del disco.

    Devuelve `True` si se envió a la papelera y `False` si se eliminó directamente.
    """
    if not os.path.isfile(file_path):
        raise FileNotFoundError(f"No existe el archivo: {file_path}")

    if os.name == "nt":
        abs_path = os.path.abspath(file_path)
        op = _SHFILEOPSTRUCTW()
        op.hwnd = None
        op.wFunc = 3  # FO_DELETE
        op.pFrom = f"{abs_path}\0\0"
        op.pTo = None
        op.fFlags = 0x0040 | 0x0010 | 0x0004 | 0x0400  # FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
        res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if res == 0 and not os.path.exists(abs_path):
            return True

    os.remove(file_path)
    return False
