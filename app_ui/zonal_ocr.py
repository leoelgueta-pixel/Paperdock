"""OCR Zonal: selección visual de regiones normalizadas (0.0-1.0) y extracción con RapidOCR + PyMuPDF."""

from __future__ import annotations

import io
import json
import os
import re
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

import pymupdf
from PIL import Image, ImageOps, ImageSequence
from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app_paths import ARCHIVO_PLANTILLAS_ZONALES
from ocr_engine import extract_ocr_blocks
from theme import ThemePalette, get_icon, get_palette

ZONAL_TEMPLATES_JSON_PATH = str(ARCHIVO_PLANTILLAS_ZONALES)
SUPPORTED_SAMPLE_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}


@dataclass
class ZonalTemplate:
    id: str
    name: str
    x1: float
    y1: float
    x2: float
    y2: float
    page_index: int = 0
    regex: str = ""


@dataclass(frozen=True)
class ZonalExtractResult:
    raw_text: str
    extracted_value: str
    regex_matched: bool
    blocks_count: int


def normalize_box(x1: float, y1: float, x2: float, y2: float) -> tuple[float, float, float, float]:
    nx1 = max(0.0, min(1.0, float(min(x1, x2))))
    ny1 = max(0.0, min(1.0, float(min(y1, y2))))
    nx2 = max(0.0, min(1.0, float(max(x1, x2))))
    ny2 = max(0.0, min(1.0, float(max(y1, y2))))
    return round(nx1, 4), round(ny1, 4), round(nx2, 4), round(ny2, 4)


def load_zonal_templates(json_path: str = ZONAL_TEMPLATES_JSON_PATH) -> list[ZonalTemplate]:
    if not os.path.isfile(json_path):
        return []
    try:
        with open(json_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        entries = raw.get("templates", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        templates: list[ZonalTemplate] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name", "")).strip()
            if not name:
                continue
            x1, y1, x2, y2 = normalize_box(
                float(entry.get("x1", 0.0)),
                float(entry.get("y1", 0.0)),
                float(entry.get("x2", 1.0)),
                float(entry.get("y2", 1.0)),
            )
            if (x2 - x1) <= 0.001 or (y2 - y1) <= 0.001:
                continue
            templates.append(
                ZonalTemplate(
                    id=str(entry.get("id", "")).strip() or uuid.uuid4().hex[:10],
                    name=name,
                    x1=x1,
                    y1=y1,
                    x2=x2,
                    y2=y2,
                    page_index=max(0, int(entry.get("page_index", 0))),
                    regex=str(entry.get("regex", "")).strip(),
                )
            )
        return templates
    except Exception:
        return []


def save_zonal_templates(
    templates: list[ZonalTemplate],
    json_path: str = ZONAL_TEMPLATES_JSON_PATH,
) -> None:
    parent = os.path.dirname(json_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = f"{json_path}.tmp"
    payload = {"templates": [asdict(t) for t in templates]}
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    os.replace(tmp_path, json_path)


def upsert_zonal_template(
    template: ZonalTemplate,
    json_path: str = ZONAL_TEMPLATES_JSON_PATH,
) -> list[ZonalTemplate]:
    templates = load_zonal_templates(json_path)
    updated: list[ZonalTemplate] = []
    replaced = False
    for item in templates:
        if item.id == template.id:
            updated.append(template)
            replaced = True
        else:
            updated.append(item)
    if not replaced:
        updated.append(template)
    save_zonal_templates(updated, json_path)
    return updated


def delete_zonal_template(
    template_id: str,
    json_path: str = ZONAL_TEMPLATES_JSON_PATH,
) -> list[ZonalTemplate]:
    templates = [t for t in load_zonal_templates(json_path) if t.id != template_id]
    save_zonal_templates(templates, json_path)
    return templates


def get_zonal_template_by_id(
    template_id: str,
    json_path: str = ZONAL_TEMPLATES_JSON_PATH,
) -> ZonalTemplate | None:
    if not template_id:
        return None
    for tpl in load_zonal_templates(json_path):
        if tpl.id == template_id:
            return tpl
    return None


def _apply_optional_regex(raw_text: str, regex: str) -> tuple[str, bool]:
    cleaned_regex = (regex or "").strip()
    if not cleaned_regex:
        return raw_text.strip(), True
    try:
        match = re.search(cleaned_regex, raw_text, re.IGNORECASE | re.MULTILINE)
    except re.error:
        return "", False
    if match is None:
        return "", False
    if match.lastindex and match.lastindex >= 1:
        for group_idx in range(1, match.lastindex + 1):
            grp = match.group(group_idx)
            if grp is not None and grp.strip():
                return grp.strip(), True
    return match.group(0).strip(), True


def extract_zonal_text_from_pdf(
    pdf_path: str,
    template: ZonalTemplate,
    dpi: int = 250,
    min_confidence: float = 0.25,
) -> ZonalExtractResult:
    """Recorta la región normalizada del PDF, ejecuta RapidOCR y aplica RegEx opcional."""
    if not os.path.isfile(pdf_path):
        raise FileNotFoundError(f"No se encontró el PDF: {pdf_path}")

    x1, y1, x2, y2 = normalize_box(template.x1, template.y1, template.x2, template.y2)
    if (x2 - x1) <= 0.001 or (y2 - y1) <= 0.001:
        raise ValueError("Las coordenadas zonales están vacías o son demasiado pequeñas.")

    with pymupdf.open(pdf_path) as doc:
        if len(doc) == 0:
            raise ValueError("El PDF no contiene páginas.")
        page_idx = min(max(0, template.page_index), len(doc) - 1)
        page = doc[page_idx]
        rect = page.rect
        clip = pymupdf.Rect(
            rect.x0 + x1 * rect.width,
            rect.y0 + y1 * rect.height,
            rect.x0 + x2 * rect.width,
            rect.y0 + y2 * rect.height,
        )
        pix = page.get_pixmap(clip=clip, dpi=dpi, alpha=False)
        blocks = extract_ocr_blocks(pix.tobytes("png"), min_confidence=min_confidence)
        raw_text = " ".join(b.text for b in blocks).strip()
        if not raw_text:
            raw_text = (page.get_text("text", clip=clip) or "").strip()

    extracted, matched = _apply_optional_regex(raw_text, template.regex)
    return ZonalExtractResult(
        raw_text=raw_text,
        extracted_value=extracted,
        regex_matched=matched,
        blocks_count=len(blocks),
    )


def extract_zonal_text(
    sample_path: str,
    template: ZonalTemplate,
    dpi: int = 250,
    min_confidence: float = 0.25,
) -> ZonalExtractResult:
    """Extrae texto zonal desde un PDF o una imagen (.png/.jpg/.jpeg/.tif)."""
    ext = Path(sample_path).suffix.lower()
    if ext == ".pdf":
        return extract_zonal_text_from_pdf(sample_path, template, dpi=dpi, min_confidence=min_confidence)

    if ext not in SUPPORTED_SAMPLE_EXTENSIONS:
        raise ValueError(f"Formato no soportado para OCR zonal: {ext}")
    if not os.path.isfile(sample_path):
        raise FileNotFoundError(f"No se encontró la imagen: {sample_path}")

    x1, y1, x2, y2 = normalize_box(template.x1, template.y1, template.x2, template.y2)
    if (x2 - x1) <= 0.001 or (y2 - y1) <= 0.001:
        raise ValueError("Las coordenadas zonales están vacías o son demasiado pequeñas.")

    with Image.open(sample_path) as img:
        frames = list(ImageSequence.Iterator(img))
        if not frames:
            raise ValueError("La imagen no contiene páginas legibles.")
        idx = min(max(0, template.page_index), len(frames) - 1)
        frame = ImageOps.exif_transpose(frames[idx])
        if frame.mode not in ("RGB", "L"):
            frame = frame.convert("RGB")
        w, h = frame.size
        crop_box = (
            max(0, int(x1 * w)),
            max(0, int(y1 * h)),
            min(w, max(1, int(x2 * w))),
            min(h, max(1, int(y2 * h))),
        )
        cropped = frame.crop(crop_box)
        buf = io.BytesIO()
        cropped.save(buf, format="PNG")
        blocks = extract_ocr_blocks(buf.getvalue(), min_confidence=min_confidence)
        raw_text = " ".join(b.text for b in blocks).strip()

    extracted, matched = _apply_optional_regex(raw_text, template.regex)
    return ZonalExtractResult(
        raw_text=raw_text,
        extracted_value=extracted,
        regex_matched=matched,
        blocks_count=len(blocks),
    )


def get_sample_page_count(sample_path: str) -> int:
    ext = Path(sample_path).suffix.lower()
    if ext == ".pdf":
        with pymupdf.open(sample_path) as doc:
            return len(doc)
    with Image.open(sample_path) as img:
        return getattr(img, "n_frames", 1)


def render_sample_preview_pixmap(sample_path: str, page_index: int = 0, dpi: int = 140) -> QPixmap:
    ext = Path(sample_path).suffix.lower()
    if ext == ".pdf":
        with pymupdf.open(sample_path) as doc:
            if len(doc) == 0:
                return QPixmap()
            idx = min(max(0, page_index), len(doc) - 1)
            pix = doc[idx].get_pixmap(dpi=dpi, alpha=False)
            qimg = QImage.fromData(pix.tobytes("png"), "PNG")
            return QPixmap.fromImage(qimg)

    with Image.open(sample_path) as img:
        frames = list(ImageSequence.Iterator(img))
        if not frames:
            return QPixmap()
        idx = min(max(0, page_index), len(frames) - 1)
        frame = ImageOps.exif_transpose(frames[idx])
        if frame.mode != "RGBA":
            frame = frame.convert("RGBA")
        buf = io.BytesIO()
        frame.save(buf, format="PNG")
        qimg = QImage.fromData(buf.getvalue(), "PNG")
        return QPixmap.fromImage(qimg)


class ZonalCanvasWidget(QWidget):
    """Lienzo interactivo para dibujar un rectángulo normalizado (0.0 a 1.0) sobre una página."""

    zone_changed = Signal(float, float, float, float)

    def __init__(self, palette: ThemePalette | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette or get_palette("light")
        self._pixmap = QPixmap()
        self._image_rect = QRect()
        self._zone: tuple[float, float, float, float] | None = None
        self._dragging = False
        self._drag_start_norm: tuple[float, float] | None = None

        self.setMinimumSize(360, 420)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def set_pixmap(self, pixmap: QPixmap) -> None:
        self._pixmap = pixmap
        self.update()

    def set_zone(self, zone: tuple[float, float, float, float] | None) -> None:
        if zone is None:
            self._zone = None
        else:
            self._zone = normalize_box(*zone)
        self.update()

    def current_zone(self) -> tuple[float, float, float, float] | None:
        return self._zone

    def _compute_image_rect(self) -> QRect:
        if self._pixmap.isNull():
            return QRect()
        pad = 10
        avail = self.rect().adjusted(pad, pad, -pad, -pad)
        if avail.width() <= 0 or avail.height() <= 0:
            return QRect()
        scaled = self._pixmap.size().scaled(avail.size(), Qt.AspectRatioMode.KeepAspectRatio)
        x = avail.x() + (avail.width() - scaled.width()) // 2
        y = avail.y() + (avail.height() - scaled.height()) // 2
        return QRect(x, y, scaled.width(), scaled.height())

    def _pos_to_norm(self, pos: QPoint) -> tuple[float, float] | None:
        r = self._compute_image_rect()
        if not r.isValid() or r.width() <= 0 or r.height() <= 0:
            return None
        cx = max(r.left(), min(r.right(), pos.x()))
        cy = max(r.top(), min(r.bottom(), pos.y()))
        nx = (cx - r.left()) / float(r.width())
        ny = (cy - r.top()) / float(r.height())
        return max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._pixmap.isNull():
            pt = self._pos_to_norm(event.position().toPoint())
            if pt is not None:
                self._dragging = True
                self._drag_start_norm = pt
                self._zone = normalize_box(pt[0], pt[1], pt[0], pt[1])
                self.update()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and self._drag_start_norm is not None:
            pt = self._pos_to_norm(event.position().toPoint())
            if pt is not None:
                self._zone = normalize_box(self._drag_start_norm[0], self._drag_start_norm[1], pt[0], pt[1])
                self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            pt = self._pos_to_norm(event.position().toPoint())
            if pt is not None and self._drag_start_norm is not None:
                box = normalize_box(self._drag_start_norm[0], self._drag_start_norm[1], pt[0], pt[1])
                if (box[2] - box[0]) >= 0.01 and (box[3] - box[1]) >= 0.01:
                    self._zone = box
                    self.zone_changed.emit(*box)
                else:
                    self._zone = None
            self._drag_start_norm = None
            self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        bg = QColor("#0F172A" if self._palette.name == "dark" else "#E2E8F0")
        painter.fillRect(self.rect(), bg)

        if self._pixmap.isNull():
            painter.setPen(QColor(self._palette.icon_muted))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "Carga un PDF o imagen de muestra\ny arrastra con el mouse para marcar la zona OCR",
            )
            return

        img_rect = self._compute_image_rect()
        self._image_rect = img_rect
        painter.drawPixmap(img_rect, self._pixmap)

        if self._zone is not None:
            x1, y1, x2, y2 = self._zone
            sel_rect = QRectF(
                img_rect.left() + x1 * img_rect.width(),
                img_rect.top() + y1 * img_rect.height(),
                (x2 - x1) * img_rect.width(),
                (y2 - y1) * img_rect.height(),
            )
            accent = QColor(self._palette.accent)
            fill = QColor(accent)
            fill.setAlpha(45)
            painter.fillRect(sel_rect, QBrush(fill))
            pen = QPen(accent, 2, Qt.PenStyle.SolidLine)
            painter.setPen(pen)
            painter.drawRect(sel_rect)


class ZonalOcrDialog(QDialog):
    """Diálogo de OCR Zonal compatible con Modo Claro/Oscuro para crear plantillas y extraer datos."""

    templates_changed = Signal()

    def __init__(
        self,
        palette: ThemePalette | None = None,
        sample_path: str | None = None,
        templates_path: str = ZONAL_TEMPLATES_JSON_PATH,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette or get_palette("light")
        self._templates_path = templates_path
        self._templates: list[ZonalTemplate] = load_zonal_templates(self._templates_path)
        self._sample_path: str | None = None
        self._page_count: int = 1
        self._editing_id: str | None = None

        self.setWindowTitle("OCR Zonal — Plantillas y Extracción")
        self.resize(980, 680)
        self.setMinimumSize(820, 560)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 10)
        root.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setChildrenCollapsible(False)

        # Panel izquierdo: plantillas y prueba OCR
        left_panel = QWidget(splitter)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 6, 0)
        left_layout.setSpacing(10)

        tpl_box = QGroupBox("Plantillas zonales guardadas", left_panel)
        tpl_layout = QVBoxLayout(tpl_box)
        tpl_layout.setSpacing(6)

        self.templates_list = QListWidget(tpl_box)
        self.templates_list.currentRowChanged.connect(self._on_template_selected)
        tpl_layout.addWidget(self.templates_list, 1)

        tpl_btns = QHBoxLayout()
        self.new_tpl_btn = QPushButton("Nueva", tpl_box)
        self.new_tpl_btn.clicked.connect(self._on_new_template)
        tpl_btns.addWidget(self.new_tpl_btn)

        self.delete_tpl_btn = QPushButton("Eliminar", tpl_box)
        self.delete_tpl_btn.setObjectName("DangerButton")
        self.delete_tpl_btn.clicked.connect(self._on_delete_template)
        tpl_btns.addWidget(self.delete_tpl_btn)
        tpl_layout.addLayout(tpl_btns)
        left_layout.addWidget(tpl_box, 2)

        edit_box = QGroupBox("Definición de zona", left_panel)
        edit_form = QFormLayout(edit_box)
        edit_form.setSpacing(8)

        self.name_input = QLineEdit(edit_box)
        self.name_input.setPlaceholderText("Ej. Numero Factura")
        edit_form.addRow("Nombre:", self.name_input)

        self.coords_label = QLabel("Sin zona seleccionada (arrastra en la vista previa)", edit_box)
        self.coords_label.setObjectName("MutedText")
        self.coords_label.setWordWrap(True)
        edit_form.addRow("Coordenadas:", self.coords_label)

        self.regex_input = QLineEdit(edit_box)
        self.regex_input.setPlaceholderText("Opcional: ej. (\\d{4,10}) o FACT-\\d+")
        edit_form.addRow("RegEx opcional:", self.regex_input)

        zone_actions = QHBoxLayout()
        self.save_tpl_btn = QPushButton("Guardar plantilla", edit_box)
        self.save_tpl_btn.setObjectName("PrimaryScanButton")
        self.save_tpl_btn.clicked.connect(self._on_save_template)
        zone_actions.addWidget(self.save_tpl_btn)

        self.test_ocr_btn = QPushButton("Probar OCR Zonal", edit_box)
        self.test_ocr_btn.clicked.connect(self._on_test_zonal_ocr)
        zone_actions.addWidget(self.test_ocr_btn)
        edit_form.addRow(zone_actions)

        left_layout.addWidget(edit_box)

        result_box = QGroupBox("Resultado de extracción", left_panel)
        result_layout = QVBoxLayout(result_box)
        result_layout.setSpacing(6)

        self.extracted_value_input = QLineEdit(result_box)
        self.extracted_value_input.setReadOnly(True)
        self.extracted_value_input.setPlaceholderText("Valor extraído (aplicando RegEx si se indicó)")
        val_row = QHBoxLayout()
        val_row.addWidget(QLabel("Valor:", result_box))
        val_row.addWidget(self.extracted_value_input, 1)
        self.copy_val_btn = QPushButton("Copiar", result_box)
        self.copy_val_btn.clicked.connect(self._copy_extracted_value)
        val_row.addWidget(self.copy_val_btn)
        result_layout.addLayout(val_row)

        self.raw_text_edit = QPlainTextEdit(result_box)
        self.raw_text_edit.setReadOnly(True)
        self.raw_text_edit.setMaximumHeight(95)
        self.raw_text_edit.setPlaceholderText("Texto completo reconocido dentro del rectángulo...")
        result_layout.addWidget(self.raw_text_edit)
        left_layout.addWidget(result_box, 1)

        # Panel derecho: muestra + canvas
        right_panel = QWidget(splitter)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(6, 0, 0, 0)
        right_layout.setSpacing(8)

        sample_bar = QHBoxLayout()
        self.load_sample_btn = QPushButton("Cargar PDF / Imagen...", right_panel)
        self.load_sample_btn.clicked.connect(self._browse_sample)
        sample_bar.addWidget(self.load_sample_btn)

        self.sample_name_label = QLabel("Sin archivo de muestra", right_panel)
        self.sample_name_label.setObjectName("MutedText")
        sample_bar.addWidget(self.sample_name_label, 1)

        sample_bar.addWidget(QLabel("Página:", right_panel))
        self.page_spin = QSpinBox(right_panel)
        self.page_spin.setMinimum(1)
        self.page_spin.setMaximum(1)
        self.page_spin.setEnabled(False)
        self.page_spin.valueChanged.connect(self._on_page_changed)
        sample_bar.addWidget(self.page_spin)
        right_layout.addLayout(sample_bar)

        self.canvas = ZonalCanvasWidget(palette=self._palette, parent=right_panel)
        self.canvas.zone_changed.connect(self._on_canvas_zone_changed)
        right_layout.addWidget(self.canvas, 1)

        splitter.addWidget(left_panel)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([380, 580])
        root.addWidget(splitter, 1)

        footer = QHBoxLayout()
        self.status_label = QLabel("Dibuja un rectángulo en el documento de muestra para definir una zona.", self)
        self.status_label.setObjectName("MutedText")
        footer.addWidget(self.status_label, 1)

        self.close_btn = QPushButton("Cerrar", self)
        self.close_btn.clicked.connect(self.accept)
        footer.addWidget(self.close_btn)
        root.addLayout(footer)

        self.apply_theme(self._palette)
        self._populate_templates()

        if sample_path and os.path.isfile(sample_path):
            self.load_sample_file(sample_path)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.canvas.set_palette(palette)
        self.new_tpl_btn.setIcon(get_icon("fa5s.plus", palette.icon))
        self.delete_tpl_btn.setIcon(get_icon("fa5s.trash-alt", palette.danger))
        self.save_tpl_btn.setIcon(get_icon("fa5s.save", palette.on_primary))
        self.test_ocr_btn.setIcon(get_icon("fa5s.crop-alt", palette.accent))
        self.copy_val_btn.setIcon(get_icon("fa5s.copy", palette.icon))
        self.load_sample_btn.setIcon(get_icon("fa5s.file-import", palette.icon))
        self._populate_templates()

    def _populate_templates(self) -> None:
        selected_id = self._editing_id
        self._templates = load_zonal_templates(self._templates_path)
        self.templates_list.blockSignals(True)
        self.templates_list.clear()
        sel_row = -1
        for idx, tpl in enumerate(self._templates):
            label = f"{tpl.name}  ({tpl.x1:.2f}, {tpl.y1:.2f} → {tpl.x2:.2f}, {tpl.y2:.2f})"
            item = QListWidgetItem(get_icon("fa5s.vector-square", self._palette.accent), label)
            item.setData(Qt.ItemDataRole.UserRole, tpl.id)
            item.setToolTip(
                f"Nombre: {tpl.name}\n"
                f"Página: {tpl.page_index + 1}\n"
                f"Zona: ({tpl.x1:.3f}, {tpl.y1:.3f}) a ({tpl.x2:.3f}, {tpl.y2:.3f})\n"
                f"RegEx: {tpl.regex or '(ninguna)'}"
            )
            self.templates_list.addItem(item)
            if selected_id and tpl.id == selected_id:
                sel_row = idx
        self.templates_list.blockSignals(False)
        if sel_row >= 0:
            self.templates_list.setCurrentRow(sel_row)
        self.delete_tpl_btn.setEnabled(bool(self._templates))

    def _selected_template(self) -> ZonalTemplate | None:
        item = self.templates_list.currentItem()
        if item is None:
            return None
        tid = item.data(Qt.ItemDataRole.UserRole)
        for tpl in self._templates:
            if tpl.id == tid:
                return tpl
        return None

    def _on_template_selected(self, _row: int) -> None:
        tpl = self._selected_template()
        if tpl is None:
            return
        self._editing_id = tpl.id
        self.name_input.setText(tpl.name)
        self.regex_input.setText(tpl.regex)
        self.canvas.set_zone((tpl.x1, tpl.y1, tpl.x2, tpl.y2))
        self._update_coords_label((tpl.x1, tpl.y1, tpl.x2, tpl.y2))
        target_page = min(max(1, tpl.page_index + 1), self._page_count)
        if self.page_spin.isEnabled() and self.page_spin.value() != target_page:
            self.page_spin.setValue(target_page)

    def _on_new_template(self) -> None:
        self._editing_id = None
        self.templates_list.clearSelection()
        self.name_input.clear()
        self.regex_input.clear()
        self.canvas.set_zone(None)
        self._update_coords_label(None)
        self.name_input.setFocus()

    def _on_delete_template(self) -> None:
        tpl = self._selected_template()
        if tpl is None:
            return
        reply = QMessageBox.question(
            self,
            "Eliminar plantilla",
            f"¿Eliminar la plantilla zonal '{tpl.name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        delete_zonal_template(tpl.id, self._templates_path)
        self._editing_id = None
        self._populate_templates()
        self.templates_changed.emit()
        self.status_label.setText(f"Plantilla eliminada: {tpl.name}")

    def _browse_sample(self) -> None:
        start_dir = os.path.dirname(self._sample_path) if self._sample_path else os.path.expanduser("~/Documents")
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Cargar documento de muestra",
            start_dir,
            "Documentos e imágenes (*.pdf *.png *.jpg *.jpeg *.tif *.tiff)",
        )
        if chosen:
            self.load_sample_file(chosen)

    def load_sample_file(self, sample_path: str) -> None:
        try:
            count = max(1, get_sample_page_count(sample_path))
        except Exception as exc:
            QMessageBox.warning(self, "Error al abrir muestra", f"No se pudo abrir el archivo:\n{exc}")
            return

        self._sample_path = sample_path
        self._page_count = count
        self.sample_name_label.setText(os.path.basename(sample_path))
        self.page_spin.blockSignals(True)
        self.page_spin.setMaximum(count)
        self.page_spin.setValue(1)
        self.page_spin.setEnabled(count > 1)
        self.page_spin.blockSignals(False)
        self._render_current_sample_page()
        self.status_label.setText(f"Muestra cargada: {os.path.basename(sample_path)}")

    def _on_page_changed(self, _value: int) -> None:
        self._render_current_sample_page()

    def _render_current_sample_page(self) -> None:
        if not self._sample_path or not os.path.isfile(self._sample_path):
            return
        pix = render_sample_preview_pixmap(self._sample_path, page_index=self.page_spin.value() - 1)
        self.canvas.set_pixmap(pix)

    def _on_canvas_zone_changed(self, x1: float, y1: float, x2: float, y2: float) -> None:
        self._update_coords_label((x1, y1, x2, y2))

    def _update_coords_label(self, zone: tuple[float, float, float, float] | None) -> None:
        if zone is None:
            self.coords_label.setText("Sin zona seleccionada (arrastra en la vista previa)")
            return
        self.coords_label.setText(f"X1={zone[0]:.3f}, Y1={zone[1]:.3f}, X2={zone[2]:.3f}, Y2={zone[3]:.3f}")

    def _on_save_template(self) -> None:
        name = self.name_input.text().strip()
        zone = self.canvas.current_zone()
        regex = self.regex_input.text().strip()

        if not name:
            QMessageBox.warning(self, "Nombre requerido", "Ingresa un nombre para la plantilla zonal.")
            return
        if zone is None:
            QMessageBox.warning(self, "Zona requerida", "Dibuja un rectángulo sobre la vista previa primero.")
            return
        if regex:
            try:
                re.compile(regex)
            except re.error as exc:
                QMessageBox.warning(self, "RegEx inválida", f"La expresión regular no es válida:\n{exc}")
                return

        tpl = ZonalTemplate(
            id=self._editing_id or uuid.uuid4().hex[:10],
            name=name,
            x1=zone[0],
            y1=zone[1],
            x2=zone[2],
            y2=zone[3],
            page_index=max(0, self.page_spin.value() - 1),
            regex=regex,
        )
        upsert_zonal_template(tpl, self._templates_path)
        self._editing_id = tpl.id
        self._populate_templates()
        self.templates_changed.emit()
        self.status_label.setText(f"Plantilla '{tpl.name}' guardada.")

    def _on_test_zonal_ocr(self) -> None:
        if not self._sample_path or not os.path.isfile(self._sample_path):
            QMessageBox.information(self, "Sin muestra", "Carga primero un PDF o imagen de muestra.")
            return
        zone = self.canvas.current_zone()
        if zone is None:
            QMessageBox.information(self, "Sin zona", "Dibuja un rectángulo sobre el área que deseas leer.")
            return

        regex = self.regex_input.text().strip()
        if regex:
            try:
                re.compile(regex)
            except re.error as exc:
                QMessageBox.warning(self, "RegEx inválida", f"La expresión regular no es válida:\n{exc}")
                return

        tpl = ZonalTemplate(
            id="preview",
            name=self.name_input.text().strip() or "Prueba",
            x1=zone[0],
            y1=zone[1],
            x2=zone[2],
            y2=zone[3],
            page_index=max(0, self.page_spin.value() - 1),
            regex=regex,
        )
        self.status_label.setText("Ejecutando OCR zonal...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            res = extract_zonal_text(self._sample_path, tpl)
        except Exception as exc:
            QMessageBox.critical(self, "Error en OCR Zonal", str(exc))
            self.status_label.setText(f"Error: {exc}")
            return
        finally:
            QApplication.restoreOverrideCursor()

        self.raw_text_edit.setPlainText(res.raw_text)
        self.extracted_value_input.setText(res.extracted_value)
        if regex and not res.regex_matched:
            self.status_label.setText("OCR completado, pero la RegEx no encontró coincidencias.")
        else:
            self.status_label.setText(
                f"OCR Zonal completado ({res.blocks_count} bloque(s)): '{res.extracted_value or '(vacío)'}'"
            )

    def _copy_extracted_value(self) -> None:
        val = self.extracted_value_input.text().strip() or self.raw_text_edit.toPlainText().strip()
        if not val:
            return
        QApplication.clipboard().setText(val)
        self.status_label.setText(f"Copiado al portapapeles: {val}")
