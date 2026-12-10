"""Punto de entrada principal de la interfaz PySide6 de PaperPort Moderno."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from datetime import datetime

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QToolBar,
    QWidget,
)

from pathlib import Path

from app_paths import (
    ARCHIVO_CONFIG,
    ARCHIVO_HOT_FOLDER,
    ARCHIVO_PLANTILLAS_ZONALES,
    ARCHIVO_SCANNERS,
    ARCHIVO_SMTP,
    ARCHIVO_WORKSPACES,
    RUTA_SCAN_WORKER,
    migrar_datos_antiguos,
    obtener_ruta_icono,
)
from batch_splitter import BatchSplitResult, BatchSplitWorker
from hot_folder import HotFolderLogEntry, HotFolderMonitorThread
from hot_folder_dialog import HotFolderDialog
from ocr_engine import OcrWorker
from office_export import OfficeExportWorker
from pdf_ops import trash_or_delete_file
from print_ops import imprimir_archivos
from scanner_bridge import ScannerDevice, ScannerListThread, ScanWorkerThread, merge_scanners
from scanner_manager import ScannerManagerDialog
from scanners_store import load_scanners
from smtp_sender import SendEmailDialog, SmtpConfigDialog
from theme import get_icon, get_palette
from viewer_dialog import VisorPdfDialog
from widgets import DesktopPanel, FolderNavigatorPanel
from zonal_ocr import ZonalOcrDialog


class MainWindow(QMainWindow):
    """Ventana principal dividida en 2 paneles mediante QSplitter y barra de escaneo."""

    def __init__(
        self,
        initial_folder: str | None = None,
        auto_load_scanners: bool = True,
        initial_theme: str | None = None,
        auto_start_hot_folder: bool = True,
    ) -> None:
        super().__init__()
        self.setWindowTitle("PaperDock")
        self.resize(1366, 820)

        icono = obtener_ruta_icono()
        if icono is not None:
            self.setWindowIcon(QIcon(str(icono)))

        migrar_datos_antiguos()
        self._config_file = ARCHIVO_CONFIG
        loaded_theme = self._load_theme_from_config()
        resolved_theme = initial_theme if initial_theme in ("light", "dark") else loaded_theme
        self._theme_name = resolved_theme if resolved_theme in ("light", "dark") else "light"
        self._list_thread: ScannerListThread | None = None
        self._scan_thread: ScanWorkerThread | None = None
        self._ocr_thread: OcrWorker | None = None
        self._export_thread: OfficeExportWorker | None = None
        self._split_thread: BatchSplitWorker | None = None
        self._hot_folder_thread: HotFolderMonitorThread | None = None
        self._active_scan_temp_dir: str | None = None
        self._active_scan_target_dir: str | None = None
        self._active_scan_dpi: int = 300
        self._active_ocr_pngs: list[str] | None = None
        self._active_viewer: VisorPdfDialog | None = None
        self._active_scanner_manager: ScannerManagerDialog | None = None
        self._active_hot_folder_dialog: HotFolderDialog | None = None
        self._active_zonal_dialog: ZonalOcrDialog | None = None
        self._active_smtp_dialog: SmtpConfigDialog | None = None
        self._detected_devices: list[ScannerDevice] = []
        self._scanners_file: str = str(ARCHIVO_SCANNERS)
        self._worker_path: str | None = str(RUTA_SCAN_WORKER) if RUTA_SCAN_WORKER.is_file() else None

        default_dir = initial_folder or os.path.expanduser("~/Documents")
        if not os.path.isdir(default_dir):
            default_dir = os.getcwd()

        self.scan_toolbar = self._build_scan_toolbar()
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.scan_toolbar)
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
        self.actions_toolbar = self._build_actions_toolbar()
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.actions_toolbar)
        self._build_menu_bar()

        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)

        self.left_panel = FolderNavigatorPanel(
            workspaces_file=str(ARCHIVO_WORKSPACES),
            parent=self.splitter,
        )
        self.left_panel.setMinimumWidth(290)
        self.left_panel.add_workspace_btn.setText("+ Carpeta/Red")
        self.left_panel.new_subfolder_btn.setText("+ Subcarpeta")

        self.center_panel = DesktopPanel(parent=self.splitter)
        self.center_panel.grid_host.setObjectName("DesktopGridHost")
        self.center_panel.scroll.viewport().setObjectName("DesktopViewport")

        self.splitter.addWidget(self.left_panel)
        self.splitter.addWidget(self.center_panel)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([300, 1066])

        self.setCentralWidget(self.splitter)

        self.status_bar = QStatusBar(self)
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Listo")

        # Conexión entre los 2 paneles
        self.left_panel.folder_selected.connect(self.center_panel.load_folder)
        self.left_panel.pdf_move_requested.connect(self._on_pdf_move_requested)
        self.left_panel.status_message.connect(self.status_bar.showMessage)

        self.center_panel.pdf_open_requested.connect(self.open_pdf_viewer)
        self.center_panel.print_requested.connect(lambda p: self.print_file(p, rapido=False))
        self.center_panel.quick_print_requested.connect(lambda p: self.print_file(p, rapido=True))
        self.center_panel.pdf_stacked.connect(self._on_pdf_stacked)
        self.center_panel.ocr_requested.connect(self._start_manual_ocr)
        self.center_panel.zonal_ocr_requested.connect(self.open_zonal_ocr_for_pdf)
        self.center_panel.export_docx_requested.connect(lambda p: self._export_pdf_office(p, "docx"))
        self.center_panel.export_xlsx_requested.connect(lambda p: self._export_pdf_office(p, "xlsx"))
        self.center_panel.split_qr_requested.connect(self._start_qr_batch_split)
        self.center_panel.email_requested.connect(self.send_pdf_by_email)
        self.center_panel.delete_requested.connect(self.delete_pdf_file)
        self.center_panel.status_message.connect(self.status_bar.showMessage)

        self._print_shortcut = QShortcut(QKeySequence("Ctrl+P"), self)
        self._print_shortcut.activated.connect(self.print_selected)
        self._quick_print_shortcut = QShortcut(QKeySequence("Ctrl+Shift+P"), self)
        self._quick_print_shortcut.activated.connect(self.quick_print_selected)

        self.apply_theme(self._theme_name)
        self.left_panel.navigate_to(default_dir)
        self._rebuild_scanner_combo(announce_empty=False)

        if auto_load_scanners:
            QTimer.singleShot(0, self.refresh_scanners)
        if auto_start_hot_folder:
            QTimer.singleShot(0, self.start_hot_folder_monitor)

    def _build_scan_toolbar(self) -> QToolBar:
        bar = QToolBar("Escáner", self)
        bar.setObjectName("ScanToolbar")
        bar.setMovable(False)
        bar.setFloatable(False)

        scanner_lbl = QLabel(" Escáner: ", bar)
        scanner_lbl.setObjectName("ScanToolbarLabel")
        bar.addWidget(scanner_lbl)

        self.scanner_combo = QComboBox(bar)
        self.scanner_combo.setMinimumWidth(190)
        self.scanner_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.scanner_combo.setMinimumContentsLength(20)
        self.scanner_combo.addItem("Buscando escáneres...", None)
        self.scanner_combo.setEnabled(False)
        bar.addWidget(self.scanner_combo)

        self.manage_scanners_btn = QPushButton("", bar)
        self.manage_scanners_btn.setToolTip("Gestor de Escáneres (Agregar por IP / Editar IP)")
        self.manage_scanners_btn.clicked.connect(self.open_scanner_manager)
        bar.addWidget(self.manage_scanners_btn)

        self.refresh_scanners_btn = QPushButton("Refrescar dispositivos", bar)
        self.refresh_scanners_btn.setToolTip("Detectar nuevamente escáneres TWAIN, WIA y eSCL")
        self.refresh_scanners_btn.clicked.connect(self.refresh_scanners)
        bar.addWidget(self.refresh_scanners_btn)

        source_lbl = QLabel("  Origen: ", bar)
        source_lbl.setObjectName("ScanToolbarLabel")
        bar.addWidget(source_lbl)

        self.source_combo = QComboBox(bar)
        self.source_combo.addItem("ADF Simple", "feeder")
        self.source_combo.addItem("ADF Dúplex", "duplex")
        self.source_combo.addItem("Cama Plana", "glass")
        bar.addWidget(self.source_combo)

        dpi_lbl = QLabel("  DPI: ", bar)
        dpi_lbl.setObjectName("ScanToolbarLabel")
        bar.addWidget(dpi_lbl)

        self.dpi_combo = QComboBox(bar)
        self.dpi_combo.addItem("150", 150)
        self.dpi_combo.addItem("300", 300)
        self.dpi_combo.setCurrentIndex(1)
        bar.addWidget(self.dpi_combo)

        color_lbl = QLabel("  Color: ", bar)
        color_lbl.setObjectName("ScanToolbarLabel")
        bar.addWidget(color_lbl)

        self.color_combo = QComboBox(bar)
        self.color_combo.addItem("Color", "color")
        self.color_combo.addItem("Grises", "gray")
        self.color_combo.addItem("B/N", "bw")
        bar.addWidget(self.color_combo)

        spacer = QWidget(bar)
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(spacer)

        self.scan_btn = QPushButton("Escanear a PDF", bar)
        self.scan_btn.setObjectName("PrimaryScanButton")
        self.scan_btn.setEnabled(False)
        self.scan_btn.clicked.connect(self.start_scan)
        bar.addWidget(self.scan_btn)

        return bar

    def _build_actions_toolbar(self) -> QToolBar:
        bar = QToolBar("Acciones", self)
        bar.setObjectName("ScanToolbar")
        bar.setMovable(False)
        bar.setFloatable(False)

        self.hot_folder_btn = QPushButton("Flujos Automáticos", bar)
        self.hot_folder_btn.setToolTip("Flujos Automáticos (Hot Folder)")
        self.hot_folder_btn.clicked.connect(self.open_hot_folder_dialog)
        bar.addWidget(self.hot_folder_btn)

        self.zonal_ocr_btn = QPushButton("OCR Zonal", bar)
        self.zonal_ocr_btn.setToolTip("Plantillas OCR Zonal")
        self.zonal_ocr_btn.clicked.connect(self.open_zonal_ocr_dialog)
        bar.addWidget(self.zonal_ocr_btn)

        self.smtp_btn = QPushButton("Correo SMTP", bar)
        self.smtp_btn.setToolTip("Configurar Correo SMTP")
        self.smtp_btn.clicked.connect(self.open_smtp_config_dialog)
        bar.addWidget(self.smtp_btn)

        spacer = QWidget(bar)
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(spacer)

        self.print_btn = QPushButton("Imprimir...", bar)
        self.print_btn.setToolTip("Imprimir documento seleccionado (Ctrl+P)")
        self.print_btn.clicked.connect(self.print_selected)
        bar.addWidget(self.print_btn)

        self.quick_print_btn = QPushButton("Impresión rápida", bar)
        self.quick_print_btn.setToolTip("Enviar directo a la impresora predeterminada (Ctrl+Shift+P)")
        self.quick_print_btn.clicked.connect(self.quick_print_selected)
        bar.addWidget(self.quick_print_btn)

        self.theme_toggle_btn = QPushButton("Modo Oscuro", bar)
        self.theme_toggle_btn.setToolTip("Alternar entre Modo Claro y Modo Oscuro")
        self.theme_toggle_btn.clicked.connect(self.toggle_theme)
        bar.addWidget(self.theme_toggle_btn)

        return bar

    def _build_menu_bar(self) -> None:
        menu_bar = self.menuBar()

        archivo_menu = menu_bar.addMenu("Archivo")
        self._menu_print_action = archivo_menu.addAction("Imprimir...")
        self._menu_print_action.triggered.connect(self.print_selected)
        self._menu_quick_print_action = archivo_menu.addAction("Impresión rápida")
        self._menu_quick_print_action.triggered.connect(self.quick_print_selected)
        self._menu_email_action = archivo_menu.addAction("Enviar por correo...")
        self._menu_email_action.triggered.connect(self.email_selected)
        archivo_menu.addSeparator()
        exit_action = archivo_menu.addAction("Salir")
        exit_action.triggered.connect(self.close)

        tools_menu = menu_bar.addMenu("Herramientas")
        self._menu_hot_folder_action = tools_menu.addAction("Flujos Automáticos (Hot Folder)")
        self._menu_hot_folder_action.triggered.connect(self.open_hot_folder_dialog)
        self._menu_zonal_ocr_action = tools_menu.addAction("Plantillas OCR Zonal...")
        self._menu_zonal_ocr_action.triggered.connect(self.open_zonal_ocr_dialog)
        self._menu_smtp_action = tools_menu.addAction("Configurar Correo SMTP...")
        self._menu_smtp_action.triggered.connect(self.open_smtp_config_dialog)
        self._menu_scanners_action = tools_menu.addAction("Gestor de Escáneres...")
        self._menu_scanners_action.triggered.connect(self.open_scanner_manager)

        view_menu = menu_bar.addMenu("Ver")
        self._menu_theme_action = view_menu.addAction("Alternar Modo Claro / Oscuro")
        self._menu_theme_action.triggered.connect(self.toggle_theme)

    def _load_theme_from_config(self) -> str:
        try:
            if self._config_file.is_file():
                data = json.loads(self._config_file.read_text(encoding="utf-8"))
                theme = str(data.get("theme", "light")).strip().lower()
                if theme in ("light", "dark"):
                    return theme
        except Exception:
            pass
        return "light"

    def _save_theme_to_config(self, theme_name: str) -> None:
        try:
            self._config_file.parent.mkdir(parents=True, exist_ok=True)
            data = {}
            if self._config_file.is_file():
                try:
                    loaded = json.loads(self._config_file.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        data = loaded
                except Exception:
                    data = {}
            data["theme"] = theme_name
            tmp_cfg = self._config_file.with_suffix(".json.tmp")
            tmp_cfg.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp_cfg, self._config_file)
        except Exception:
            pass

    @property
    def current_theme(self) -> str:
        return self._theme_name

    def toggle_theme(self) -> None:
        next_theme = "dark" if self._theme_name == "light" else "light"
        self.apply_theme(next_theme)
        self._save_theme_to_config(next_theme)

    def apply_theme(self, theme_name: str) -> None:
        palette = get_palette(theme_name)
        self._theme_name = palette.name

        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(palette.qss)

        self.refresh_scanners_btn.setIcon(get_icon("fa5s.sync-alt", palette.icon))
        self.manage_scanners_btn.setIcon(get_icon("fa5s.cog", palette.icon))
        self.hot_folder_btn.setIcon(get_icon("fa5s.magic", palette.accent))
        self.zonal_ocr_btn.setIcon(get_icon("fa5s.crop-alt", palette.accent))
        self.smtp_btn.setIcon(get_icon("fa5s.envelope", palette.icon))
        self._menu_hot_folder_action.setIcon(get_icon("fa5s.magic", palette.accent))
        self._menu_zonal_ocr_action.setIcon(get_icon("fa5s.crop-alt", palette.accent))
        self._menu_smtp_action.setIcon(get_icon("fa5s.envelope", palette.icon))
        self._menu_scanners_action.setIcon(get_icon("fa5s.cog", palette.icon))
        self._menu_print_action.setIcon(get_icon("fa5s.print", palette.icon))
        self._menu_quick_print_action.setIcon(get_icon("fa5s.bolt", palette.accent))
        self._menu_email_action.setIcon(get_icon("fa5s.envelope", palette.accent))
        self.print_btn.setIcon(get_icon("fa5s.print", palette.icon))
        self.quick_print_btn.setIcon(get_icon("fa5s.bolt", palette.accent))
        self.scan_btn.setIcon(get_icon("fa5s.print", palette.on_primary))
        if palette.name == "dark":
            self.theme_toggle_btn.setText("Modo Claro")
            self.theme_toggle_btn.setIcon(get_icon("fa5s.sun", palette.icon))
        else:
            self.theme_toggle_btn.setText("Modo Oscuro")
            self.theme_toggle_btn.setIcon(get_icon("fa5s.moon", palette.icon))

        self.left_panel.apply_theme(palette)
        self.center_panel.apply_theme(palette)
        if self._active_viewer is not None:
            self._active_viewer.apply_theme(palette)
        if self._active_scanner_manager is not None:
            self._active_scanner_manager.apply_theme(palette)
        if self._active_hot_folder_dialog is not None:
            self._active_hot_folder_dialog.apply_theme(palette)
        if self._active_zonal_dialog is not None:
            self._active_zonal_dialog.apply_theme(palette)
        if self._active_smtp_dialog is not None:
            self._active_smtp_dialog.apply_theme(palette)

    def open_pdf_viewer(self, pdf_path: str) -> None:
        if not pdf_path or not os.path.isfile(pdf_path):
            QMessageBox.warning(self, "Archivo no encontrado", f"No existe el archivo:\n{pdf_path}")
            return

        dlg = VisorPdfDialog(pdf_path, palette=get_palette(self._theme_name), parent=self)
        self._active_viewer = dlg
        dlg.pdf_modified.connect(self._on_viewer_pdf_modified)
        try:
            dlg.exec()
        finally:
            self._active_viewer = None

    def print_selected(self) -> None:
        self.print_file(self.center_panel.selected_pdf, rapido=False)

    def quick_print_selected(self) -> None:
        self.print_file(self.center_panel.selected_pdf, rapido=True)

    def print_file(self, pdf_path: str | None, rapido: bool = False) -> None:
        if not pdf_path or not os.path.isfile(pdf_path):
            QMessageBox.information(
                self,
                "Sin documento seleccionado",
                "Selecciona un documento PDF del escritorio para imprimir.",
            )
            return
        imprimir_archivos(self, [Path(pdf_path)], rapido=rapido)

    def _on_viewer_pdf_modified(self, pdf_path: str) -> None:
        self.center_panel.invalidate_text_cache(pdf_path)
        self.center_panel.load_folder(
            self.center_panel.current_folder or os.path.dirname(pdf_path),
            preserve_selection=pdf_path,
        )
        self.status_bar.showMessage(f"Cambios guardados en '{os.path.basename(pdf_path)}'.")

    def delete_pdf_file(self, pdf_path: str) -> None:
        if not pdf_path or not os.path.isfile(pdf_path):
            return

        filename = os.path.basename(pdf_path)
        reply = QMessageBox.question(
            self,
            "Eliminar archivo",
            f"¿Seguro que deseas eliminar '{filename}'?\n\nSe enviará a la papelera del sistema si está disponible.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            sent_to_trash = trash_or_delete_file(pdf_path)
        except Exception as exc:
            QMessageBox.critical(
                self,
                "Error al eliminar archivo",
                f"No se pudo eliminar '{filename}':\n{exc}",
            )
            return

        self.center_panel.invalidate_text_cache(pdf_path)
        self.center_panel.refresh()
        if sent_to_trash:
            self.status_bar.showMessage(f"Archivo enviado a la papelera: {filename}")
        else:
            self.status_bar.showMessage(f"Archivo eliminado: {filename}")

    def open_scanner_manager(self) -> None:
        dlg = ScannerManagerDialog(
            palette=get_palette(self._theme_name),
            scanners_file=self._scanners_file,
            worker_path=self._worker_path,
            parent=self,
        )
        self._active_scanner_manager = dlg
        dlg.scanners_changed.connect(lambda: self._rebuild_scanner_combo(announce_empty=True))
        try:
            dlg.exec()
        finally:
            self._active_scanner_manager = None

    def open_hot_folder_dialog(self) -> None:
        dlg = HotFolderDialog(
            palette=get_palette(self._theme_name),
            config_path=str(ARCHIVO_HOT_FOLDER),
            parent=self,
        )
        self._active_hot_folder_dialog = dlg
        dlg.rules_changed.connect(self._on_hot_folder_rules_changed)
        try:
            dlg.exec()
        finally:
            self._active_hot_folder_dialog = None

    def open_zonal_ocr_dialog(self) -> None:
        self.open_zonal_ocr_for_pdf(self.center_panel.selected_pdf or "")

    def open_zonal_ocr_for_pdf(self, sample_path: str) -> None:
        resolved = sample_path if sample_path and os.path.isfile(sample_path) else None
        dlg = ZonalOcrDialog(
            palette=get_palette(self._theme_name),
            sample_path=resolved,
            templates_path=str(ARCHIVO_PLANTILLAS_ZONALES),
            parent=self,
        )
        self._active_zonal_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._active_zonal_dialog = None

    def open_smtp_config_dialog(self) -> None:
        dlg = SmtpConfigDialog(
            palette=get_palette(self._theme_name),
            config_path=str(ARCHIVO_SMTP),
            parent=self,
        )
        self._active_smtp_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._active_smtp_dialog = None

    def email_selected(self) -> None:
        pdf_path = self.center_panel.selected_pdf
        if not pdf_path or not os.path.isfile(pdf_path):
            QMessageBox.information(
                self,
                "Sin documento seleccionado",
                "Selecciona un documento PDF del escritorio para enviar por correo.",
            )
            return
        self.send_pdf_by_email(pdf_path)

    def send_pdf_by_email(self, pdf_path: str) -> None:
        if not pdf_path or not os.path.isfile(pdf_path):
            QMessageBox.warning(self, "Archivo no encontrado", f"No existe el PDF:\n{pdf_path}")
            return
        dlg = SendEmailDialog(
            attachment_paths=[pdf_path],
            palette=get_palette(self._theme_name),
            config_path=str(ARCHIVO_SMTP),
            parent=self,
        )
        dlg.exec()

    def start_hot_folder_monitor(self) -> None:
        if self._hot_folder_thread is not None and self._hot_folder_thread.isRunning():
            return
        self._hot_folder_thread = HotFolderMonitorThread(
            config_path=str(ARCHIVO_HOT_FOLDER),
            parent=self,
        )
        self._hot_folder_thread.file_processed.connect(self._on_hot_folder_file_processed)
        self._hot_folder_thread.status_changed.connect(self.status_bar.showMessage)
        self._hot_folder_thread.error_occurred.connect(self.status_bar.showMessage)
        self._hot_folder_thread.finished.connect(self._cleanup_hot_folder_thread)
        self._hot_folder_thread.start()

    def _cleanup_hot_folder_thread(self) -> None:
        if self._hot_folder_thread is not None:
            self._hot_folder_thread.deleteLater()
            self._hot_folder_thread = None

    def _on_hot_folder_rules_changed(self) -> None:
        if self._hot_folder_thread is not None and self._hot_folder_thread.isRunning():
            self._hot_folder_thread.reload_config()
        else:
            self.start_hot_folder_monitor()

    def _on_hot_folder_file_processed(self, entry: HotFolderLogEntry) -> None:
        self.status_bar.showMessage(entry.message)
        if self._active_hot_folder_dialog is not None:
            self._active_hot_folder_dialog.append_live_log(entry)

        current_folder = self.center_panel.current_folder
        if not current_folder:
            return
        cur_key = os.path.normcase(os.path.abspath(current_folder))
        src_dir = os.path.normcase(os.path.abspath(os.path.dirname(entry.source_file))) if entry.source_file else ""
        dst_dir = (
            os.path.normcase(os.path.abspath(os.path.dirname(entry.destination_file)))
            if entry.destination_file
            else ""
        )
        if cur_key in (src_dir, dst_dir):
            if entry.source_file:
                self.center_panel.invalidate_text_cache(entry.source_file)
            if entry.destination_file:
                self.center_panel.invalidate_text_cache(entry.destination_file)
            self.center_panel.refresh()

    def _rebuild_scanner_combo(self, announce_empty: bool = True) -> None:
        previous_data: ScannerDevice | None = self.scanner_combo.currentData()
        previous_id = previous_data.id.lower() if previous_data is not None else ""

        saved = load_scanners(self._scanners_file)
        combined = merge_scanners(saved, self._detected_devices)

        self.scanner_combo.clear()
        if not combined:
            self.scanner_combo.addItem("No se detectaron escáneres", None)
            self.scanner_combo.setEnabled(False)
            self.scan_btn.setEnabled(False)
            if announce_empty:
                self.status_bar.showMessage("No hay escáneres guardados ni detectados.")
            return

        selected_idx = 0
        for idx, device in enumerate(combined):
            tag = f"{device.driver} • manual" if device.manual else device.driver
            label = f"{device.name} [{tag}]"
            self.scanner_combo.addItem(label, device)
            if previous_id and device.id.lower() == previous_id:
                selected_idx = idx

        self.scanner_combo.setCurrentIndex(selected_idx)
        self.scanner_combo.setEnabled(True)
        self.scan_btn.setEnabled(True)
        if announce_empty:
            self.status_bar.showMessage(f"{len(combined)} escáner(es) disponible(s).")

    def refresh_scanners(self) -> None:
        if self._list_thread is not None and self._list_thread.isRunning():
            return

        self.refresh_scanners_btn.setEnabled(False)
        self.scan_btn.setEnabled(False)
        self.scanner_combo.setEnabled(False)
        self.scanner_combo.clear()
        self.scanner_combo.addItem("Buscando escáneres...", None)
        self.status_bar.showMessage("Detectando escáneres disponibles...")

        self._list_thread = ScannerListThread(worker_path=self._worker_path, parent=self)
        self._list_thread.devices_loaded.connect(self._on_scanners_loaded)
        self._list_thread.error_occurred.connect(self._on_scanners_error)
        self._list_thread.finished.connect(self._cleanup_list_thread)
        self._list_thread.start()

    def _cleanup_list_thread(self) -> None:
        if self._list_thread is not None:
            self._list_thread.deleteLater()
            self._list_thread = None

    def _on_scanners_loaded(self, devices: list[ScannerDevice]) -> None:
        self.refresh_scanners_btn.setEnabled(True)
        self._detected_devices = devices
        self._rebuild_scanner_combo(announce_empty=True)

    def _on_scanners_error(self, message: str) -> None:
        self.refresh_scanners_btn.setEnabled(True)
        self._detected_devices = []
        self._rebuild_scanner_combo(announce_empty=False)
        self.status_bar.showMessage(message)

    def start_scan(self) -> None:
        if self._scan_thread is not None and self._scan_thread.isRunning():
            return

        device: ScannerDevice | None = self.scanner_combo.currentData()
        if device is None:
            QMessageBox.warning(self, "Sin escáner", "Selecciona un escáner válido antes de escanear.")
            return

        target_dir = self.center_panel.current_folder
        if not target_dir or not os.path.isdir(target_dir):
            QMessageBox.warning(
                self,
                "Sin carpeta destino",
                "Selecciona una carpeta válida en el panel izquierdo.",
            )
            return

        source_mode = str(self.source_combo.currentData())
        dpi = int(self.dpi_combo.currentData())
        color_mode = str(self.color_combo.currentData())

        temp_dir = tempfile.mkdtemp(prefix="paperport_scan_")
        self._active_scan_temp_dir = temp_dir
        self._active_scan_target_dir = target_dir
        self._active_scan_dpi = dpi

        self._set_scan_busy(True)
        self.status_bar.showMessage(f"Escaneando con {device.name} ({dpi} DPI)...")

        self._scan_thread = ScanWorkerThread(
            device_id=device.id,
            source_mode=source_mode,
            dpi=dpi,
            color_mode=color_mode,
            out_dir=temp_dir,
            driver=device.driver,
            worker_path=self._worker_path,
            parent=self,
        )
        self._scan_thread.scan_finished.connect(self._on_scan_finished)
        self._scan_thread.error_occurred.connect(self._on_scan_error)
        self._scan_thread.finished.connect(self._cleanup_scan_thread)
        self._scan_thread.start()

    def _set_scan_busy(self, busy: bool) -> None:
        has_device = self.scanner_combo.currentData() is not None
        self.scanner_combo.setEnabled(not busy and has_device)
        self.manage_scanners_btn.setEnabled(not busy)
        self.refresh_scanners_btn.setEnabled(not busy)
        self.source_combo.setEnabled(not busy)
        self.dpi_combo.setEnabled(not busy)
        self.color_combo.setEnabled(not busy)
        self.scan_btn.setEnabled(not busy and has_device)
        self.scan_btn.setText("Escaneando..." if busy else "Escanear a PDF")

    def _cleanup_scan_thread(self) -> None:
        if self._scan_thread is not None:
            self._scan_thread.deleteLater()
            self._scan_thread = None

    def _build_unique_scan_pdf_path(self, target_dir: str) -> str:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        candidate = os.path.join(target_dir, f"Escaneo_{stamp}.pdf")
        suffix = 1
        while os.path.exists(candidate):
            candidate = os.path.join(target_dir, f"Escaneo_{stamp}_{suffix}.pdf")
            suffix += 1
        return candidate

    def _remove_temp_scan_artifacts(self, png_paths: list[str] | None = None) -> None:
        for png_path in png_paths or []:
            if os.path.isfile(png_path):
                try:
                    os.remove(png_path)
                except OSError:
                    pass
        if self._active_scan_temp_dir and os.path.isdir(self._active_scan_temp_dir):
            shutil.rmtree(self._active_scan_temp_dir, ignore_errors=True)
        self._active_scan_temp_dir = None

    def _on_scan_finished(self, png_files: list[str], color_mode: str) -> None:
        target_dir = self._active_scan_target_dir or self.center_panel.current_folder
        if not target_dir or not os.path.isdir(target_dir):
            self._remove_temp_scan_artifacts(png_files)
            self._set_scan_busy(False)
            QMessageBox.critical(
                self,
                "Error al crear PDF",
                "La carpeta destino dejó de estar disponible.",
            )
            self.status_bar.showMessage("Error: carpeta destino no disponible.")
            return

        output_pdf = self._build_unique_scan_pdf_path(target_dir)
        self._active_ocr_pngs = png_files
        self.scan_btn.setText("Aplicando OCR...")
        self.status_bar.showMessage(f"Aplicando OCR offline a {len(png_files)} página(s)...")

        self._ocr_thread = OcrWorker(
            pdf_path=output_pdf,
            png_paths=png_files,
            color_mode=color_mode,
            dpi=self._active_scan_dpi,
            parent=self,
        )
        self._ocr_thread.progress_updated.connect(self._on_ocr_progress)
        self._ocr_thread.ocr_finished.connect(self._on_scan_ocr_finished)
        self._ocr_thread.error_occurred.connect(self._on_scan_ocr_error)
        self._ocr_thread.finished.connect(self._cleanup_ocr_thread)
        self._ocr_thread.start()

    def _on_ocr_progress(self, _current: int, _total: int, message: str) -> None:
        self.status_bar.showMessage(message)

    def _cleanup_ocr_thread(self) -> None:
        if self._ocr_thread is not None:
            self._ocr_thread.deleteLater()
            self._ocr_thread = None

    def _on_scan_ocr_finished(self, pdf_path: str, page_count: int, block_count: int) -> None:
        pngs = self._active_ocr_pngs
        self._active_ocr_pngs = None
        self._remove_temp_scan_artifacts(pngs)
        self._set_scan_busy(False)

        target_dir = os.path.dirname(pdf_path)
        self.center_panel.invalidate_text_cache(pdf_path)
        self.center_panel.load_folder(target_dir, preserve_selection=pdf_path)
        self.status_bar.showMessage(
            f"PDF buscable guardado: {os.path.basename(pdf_path)} "
            f"({page_count} pág(s)., {block_count} bloques OCR)."
        )

    def _on_scan_ocr_error(self, message: str) -> None:
        pngs = self._active_ocr_pngs
        self._active_ocr_pngs = None
        self._remove_temp_scan_artifacts(pngs)
        self._set_scan_busy(False)
        self.status_bar.showMessage(message)
        QMessageBox.critical(self, "Error en OCR", message)

    def _start_manual_ocr(self, pdf_path: str) -> None:
        if self._ocr_thread is not None and self._ocr_thread.isRunning():
            QMessageBox.information(
                self,
                "OCR en progreso",
                "Ya hay un proceso OCR ejecutándose en segundo plano. Espera a que termine.",
            )
            return

        if not os.path.isfile(pdf_path):
            QMessageBox.warning(self, "Archivo no encontrado", f"No existe el PDF:\n{pdf_path}")
            return

        self.status_bar.showMessage(f"Iniciando OCR en '{os.path.basename(pdf_path)}'...")
        self._ocr_thread = OcrWorker(pdf_path=pdf_path, parent=self)
        self._ocr_thread.progress_updated.connect(self._on_ocr_progress)
        self._ocr_thread.ocr_finished.connect(self._on_manual_ocr_finished)
        self._ocr_thread.error_occurred.connect(self._on_manual_ocr_error)
        self._ocr_thread.finished.connect(self._cleanup_ocr_thread)
        self._ocr_thread.start()

    def _on_manual_ocr_finished(self, pdf_path: str, page_count: int, block_count: int) -> None:
        self.center_panel.invalidate_text_cache(pdf_path)
        self.center_panel.load_folder(
            self.center_panel.current_folder or os.path.dirname(pdf_path),
            preserve_selection=pdf_path,
        )
        self.status_bar.showMessage(
            f"OCR completado en '{os.path.basename(pdf_path)}' "
            f"({block_count} bloques en {page_count} pág(s).)."
        )

    def _on_manual_ocr_error(self, message: str) -> None:
        self.status_bar.showMessage(message)
        QMessageBox.warning(self, "Error en OCR", message)

    def _on_scan_error(self, message: str) -> None:
        self._remove_temp_scan_artifacts()
        self._set_scan_busy(False)
        self.status_bar.showMessage(message)
        QMessageBox.warning(self, "Error de escaneo", message)

    def _on_pdf_move_requested(self, source_pdf: str, target_folder: str) -> None:
        if not os.path.isfile(source_pdf) or not os.path.isdir(target_folder):
            return
        dest_path = os.path.join(target_folder, os.path.basename(source_pdf))
        if os.path.abspath(source_pdf) == os.path.abspath(dest_path):
            return
        if os.path.exists(dest_path):
            QMessageBox.warning(
                self,
                "Archivo existente",
                f"Ya existe '{os.path.basename(source_pdf)}' en '{target_folder}'.",
            )
            return

        try:
            shutil.move(source_pdf, dest_path)
        except OSError as exc:
            QMessageBox.critical(
                self,
                "Error al mover archivo",
                f"No se pudo mover '{os.path.basename(source_pdf)}':\n{exc}",
            )
            return

        self.center_panel.invalidate_text_cache(source_pdf)
        self.center_panel.refresh()
        self.status_bar.showMessage(
            f"Movido '{os.path.basename(source_pdf)}' a '{os.path.basename(target_folder) or target_folder}'."
        )

    def _on_pdf_stacked(self, target_pdf: str, _new_count: int) -> None:
        self.center_panel.invalidate_text_cache(target_pdf)

    def _export_pdf_office(self, pdf_path: str, export_format: str) -> None:
        if self._export_thread is not None and self._export_thread.isRunning():
            QMessageBox.information(
                self,
                "Exportación en progreso",
                "Ya hay una exportación en ejecución. Espera a que termine.",
            )
            return
        if not pdf_path or not os.path.isfile(pdf_path):
            QMessageBox.warning(self, "Archivo no encontrado", f"No existe el PDF:\n{pdf_path}")
            return

        src = Path(pdf_path)
        if export_format == "docx":
            title = "Exportar a Word (.docx)"
            default_out = str(src.with_suffix(".docx"))
            file_filter = "Documento Word (*.docx)"
        else:
            title = "Exportar a Excel (.xlsx)"
            default_out = str(src.with_suffix(".xlsx"))
            file_filter = "Libro Excel (*.xlsx)"

        chosen_path, _ = QFileDialog.getSaveFileName(self, title, default_out, file_filter)
        if not chosen_path:
            return

        self.status_bar.showMessage(f"Exportando '{src.name}' a {export_format.upper()}...")
        self._export_thread = OfficeExportWorker(
            pdf_path=pdf_path,
            output_path=chosen_path,
            export_format=export_format,
            apply_ocr_if_needed=True,
            parent=self,
        )
        self._export_thread.progress_updated.connect(self.status_bar.showMessage)
        self._export_thread.export_finished.connect(self._on_export_finished)
        self._export_thread.error_occurred.connect(self._on_export_error)
        self._export_thread.finished.connect(self._cleanup_export_thread)
        self._export_thread.start()

    def _cleanup_export_thread(self) -> None:
        if self._export_thread is not None:
            self._export_thread.deleteLater()
            self._export_thread = None

    def _on_export_finished(self, export_format: str, output_path: str, table_count: int) -> None:
        name = os.path.basename(output_path)
        if export_format == "xlsx":
            msg = (
                f"Excel guardado: {name} ({table_count} tabla(s) extraída(s))."
                if table_count > 0
                else f"Excel guardado: {name} (texto OCR exportado)."
            )
        else:
            msg = f"Word guardado: {name}."
        self.status_bar.showMessage(msg)
        QMessageBox.information(self, "Exportación completada", f"{msg}\n\nRuta:\n{output_path}")

    def _on_export_error(self, message: str) -> None:
        self.status_bar.showMessage(message)
        QMessageBox.warning(self, "Error de exportación", message)

    def _start_qr_batch_split(self, pdf_path: str) -> None:
        if self._split_thread is not None and self._split_thread.isRunning():
            QMessageBox.information(
                self,
                "División en progreso",
                "Ya hay una división de lote por QR ejecutándose. Espera a que termine.",
            )
            return
        if not pdf_path or not os.path.isfile(pdf_path):
            QMessageBox.warning(self, "Archivo no encontrado", f"No existe el PDF:\n{pdf_path}")
            return

        out_dir = os.path.dirname(pdf_path)
        self.status_bar.showMessage(f"Buscando separadores QR en '{os.path.basename(pdf_path)}'...")
        self._split_thread = BatchSplitWorker(
            pdf_path=pdf_path,
            output_dir=out_dir,
            drop_separator_pages=True,
            parent=self,
        )
        self._split_thread.progress_updated.connect(self.status_bar.showMessage)
        self._split_thread.split_finished.connect(self._on_qr_split_finished)
        self._split_thread.error_occurred.connect(self._on_qr_split_error)
        self._split_thread.finished.connect(self._cleanup_split_thread)
        self._split_thread.start()

    def _cleanup_split_thread(self) -> None:
        if self._split_thread is not None:
            self._split_thread.deleteLater()
            self._split_thread = None

    def _on_qr_split_finished(self, result: BatchSplitResult) -> None:
        if not result.qr_pages:
            msg = f"No se detectaron hojas separadoras QR en '{result.source_pdf.name}'."
            self.status_bar.showMessage(msg)
            QMessageBox.information(self, "Sin separadores QR", msg)
            return

        if not result.segments:
            msg = (
                f"Se detectaron {len(result.qr_pages)} hoja(s) QR en '{result.source_pdf.name}', "
                "pero no quedaron páginas de contenido entre ellas."
            )
            self.status_bar.showMessage(msg)
            QMessageBox.information(self, "Sin páginas de contenido", msg)
            return

        self.center_panel.refresh()
        names = "\n".join(f"• {seg.output_path.name} ({len(seg.page_numbers)} pág.)" for seg in result.segments[:10])
        if len(result.segments) > 10:
            names += f"\n... y {len(result.segments) - 10} más."
        summary = (
            f"Lote dividido en {len(result.segments)} archivo(s) "
            f"({len(result.qr_pages)} separador(es) QR detectado(s))."
        )
        self.status_bar.showMessage(summary)
        QMessageBox.information(self, "División por QR completada", f"{summary}\n\n{names}")

    def _on_qr_split_error(self, message: str) -> None:
        self.status_bar.showMessage(message)
        QMessageBox.warning(self, "Error al dividir lote por QR", message)

    def closeEvent(self, event) -> None:
        if self._hot_folder_thread is not None and self._hot_folder_thread.isRunning():
            self._hot_folder_thread.stop()
            self._hot_folder_thread.wait(5000)
        for thread in (
            self._list_thread,
            self._scan_thread,
            self._ocr_thread,
            self._export_thread,
            self._split_thread,
        ):
            if thread is not None and thread.isRunning():
                thread.quit()
                thread.wait(5000)
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("PaperDock")
    app.setStyle("Fusion")
    icono = obtener_ruta_icono()
    if icono is not None:
        app.setWindowIcon(QIcon(str(icono)))

    initial_folder = sys.argv[1] if len(sys.argv) > 1 else None
    window = MainWindow(initial_folder=initial_folder)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
