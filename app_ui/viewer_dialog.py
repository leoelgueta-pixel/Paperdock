"""Ventana emergente dedicada para visualizar y editar páginas de un PDF."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ocr_engine import OcrWorker
from pdf_ops import (
    delete_pdf_page,
    get_pdf_page_count,
    render_pdf_page_png,
    rotate_pdf_page,
)
from print_ops import imprimir_archivos
from theme import ThemePalette, get_icon, get_palette


def _pixmap_from_png(png_bytes: bytes | None) -> QPixmap:
    if not png_bytes:
        return QPixmap()
    image = QImage.fromData(png_bytes, "PNG")
    return QPixmap.fromImage(image)


class VisorPdfDialog(QDialog):
    """Diálogo dedicado para visualizar, hacer zoom, rotar, eliminar páginas y aplicar OCR."""

    pdf_modified = Signal(str)

    DEFAULT_ZOOM_DPI = 135
    MIN_ZOOM_DPI = 75
    MAX_ZOOM_DPI = 300
    ZOOM_STEP_DPI = 30

    def __init__(
        self,
        pdf_path: str,
        palette: ThemePalette | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.current_pdf: str | None = pdf_path if pdf_path and os.path.isfile(pdf_path) else None
        self.current_page: int = 0
        self.page_count: int = 0
        self.zoom_dpi: int = self.DEFAULT_ZOOM_DPI
        self.has_changes: bool = False
        self._ocr_thread: OcrWorker | None = None
        self._palette = palette or get_palette("light")

        self.setWindowTitle(
            f"Visor PDF — {os.path.basename(self.current_pdf)}" if self.current_pdf else "Visor PDF"
        )
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.resize(1020, 760)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(8)

        # Cabecera
        header = QHBoxLayout()
        self.title_label = QLabel(os.path.basename(self.current_pdf) if self.current_pdf else "Visor PDF", self)
        self.title_label.setObjectName("PanelTitle")
        header.addWidget(self.title_label, 1)

        self.page_info_label = QLabel("Sin PDF", self)
        self.page_info_label.setObjectName("MutedText")
        header.addWidget(self.page_info_label)
        layout.addLayout(header)

        # Barra de herramientas
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)

        self.prev_btn = QPushButton("Anterior", self)
        self.prev_btn.clicked.connect(self._prev_page)
        toolbar.addWidget(self.prev_btn)

        self.next_btn = QPushButton("Siguiente", self)
        self.next_btn.clicked.connect(self._next_page)
        toolbar.addWidget(self.next_btn)

        toolbar.addSpacing(8)

        self.zoom_out_btn = QPushButton("", self)
        self.zoom_out_btn.setToolTip("Alejar vista")
        self.zoom_out_btn.clicked.connect(self._zoom_out)
        toolbar.addWidget(self.zoom_out_btn)

        self.zoom_label = QLabel("100%", self)
        self.zoom_label.setObjectName("MutedText")
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_label.setMinimumWidth(46)
        toolbar.addWidget(self.zoom_label)

        self.zoom_in_btn = QPushButton("", self)
        self.zoom_in_btn.setToolTip("Acercar vista")
        self.zoom_in_btn.clicked.connect(self._zoom_in)
        toolbar.addWidget(self.zoom_in_btn)

        self.zoom_reset_btn = QPushButton("100%", self)
        self.zoom_reset_btn.setToolTip("Restablecer zoom predeterminado")
        self.zoom_reset_btn.clicked.connect(self._zoom_reset)
        toolbar.addWidget(self.zoom_reset_btn)

        toolbar.addStretch(1)

        self.rotate_ccw_btn = QPushButton("-90°", self)
        self.rotate_ccw_btn.setToolTip("Rotar esta página 90° a la izquierda")
        self.rotate_ccw_btn.clicked.connect(lambda: self._rotate_current(-90))
        toolbar.addWidget(self.rotate_ccw_btn)

        self.rotate_cw_btn = QPushButton("Rotar 90°", self)
        self.rotate_cw_btn.setToolTip("Rotar esta página 90° a la derecha")
        self.rotate_cw_btn.clicked.connect(lambda: self._rotate_current(90))
        toolbar.addWidget(self.rotate_cw_btn)

        self.ocr_btn = QPushButton("Aplicar OCR", self)
        self.ocr_btn.setToolTip("Extraer texto offline y hacer este PDF buscable")
        self.ocr_btn.clicked.connect(self._apply_ocr)
        toolbar.addWidget(self.ocr_btn)

        self.print_btn = QPushButton("Imprimir...", self)
        self.print_btn.setToolTip("Imprimir este documento (Ctrl+P)")
        self.print_btn.clicked.connect(lambda: self._print_current(rapido=False))
        toolbar.addWidget(self.print_btn)

        self.quick_print_btn = QPushButton("Impresión rápida", self)
        self.quick_print_btn.setToolTip("Enviar directo a la impresora predeterminada (Ctrl+Shift+P)")
        self.quick_print_btn.clicked.connect(lambda: self._print_current(rapido=True))
        toolbar.addWidget(self.quick_print_btn)

        self.delete_btn = QPushButton("Eliminar página", self)
        self.delete_btn.setObjectName("DangerButton")
        self.delete_btn.setToolTip("Eliminar permanentemente la página actual")
        self.delete_btn.clicked.connect(self._delete_current)
        toolbar.addWidget(self.delete_btn)

        layout.addLayout(toolbar)

        # Contenido: tira lateral + área de vista previa ampliada con scroll
        viewer_split = QSplitter(Qt.Orientation.Horizontal, self)

        self.page_list = QListWidget(viewer_split)
        self.page_list.setFixedWidth(134)
        self.page_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.page_list.setFlow(QListWidget.Flow.TopToBottom)
        self.page_list.setWrapping(False)
        self.page_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.page_list.setIconSize(QSize(92, 120))
        self.page_list.setSpacing(6)
        self.page_list.currentRowChanged.connect(self._on_page_list_row_changed)

        self.preview_scroll = QScrollArea(viewer_split)
        self.preview_scroll.setWidgetResizable(True)
        self.preview_scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.preview_label = QLabel("Selecciona un documento PDF para visualizar sus páginas.", self.preview_scroll)
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setWordWrap(True)
        self.preview_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.preview_scroll.setWidget(self.preview_label)

        viewer_split.addWidget(self.page_list)
        viewer_split.addWidget(self.preview_scroll)
        viewer_split.setStretchFactor(0, 0)
        viewer_split.setStretchFactor(1, 1)
        layout.addWidget(viewer_split, 1)

        # Pie con estado y cerrar
        footer = QHBoxLayout()
        self.status_label = QLabel("Listo", self)
        self.status_label.setObjectName("MutedText")
        footer.addWidget(self.status_label, 1)

        self.close_btn = QPushButton("Cerrar", self)
        self.close_btn.clicked.connect(self.accept)
        footer.addWidget(self.close_btn)
        layout.addLayout(footer)

        self.apply_theme(self._palette)
        self.load_pdf(self.current_pdf)

        self._print_shortcut = QShortcut(QKeySequence("Ctrl+P"), self)
        self._print_shortcut.activated.connect(lambda: self._print_current(rapido=False))
        self._quick_print_shortcut = QShortcut(QKeySequence("Ctrl+Shift+P"), self)
        self._quick_print_shortcut.activated.connect(lambda: self._print_current(rapido=True))

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.prev_btn.setIcon(get_icon("fa5s.chevron-left", palette.icon))
        self.next_btn.setIcon(get_icon("fa5s.chevron-right", palette.icon))
        self.zoom_out_btn.setIcon(get_icon("fa5s.search-minus", palette.icon))
        self.zoom_in_btn.setIcon(get_icon("fa5s.search-plus", palette.icon))
        self.zoom_reset_btn.setIcon(get_icon("fa5s.expand", palette.icon))
        self.rotate_ccw_btn.setIcon(get_icon("fa5s.undo", palette.icon))
        self.rotate_cw_btn.setIcon(get_icon("fa5s.redo", palette.icon))
        self.ocr_btn.setIcon(get_icon("fa5s.magic", palette.accent))
        self.print_btn.setIcon(get_icon("fa5s.print", palette.icon))
        self.quick_print_btn.setIcon(get_icon("fa5s.bolt", palette.accent))
        self.delete_btn.setIcon(get_icon("fa5s.trash-alt", palette.danger))

    def load_pdf(self, pdf_path: str | None, keep_page: int = 0) -> None:
        self.current_pdf = pdf_path if pdf_path and os.path.isfile(pdf_path) else None
        self.page_list.blockSignals(True)
        self.page_list.clear()

        if not self.current_pdf:
            self.page_count = 0
            self.current_page = 0
            self.title_label.setText("Visor PDF")
            self.page_info_label.setText("Sin PDF")
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText("No se pudo cargar el archivo PDF.")
            self.page_list.blockSignals(False)
            self._update_controls()
            return

        try:
            self.page_count = get_pdf_page_count(self.current_pdf)
        except Exception as exc:
            self.page_count = 0
            self.current_page = 0
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText(f"Error al abrir PDF:\n{exc}")
            self.page_list.blockSignals(False)
            self._update_controls()
            return

        self.title_label.setText(os.path.basename(self.current_pdf))
        for idx in range(self.page_count):
            png_bytes, _ = render_pdf_page_png(self.current_pdf, idx, max_width=88, max_height=116)
            item = QListWidgetItem(f"Pág. {idx + 1}")
            item.setIcon(QIcon(_pixmap_from_png(png_bytes)))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.page_list.addItem(item)

        self.current_page = max(0, min(keep_page, self.page_count - 1))
        self.page_list.setCurrentRow(self.current_page)
        self.page_list.blockSignals(False)
        self._render_current_page()
        self._update_controls()

    def _render_current_page(self) -> None:
        if not self.current_pdf or self.page_count == 0:
            return
        try:
            png_bytes, _ = render_pdf_page_png(
                self.current_pdf,
                self.current_page,
                dpi=self.zoom_dpi,
            )
            pixmap = _pixmap_from_png(png_bytes)
            self.preview_label.setText("")
            self.preview_label.setPixmap(pixmap)
            self.page_info_label.setText(f"Página {self.current_page + 1} de {self.page_count}")
            pct = round((self.zoom_dpi / self.DEFAULT_ZOOM_DPI) * 100)
            self.zoom_label.setText(f"{pct}%")
        except Exception as exc:
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText(f"No se pudo renderizar la página:\n{exc}")

    def _update_controls(self) -> None:
        has_pdf = self.current_pdf is not None and self.page_count > 0
        ocr_running = self._ocr_thread is not None and self._ocr_thread.isRunning()
        self.prev_btn.setEnabled(has_pdf and self.current_page > 0)
        self.next_btn.setEnabled(has_pdf and self.current_page < self.page_count - 1)
        self.zoom_out_btn.setEnabled(has_pdf and self.zoom_dpi > self.MIN_ZOOM_DPI)
        self.zoom_in_btn.setEnabled(has_pdf and self.zoom_dpi < self.MAX_ZOOM_DPI)
        self.zoom_reset_btn.setEnabled(has_pdf)
        self.rotate_ccw_btn.setEnabled(has_pdf and not ocr_running)
        self.rotate_cw_btn.setEnabled(has_pdf and not ocr_running)
        self.ocr_btn.setEnabled(has_pdf and not ocr_running)
        self.print_btn.setEnabled(has_pdf)
        self.quick_print_btn.setEnabled(has_pdf)
        self.delete_btn.setEnabled(has_pdf and self.page_count > 1 and not ocr_running)

    def _print_current(self, rapido: bool = False) -> None:
        if not self.current_pdf:
            return
        imprimir_archivos(self, [Path(self.current_pdf)], rapido=rapido)

    def _zoom_in(self) -> None:
        if self.zoom_dpi < self.MAX_ZOOM_DPI:
            self.zoom_dpi = min(self.MAX_ZOOM_DPI, self.zoom_dpi + self.ZOOM_STEP_DPI)
            self._render_current_page()
            self._update_controls()

    def _zoom_out(self) -> None:
        if self.zoom_dpi > self.MIN_ZOOM_DPI:
            self.zoom_dpi = max(self.MIN_ZOOM_DPI, self.zoom_dpi - self.ZOOM_STEP_DPI)
            self._render_current_page()
            self._update_controls()

    def _zoom_reset(self) -> None:
        self.zoom_dpi = self.DEFAULT_ZOOM_DPI
        self._render_current_page()
        self._update_controls()

    def _on_page_list_row_changed(self, row: int) -> None:
        if row < 0 or row >= self.page_count:
            return
        self.current_page = row
        self._render_current_page()
        self._update_controls()

    def _prev_page(self) -> None:
        if self.current_page > 0:
            self.page_list.setCurrentRow(self.current_page - 1)

    def _next_page(self) -> None:
        if self.current_page < self.page_count - 1:
            self.page_list.setCurrentRow(self.current_page + 1)

    def _rotate_current(self, delta_degrees: int) -> None:
        if not self.current_pdf:
            return
        target_page = self.current_page
        try:
            new_rot = rotate_pdf_page(self.current_pdf, target_page, delta_degrees)
        except Exception as exc:
            QMessageBox.critical(self, "Error al rotar", f"No se pudo rotar la página:\n{exc}")
            return

        self.has_changes = True
        self.load_pdf(self.current_pdf, keep_page=target_page)
        self.status_label.setText(f"Página {target_page + 1} rotada ({new_rot}°).")

    def _delete_current(self) -> None:
        if not self.current_pdf or self.page_count <= 1:
            return
        target_page = self.current_page
        reply = QMessageBox.question(
            self,
            "Eliminar página",
            f"¿Eliminar la página {target_page + 1} de '{os.path.basename(self.current_pdf)}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            new_count = delete_pdf_page(self.current_pdf, target_page)
        except Exception as exc:
            QMessageBox.critical(self, "Error al eliminar página", f"No se pudo eliminar la página:\n{exc}")
            return

        self.has_changes = True
        next_page = min(target_page, new_count - 1)
        self.load_pdf(self.current_pdf, keep_page=next_page)
        self.status_label.setText(f"Página {target_page + 1} eliminada ({new_count} págs. restantes).")

    def _apply_ocr(self) -> None:
        if not self.current_pdf or (self._ocr_thread is not None and self._ocr_thread.isRunning()):
            return
        self.status_label.setText("Iniciando OCR offline...")
        self._ocr_thread = OcrWorker(pdf_path=self.current_pdf, parent=self)
        self._ocr_thread.progress_updated.connect(self._on_ocr_progress)
        self._ocr_thread.ocr_finished.connect(self._on_ocr_finished)
        self._ocr_thread.error_occurred.connect(self._on_ocr_error)
        self._ocr_thread.finished.connect(self._cleanup_ocr_thread)
        self._update_controls()
        self._ocr_thread.start()

    def _on_ocr_progress(self, _cur: int, _tot: int, message: str) -> None:
        self.status_label.setText(message)

    def _cleanup_ocr_thread(self) -> None:
        if self._ocr_thread is not None:
            self._ocr_thread.deleteLater()
            self._ocr_thread = None
        self._update_controls()

    def _on_ocr_finished(self, pdf_path: str, page_count: int, block_count: int) -> None:
        self.has_changes = True
        self.load_pdf(pdf_path, keep_page=self.current_page)
        self.status_label.setText(
            f"OCR completado: {block_count} bloques extraídos en {page_count} pág(s)."
        )

    def _on_ocr_error(self, message: str) -> None:
        self.status_label.setText(message)
        QMessageBox.warning(self, "Error en OCR", message)

    def done(self, result: int) -> None:
        if self._ocr_thread is not None and self._ocr_thread.isRunning():
            self._ocr_thread.quit()
            self._ocr_thread.wait(5000)
        if self.has_changes and self.current_pdf:
            self.pdf_modified.emit(self.current_pdf)
        super().done(result)
