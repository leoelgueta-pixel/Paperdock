"""Motor OCR 100% offline con rapidocr-onnxruntime y PyMuPDF."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass

import pymupdf
from PySide6.QtCore import QThread, Signal
from rapidocr_onnxruntime import RapidOCR

from pdf_ops import _apply_color_mode_png, _temp_pdf_path

_OCR_ENGINE_LOCK = threading.Lock()
_OCR_ENGINE: RapidOCR | None = None


@dataclass(frozen=True)
class OcrTextBlock:
    bbox: list[list[float]]
    text: str
    confidence: float


def get_ocr_engine() -> RapidOCR:
    """Devuelve una instancia compartida de RapidOCR cargada localmente."""
    global _OCR_ENGINE
    with _OCR_ENGINE_LOCK:
        if _OCR_ENGINE is None:
            _OCR_ENGINE = RapidOCR()
        return _OCR_ENGINE


def extract_ocr_blocks(
    image_source: str | bytes,
    min_confidence: float = 0.25,
) -> list[OcrTextBlock]:
    """Ejecuta RapidOCR sobre una ruta PNG o bytes PNG y devuelve bloques (bbox, texto, confianza)."""
    engine = get_ocr_engine()
    with _OCR_ENGINE_LOCK:
        result, _elapse = engine(image_source)

    if not result:
        return []

    blocks: list[OcrTextBlock] = []
    for item in result:
        if not item or len(item) < 3:
            continue
        bbox, raw_text, confidence = item[0], item[1], float(item[2])
        text = str(raw_text).strip()
        if not text or confidence < min_confidence:
            continue
        points = [[float(pt[0]), float(pt[1])] for pt in bbox]
        blocks.append(OcrTextBlock(bbox=points, text=text, confidence=confidence))
    return blocks


def _insert_invisible_ocr_layer(
    page: pymupdf.Page,
    blocks: list[OcrTextBlock],
    img_width: int,
    img_height: int,
) -> int:
    """Inserta capa de texto invisible (render_mode=3) escalada a `page.rect`."""
    if not blocks or img_width <= 0 or img_height <= 0:
        return 0

    rect = page.rect
    sx = rect.width / float(img_width)
    sy = rect.height / float(img_height)
    inserted = 0

    for block in blocks:
        if len(block.bbox) < 4:
            continue
        xs = [pt[0] * sx + rect.x0 for pt in block.bbox]
        ys = [pt[1] * sy + rect.y0 for pt in block.bbox]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)

        box_width = max(max_x - min_x, 4.0)
        box_height = max(max_y - min_y, 4.0)

        fontsize = max(4.0, min(box_height * 0.85, 72.0))
        text_width = pymupdf.get_text_length(block.text, fontname="helv", fontsize=fontsize)
        if text_width > box_width and text_width > 0:
            fontsize = max(3.0, fontsize * (box_width / text_width))

        baseline_y = max_y - (box_height * 0.15)
        page.insert_text(
            pymupdf.Point(min_x, baseline_y),
            block.text,
            fontsize=fontsize,
            fontname="helv",
            render_mode=3,
        )
        inserted += 1

    return inserted


def build_searchable_pdf_from_pngs(
    png_paths: list[str],
    output_pdf_path: str,
    color_mode: str = "color",
    dpi: int = 300,
    min_confidence: float = 0.25,
    on_progress=None,
) -> tuple[int, int]:
    """Crea un PDF buscable a partir de PNGs aplicando OCR en cada página."""
    if not png_paths:
        raise ValueError("No se recibieron imágenes PNG para aplicar OCR.")

    tmp_path = _temp_pdf_path(output_pdf_path)
    total_pages = len(png_paths)
    total_blocks = 0

    try:
        with pymupdf.open() as doc:
            for idx, png_path in enumerate(png_paths, start=1):
                if on_progress is not None:
                    on_progress(idx, total_pages, f"Aplicando OCR (página {idx}/{total_pages})...")

                pix_src = pymupdf.Pixmap(png_path)
                img_width, img_height = pix_src.width, pix_src.height
                blocks = extract_ocr_blocks(png_path, min_confidence=min_confidence)

                img_bytes, width_pt, height_pt = _apply_color_mode_png(png_path, color_mode, dpi)
                page = doc.new_page(width=width_pt, height=height_pt)
                page.insert_image(page.rect, stream=img_bytes)
                total_blocks += _insert_invisible_ocr_layer(page, blocks, img_width, img_height)

            doc.save(tmp_path, garbage=3, deflate=True)

        os.replace(tmp_path, output_pdf_path)
        return total_pages, total_blocks
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def apply_ocr_to_existing_pdf(
    pdf_path: str,
    render_dpi: int = 200,
    min_confidence: float = 0.25,
    on_progress=None,
) -> tuple[int, int]:
    """Aplica OCR offline sobre un PDF existente e inserta capa invisible de texto."""
    if not os.path.isfile(pdf_path):
        raise FileNotFoundError(f"No se encontró el archivo PDF: {pdf_path}")

    tmp_path = _temp_pdf_path(pdf_path)
    total_blocks = 0

    try:
        with pymupdf.open(pdf_path) as doc:
            total_pages = len(doc)
            if total_pages == 0:
                raise ValueError("El PDF no contiene páginas.")

            for idx in range(total_pages):
                if on_progress is not None:
                    on_progress(idx + 1, total_pages, f"Aplicando OCR (página {idx + 1}/{total_pages})...")

                page = doc[idx]
                pix = page.get_pixmap(dpi=render_dpi, alpha=False)
                blocks = extract_ocr_blocks(pix.tobytes("png"), min_confidence=min_confidence)
                total_blocks += _insert_invisible_ocr_layer(page, blocks, pix.width, pix.height)

            doc.save(tmp_path, garbage=3, deflate=True)

        os.replace(tmp_path, pdf_path)
        return total_pages, total_blocks
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


class OcrWorker(QThread):
    """QThread para ejecutar OCR offline sobre PNGs escaneados o sobre un PDF existente."""

    progress_updated = Signal(int, int, str)  # (pagina_actual, total_paginas, mensaje)
    ocr_finished = Signal(str, int, int)      # (pdf_path, total_paginas, bloques_ocr)
    error_occurred = Signal(str)

    def __init__(
        self,
        pdf_path: str,
        png_paths: list[str] | None = None,
        color_mode: str = "color",
        dpi: int = 300,
        render_dpi: int = 200,
        min_confidence: float = 0.25,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.pdf_path = pdf_path
        self.png_paths = list(png_paths) if png_paths else None
        self.color_mode = color_mode
        self.dpi = dpi
        self.render_dpi = render_dpi
        self.min_confidence = min_confidence

    def run(self) -> None:
        try:
            if self.png_paths:
                pages, blocks = build_searchable_pdf_from_pngs(
                    png_paths=self.png_paths,
                    output_pdf_path=self.pdf_path,
                    color_mode=self.color_mode,
                    dpi=self.dpi,
                    min_confidence=self.min_confidence,
                    on_progress=self.progress_updated.emit,
                )
            else:
                pages, blocks = apply_ocr_to_existing_pdf(
                    pdf_path=self.pdf_path,
                    render_dpi=self.render_dpi,
                    min_confidence=self.min_confidence,
                    on_progress=self.progress_updated.emit,
                )

            self.ocr_finished.emit(self.pdf_path, pages, blocks)
        except Exception as exc:
            self.error_occurred.emit(f"Error al aplicar OCR: {exc}")
