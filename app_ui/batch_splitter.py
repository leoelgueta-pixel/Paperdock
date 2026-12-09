"""División automática de lotes PDF multipágina usando hojas separadoras con código QR."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
import pymupdf
from PySide6.QtCore import QThread, Signal

from pdf_ops import _temp_pdf_path

_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class SplitSegment:
    output_path: Path
    prefix: str
    page_numbers: list[int]  # 1-based


@dataclass(frozen=True)
class BatchSplitResult:
    source_pdf: Path
    qr_pages: list[int]      # 1-based
    segments: list[SplitSegment]


def _sanitize_prefix(value: str, max_len: int = 80) -> str:
    cleaned = _INVALID_CHARS_RE.sub("_", value or "")
    cleaned = _WHITESPACE_RE.sub("_", cleaned).strip(" ._")
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].strip(" ._")
    return cleaned


def _detect_qr_on_page(page: pymupdf.Page, detector: cv2.QRCodeDetector) -> tuple[bool, str]:
    """Renderiza la página a varias escalas y detecta si contiene un código QR."""
    for dpi in (150, 250, 100):
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        if pix.width <= 0 or pix.height <= 0:
            continue

        arr = np.frombuffer(pix.samples, dtype=np.uint8)
        channels = pix.n
        if channels == 3:
            img = arr.reshape(pix.height, pix.width, 3)
            bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
        elif channels == 1:
            gray = arr.reshape(pix.height, pix.width)
            bgr = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        else:
            rgb_pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            arr = np.frombuffer(rgb_pix.samples, dtype=np.uint8).reshape(rgb_pix.height, rgb_pix.width, 3)
            bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)

        try:
            ok, decoded_info, _points, _straight = detector.detectAndDecodeMulti(bgr)
            if ok and decoded_info is not None:
                texts = [str(item).strip() for item in decoded_info if item is not None]
                non_empty = [t for t in texts if t]
                if non_empty:
                    return True, non_empty[0]
                if texts:
                    return True, ""
        except cv2.error:
            pass

        try:
            text, points, _straight = detector.detectAndDecode(bgr)
            if text and text.strip():
                return True, text.strip()
            if points is not None and text is not None and len(points) > 0 and text == "":
                # Solo aceptar sin texto si también detecta geometría limpia; evita falsos positivos
                continue
        except cv2.error:
            pass

    return False, ""


def _default_output_path(dest_dir: Path, prefix: str) -> Path:
    safe = _sanitize_prefix(prefix) or "Documento"
    counter = 1
    while True:
        candidate = dest_dir / f"{safe}_{counter:03d}.pdf"
        if not candidate.exists():
            return candidate
        counter += 1


def split_pdf_by_qr(
    pdf_path: str,
    output_dir: str | None = None,
    default_prefix: str = "",
    drop_separator_pages: bool = True,
    filename_builder: Callable[[str, Path], Path] | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> BatchSplitResult:
    """Detecta hojas separadoras con QR y divide el PDF en archivos individuales.

    Preserva cualquier capa de texto/OCR existente en cada página.
    Cada archivo resultante se escribe atómicamente mediante `.tmp.pdf` y `os.replace()`.
    """
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"No se encontró el archivo PDF: {pdf_path}")

    dest_dir = Path(output_dir) if output_dir else src.parent
    dest_dir.mkdir(parents=True, exist_ok=True)
    fallback_prefix = _sanitize_prefix(default_prefix) or _sanitize_prefix(src.stem) or "Documento"

    detector = cv2.QRCodeDetector()
    qr_pages: list[int] = []
    raw_groups: list[tuple[str, list[int]]] = []

    with pymupdf.open(str(src)) as doc:
        total_pages = len(doc)
        if total_pages == 0:
            raise ValueError("El PDF no contiene páginas.")

        current_pages: list[int] = []
        current_prefix = ""

        for idx in range(total_pages):
            if on_progress is not None:
                on_progress(f"Analizando códigos QR (página {idx + 1}/{total_pages})...")

            has_qr, qr_text = _detect_qr_on_page(doc[idx], detector)
            if has_qr:
                qr_pages.append(idx + 1)
                if current_pages:
                    raw_groups.append((current_prefix, current_pages))
                    current_pages = []
                current_prefix = _sanitize_prefix(qr_text)
                if not drop_separator_pages:
                    current_pages.append(idx)
            else:
                current_pages.append(idx)

        if current_pages:
            raw_groups.append((current_prefix, current_pages))

        if not qr_pages:
            return BatchSplitResult(source_pdf=src, qr_pages=[], segments=[])

        segments: list[SplitSegment] = []
        for group_idx, (seg_prefix, page_indices) in enumerate(raw_groups, start=1):
            if not page_indices:
                continue
            resolved_prefix = seg_prefix or fallback_prefix
            if filename_builder is not None:
                target_path = filename_builder(resolved_prefix, dest_dir)
            else:
                target_path = _default_output_path(dest_dir, resolved_prefix)

            if on_progress is not None:
                on_progress(f"Guardando segmento {group_idx}: {target_path.name}...")

            tmp_path = _temp_pdf_path(str(target_path))
            try:
                with pymupdf.open() as out_doc:
                    for p_idx in page_indices:
                        out_doc.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
                    out_doc.save(tmp_path, garbage=3, deflate=True)
                os.replace(tmp_path, target_path)
            except Exception:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                raise

            segments.append(
                SplitSegment(
                    output_path=target_path,
                    prefix=resolved_prefix,
                    page_numbers=[p + 1 for p in page_indices],
                )
            )

        return BatchSplitResult(source_pdf=src, qr_pages=qr_pages, segments=segments)


class BatchSplitWorker(QThread):
    """QThread para dividir un lote PDF por códigos QR sin bloquear la interfaz."""

    progress_updated = Signal(str)
    split_finished = Signal(object)  # BatchSplitResult
    error_occurred = Signal(str)

    def __init__(
        self,
        pdf_path: str,
        output_dir: str | None = None,
        default_prefix: str = "",
        drop_separator_pages: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._pdf_path = pdf_path
        self._output_dir = output_dir
        self._default_prefix = default_prefix
        self._drop_separator = drop_separator_pages

    def run(self) -> None:
        try:
            result = split_pdf_by_qr(
                pdf_path=self._pdf_path,
                output_dir=self._output_dir,
                default_prefix=self._default_prefix,
                drop_separator_pages=self._drop_separator,
                on_progress=self.progress_updated.emit,
            )
            self.split_finished.emit(result)
        except Exception as exc:
            self.error_occurred.emit(f"Error al dividir lote por QR: {exc}")
