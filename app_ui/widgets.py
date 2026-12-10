"""Widgets de los 3 paneles de PaperPort Moderno."""

from __future__ import annotations

import ctypes
import json
import os
import shutil

from PySide6.QtCore import (
    QMimeData,
    QPoint,
    QSize,
    Qt,
    QUrl,
    Signal,
)
from PySide6.QtGui import QAction, QDrag, QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app_paths import ARCHIVO_WORKSPACES
from pdf_ops import (
    extract_pdf_text,
    get_pdf_thumbnail_info,
    stack_pdfs,
)
from theme import ThemePalette, get_icon, get_palette

PDF_MIME_TYPE = "application/x-paperport-pdf-path"
WORKSPACES_JSON_PATH = str(ARCHIVO_WORKSPACES)
INVALID_FILENAME_CHARS = set('<>:"/\\|?*')


def _pixmap_from_png(png_bytes: bytes | None) -> QPixmap:
    if not png_bytes:
        return QPixmap()
    image = QImage.fromData(png_bytes, "PNG")
    return QPixmap.fromImage(image)


def detect_connected_network_drives() -> list[tuple[str, str]]:
    """Detecta unidades de red conectadas en Windows (ej. Y:\\, Z:\\)."""
    if os.name != "nt":
        return []

    drives: list[tuple[str, str]] = []
    try:
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        drive_remote = 4
        for idx in range(26):
            if not (bitmask & (1 << idx)):
                continue
            letter = chr(ord("A") + idx)
            root = f"{letter}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) == drive_remote:
                remote_name = ""
                try:
                    buf = ctypes.create_unicode_buffer(512)
                    buf_len = ctypes.c_ulong(512)
                    res = ctypes.windll.mpr.WNetGetConnectionW(f"{letter}:", buf, ctypes.byref(buf_len))
                    if res == 0 and buf.value:
                        remote_name = buf.value
                except Exception:
                    remote_name = ""
                label = f"{root} ({remote_name})" if remote_name else f"Unidad de red ({letter}:)"
                drives.append((root, label))
    except Exception:
        return []

    return drives


def load_favorite_workspaces(json_path: str = WORKSPACES_JSON_PATH) -> list[str]:
    if not os.path.isfile(json_path):
        return []
    try:
        with open(json_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        raw_list = data.get("favorites", []) if isinstance(data, dict) else []
        favorites: list[str] = []
        seen: set[str] = set()
        for entry in raw_list:
            if not isinstance(entry, str) or not entry.strip():
                continue
            norm = os.path.normpath(entry.strip())
            key = norm.lower()
            if key not in seen:
                seen.add(key)
                favorites.append(norm)
        return favorites
    except Exception:
        return []


def save_favorite_workspaces(favorites: list[str], json_path: str = WORKSPACES_JSON_PATH) -> None:
    os.makedirs(os.path.dirname(json_path), exist_ok=True)
    tmp_path = f"{json_path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump({"favorites": favorites}, fh, indent=2, ensure_ascii=False)
    os.replace(tmp_path, json_path)


class AddWorkspaceDialog(QDialog):
    """Diálogo amigable para agregar una carpeta local o ruta UNC de red a favoritos."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Agregar carpeta o ruta de red")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        info = QLabel("Ingresa una ruta local o de red UNC (ej. \\\\SERVIDOR\\Compartido) o examina una carpeta:")
        info.setWordWrap(True)
        layout.addWidget(info)

        row = QHBoxLayout()
        self.path_edit = QLineEdit(self)
        self.path_edit.setPlaceholderText(r"C:\MisDocumentos o \\SERVIDOR\Carpeta")
        row.addWidget(self.path_edit, 1)

        browse_btn = QPushButton("Examinar...", self)
        browse_btn.clicked.connect(self._browse)
        row.addWidget(browse_btn)
        layout.addLayout(row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta")
        if chosen:
            self.path_edit.setText(os.path.normpath(chosen))

    def selected_path(self) -> str:
        return os.path.normpath(self.path_edit.text().strip()) if self.path_edit.text().strip() else ""


class DroppableFolderListWidget(QListWidget):
    """Lista de carpetas que acepta soltar miniaturas PDF para mover archivos."""

    pdf_dropped_to_folder = Signal(str, str)  # (source_pdf, target_folder)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setIconSize(QSize(16, 16))
        self.setSpacing(2)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(PDF_MIME_TYPE):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        mime = event.mimeData()
        if not mime.hasFormat(PDF_MIME_TYPE):
            event.ignore()
            return

        item = self.itemAt(event.position().toPoint())
        if item is None:
            event.ignore()
            return

        target_folder = item.data(Qt.ItemDataRole.UserRole)
        source_pdf = bytes(mime.data(PDF_MIME_TYPE)).decode("utf-8")
        if (
            target_folder
            and os.path.isdir(target_folder)
            and os.path.abspath(target_folder) != os.path.abspath(os.path.dirname(source_pdf))
        ):
            self.setCurrentItem(item)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        mime = event.mimeData()
        if not mime.hasFormat(PDF_MIME_TYPE):
            event.ignore()
            return

        item = self.itemAt(event.position().toPoint())
        if item is None:
            event.ignore()
            return

        target_folder = item.data(Qt.ItemDataRole.UserRole)
        source_pdf = bytes(mime.data(PDF_MIME_TYPE)).decode("utf-8")
        if (
            not target_folder
            or not os.path.isdir(target_folder)
            or os.path.abspath(target_folder) == os.path.abspath(os.path.dirname(source_pdf))
        ):
            event.ignore()
            return

        event.acceptProposedAction()
        self.pdf_dropped_to_folder.emit(source_pdf, target_folder)


class FolderNavigatorPanel(QWidget):
    """Panel izquierdo simplificado: Accesos Rápidos/Red + Subcarpetas directas."""

    folder_selected = Signal(str)
    pdf_move_requested = Signal(str, str)  # (source_pdf, target_folder)
    status_message = Signal(str)

    def __init__(
        self,
        initial_path: str | None = None,
        workspaces_file: str = WORKSPACES_JSON_PATH,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setMinimumWidth(210)
        self.current_folder: str | None = None
        self._workspaces_file = workspaces_file
        self._favorites: list[str] = load_favorite_workspaces(self._workspaces_file)
        self._palette = get_palette("light")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        title = QLabel("Espacios de Trabajo", self)
        title.setObjectName("PanelTitle")
        layout.addWidget(title)

        # Sección superior: Accesos Rápidos y Red
        quick_lbl = QLabel("Accesos Rápidos y Red", self)
        quick_lbl.setObjectName("SectionTitle")
        layout.addWidget(quick_lbl)

        self.quick_list = DroppableFolderListWidget(self)
        self.quick_list.setMinimumHeight(170)
        self.quick_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.quick_list.customContextMenuRequested.connect(self._on_quick_context_menu)
        self.quick_list.itemClicked.connect(self._on_list_item_clicked)
        self.quick_list.pdf_dropped_to_folder.connect(self.pdf_move_requested.emit)
        layout.addWidget(self.quick_list, 2)

        quick_actions = QHBoxLayout()
        quick_actions.setSpacing(6)

        self.add_workspace_btn = QPushButton("+ Agregar carpeta/red", self)
        self.add_workspace_btn.setToolTip("Guardar carpeta local o ruta de red UNC en favoritos")
        self.add_workspace_btn.clicked.connect(self.prompt_add_workspace)
        quick_actions.addWidget(self.add_workspace_btn, 1)

        self.new_subfolder_btn = QPushButton("+ Nueva subcarpeta", self)
        self.new_subfolder_btn.setToolTip("Crear una subcarpeta dentro de la carpeta actual")
        self.new_subfolder_btn.clicked.connect(self.prompt_new_subfolder)
        quick_actions.addWidget(self.new_subfolder_btn, 1)

        layout.addLayout(quick_actions)

        # Sección inferior: Subcarpetas directas
        sub_header = QHBoxLayout()
        sub_header.setSpacing(6)

        sub_lbl = QLabel("Subcarpetas", self)
        sub_lbl.setObjectName("SectionTitle")
        sub_header.addWidget(sub_lbl, 1)

        self.up_btn = QPushButton("Subir nivel", self)
        self.up_btn.setToolTip("Ir a la carpeta superior")
        self.up_btn.clicked.connect(self.go_up_level)
        sub_header.addWidget(self.up_btn)
        layout.addLayout(sub_header)

        self.current_path_label = QLabel("", self)
        self.current_path_label.setObjectName("MutedText")
        self.current_path_label.setWordWrap(False)
        layout.addWidget(self.current_path_label)

        self.subfolders_list = DroppableFolderListWidget(self)
        self.subfolders_list.itemClicked.connect(self._on_list_item_clicked)
        self.subfolders_list.pdf_dropped_to_folder.connect(self.pdf_move_requested.emit)
        layout.addWidget(self.subfolders_list, 3)

        self._populate_quick_access()
        self.apply_theme(self._palette)

        if initial_path and os.path.isdir(initial_path):
            self.navigate_to(initial_path)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.add_workspace_btn.setIcon(get_icon("fa5s.folder-plus", palette.icon))
        self.new_subfolder_btn.setIcon(get_icon("fa5s.folder", palette.icon))
        self.up_btn.setIcon(get_icon("fa5s.level-up-alt", palette.icon))
        self._populate_quick_access()
        self._populate_subfolders()

    def _populate_quick_access(self) -> None:
        self.quick_list.clear()
        added_keys: set[str] = set()

        def _add_entry(path: str, label: str, icon_name: str, is_favorite: bool = False) -> None:
            norm = os.path.normpath(path)
            key = norm.lower()
            if key in added_keys:
                return
            added_keys.add(key)
            item = QListWidgetItem(get_icon(icon_name, self._palette.accent if is_favorite else self._palette.icon), label)
            item.setData(Qt.ItemDataRole.UserRole, norm)
            item.setData(Qt.ItemDataRole.UserRole + 1, is_favorite)
            item.setToolTip(norm)
            self.quick_list.addItem(item)

        user_folders = [
            (os.path.expanduser("~/Documents"), "Documentos", "fa5s.file-alt"),
            (os.path.expanduser("~/Desktop"), "Escritorio", "fa5s.desktop"),
            (os.path.expanduser("~/Downloads"), "Descargas", "fa5s.download"),
        ]
        for path, label, icon_name in user_folders:
            if os.path.isdir(path):
                _add_entry(path, label, icon_name, is_favorite=False)

        for drive_root, label in detect_connected_network_drives():
            _add_entry(drive_root, label, "fa5s.network-wired", is_favorite=False)

        for fav_path in self._favorites:
            icon_name = "fa5s.network-wired" if fav_path.startswith("\\\\") else "fa5s.folder"
            label = os.path.basename(fav_path.rstrip("\\/")) or fav_path
            _add_entry(fav_path, label, icon_name, is_favorite=True)

        self._highlight_quick_selection()

    def _highlight_quick_selection(self) -> None:
        if not self.current_folder:
            return
        cur_key = os.path.normpath(self.current_folder).lower()
        for row in range(self.quick_list.count()):
            item = self.quick_list.item(row)
            item_path = str(item.data(Qt.ItemDataRole.UserRole) or "").lower()
            if item_path == cur_key:
                self.quick_list.setCurrentRow(row)
                return
        self.quick_list.clearSelection()

    def _populate_subfolders(self) -> None:
        self.subfolders_list.clear()
        if not self.current_folder or not os.path.isdir(self.current_folder):
            self.up_btn.setEnabled(False)
            return

        self.up_btn.setEnabled(self._can_go_up(self.current_folder))
        try:
            subdirs = sorted(
                (
                    entry
                    for entry in os.scandir(self.current_folder)
                    if entry.is_dir() and not entry.name.startswith(".") and not entry.name.startswith("$")
                ),
                key=lambda e: e.name.lower(),
            )
        except OSError:
            subdirs = []

        for entry in subdirs:
            item = QListWidgetItem(get_icon("fa5s.folder", self._palette.icon_muted), entry.name)
            item.setData(Qt.ItemDataRole.UserRole, os.path.normpath(entry.path))
            item.setToolTip(entry.path)
            self.subfolders_list.addItem(item)

    def _can_go_up(self, folder_path: str) -> bool:
        norm = os.path.normpath(folder_path)
        parent = os.path.dirname(norm)
        if not parent or parent == norm:
            return False
        if norm.startswith("\\\\") and parent.count("\\") <= 3:
            # Evitar subir por encima de \\SERVIDOR\Compartido
            return False
        return os.path.isdir(parent)

    def go_up_level(self) -> None:
        if not self.current_folder or not self._can_go_up(self.current_folder):
            return
        parent = os.path.dirname(os.path.normpath(self.current_folder))
        if os.path.isdir(parent):
            self.navigate_to(parent)

    def navigate_to(self, path: str) -> None:
        normalized = os.path.normpath(path.strip())
        if not normalized or not os.path.isdir(normalized):
            QMessageBox.warning(
                self,
                "Ruta no accesible",
                f"No se pudo acceder a la carpeta:\n{path}",
            )
            return

        self.current_folder = normalized
        metrics = self.current_path_label.fontMetrics()
        self.current_path_label.setText(
            metrics.elidedText(normalized, Qt.TextElideMode.ElideMiddle, max(self.width() - 28, 180))
        )
        self.current_path_label.setToolTip(normalized)
        self._highlight_quick_selection()
        self._populate_subfolders()
        self.folder_selected.emit(normalized)

    def add_favorite_workspace(self, path: str) -> bool:
        norm = os.path.normpath(path.strip())
        if not norm or not os.path.isdir(norm):
            return False
        if norm.lower() not in {f.lower() for f in self._favorites}:
            self._favorites.append(norm)
            save_favorite_workspaces(self._favorites, self._workspaces_file)
            self._populate_quick_access()
        self.navigate_to(norm)
        return True

    def remove_favorite_workspace(self, path: str) -> None:
        key = os.path.normpath(path).lower()
        updated = [f for f in self._favorites if f.lower() != key]
        if len(updated) != len(self._favorites):
            self._favorites = updated
            save_favorite_workspaces(self._favorites, self._workspaces_file)
            self._populate_quick_access()

    def create_subfolder(self, name: str) -> str:
        if not self.current_folder or not os.path.isdir(self.current_folder):
            raise RuntimeError("No hay una carpeta activa seleccionada.")
        clean = name.strip()
        if not clean or any(ch in INVALID_FILENAME_CHARS for ch in clean):
            raise ValueError("Nombre de subcarpeta inválido.")
        target = os.path.join(self.current_folder, clean)
        os.makedirs(target, exist_ok=False)
        self._populate_subfolders()
        return target

    def prompt_add_workspace(self) -> None:
        dlg = AddWorkspaceDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = dlg.selected_path()
        if not chosen or not os.path.isdir(chosen):
            QMessageBox.warning(
                self,
                "Carpeta inválida",
                f"La carpeta o ruta de red no existe o no es accesible:\n{chosen or '(vacía)'}",
            )
            return
        self.add_favorite_workspace(chosen)
        self.status_message.emit(f"Acceso rápido agregado: {chosen}")

    def prompt_new_subfolder(self) -> None:
        if not self.current_folder or not os.path.isdir(self.current_folder):
            QMessageBox.warning(self, "Sin carpeta activa", "Selecciona una carpeta primero.")
            return
        name, ok = QInputDialog.getText(self, "Nueva subcarpeta", "Nombre de la subcarpeta:")
        if not ok or not name.strip():
            return
        try:
            created = self.create_subfolder(name)
        except FileExistsError:
            QMessageBox.warning(self, "Ya existe", f"La subcarpeta '{name.strip()}' ya existe.")
            return
        except Exception as exc:
            QMessageBox.warning(self, "Error", f"No se pudo crear la subcarpeta:\n{exc}")
            return
        self.status_message.emit(f"Subcarpeta creada: {os.path.basename(created)}")

    def _on_list_item_clicked(self, item: QListWidgetItem) -> None:
        target = item.data(Qt.ItemDataRole.UserRole)
        if target and os.path.isdir(target):
            self.navigate_to(target)

    def _on_quick_context_menu(self, pos: QPoint) -> None:
        item = self.quick_list.itemAt(pos)
        if item is None or not item.data(Qt.ItemDataRole.UserRole + 1):
            return
        menu = QMenu(self)
        remove_act = menu.addAction(get_icon("fa5s.trash-alt", self._palette.danger), "Quitar de favoritos")
        if menu.exec(self.quick_list.viewport().mapToGlobal(pos)) == remove_act:
            self.remove_favorite_workspace(str(item.data(Qt.ItemDataRole.UserRole)))


class RenameLineEdit(QLineEdit):
    """QLineEdit inline que cancela al presionar Escape."""

    cancelled = Signal()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class PdfCardWidget(QFrame):
    """Tarjeta individual de un PDF con Drag & Drop y renombrado rápido F2."""

    clicked = Signal(str)
    double_clicked = Signal(str)
    stack_dropped = Signal(str, str)  # (source_pdf, target_pdf)
    open_requested = Signal(str)
    print_requested = Signal(str)
    quick_print_requested = Signal(str)
    ocr_requested = Signal(str)
    zonal_ocr_requested = Signal(str)
    export_docx_requested = Signal(str)
    export_xlsx_requested = Signal(str)
    split_qr_requested = Signal(str)
    email_requested = Signal(str)
    delete_requested = Signal(str)
    renamed = Signal(str, str)        # (old_path, new_path)

    def __init__(self, pdf_path: str, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pdf_path = pdf_path
        self._palette = palette
        self._drag_start_pos: QPoint | None = None
        self._selected = False
        self._drop_hover = False
        self._renaming = False

        self.setObjectName("PdfCard")
        self.setFixedSize(176, 256)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.thumb_label = QLabel()
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setFixedSize(158, 184)
        self.thumb_label.setObjectName("PdfCardThumb")
        layout.addWidget(self.thumb_label)

        info = get_pdf_thumbnail_info(pdf_path, max_width=154, max_height=180)
        pixmap = _pixmap_from_png(info.png_bytes)
        if not pixmap.isNull():
            self.thumb_label.setPixmap(pixmap)
        else:
            self.thumb_label.setText("Sin vista previa")

        self.name_label = QLabel()
        self.name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name_label.setWordWrap(False)
        layout.addWidget(self.name_label)

        self.rename_edit = RenameLineEdit(self)
        self.rename_edit.hide()
        self.rename_edit.returnPressed.connect(self._commit_inline_rename)
        self.rename_edit.editingFinished.connect(self._commit_inline_rename)
        self.rename_edit.cancelled.connect(self._cancel_inline_rename)
        layout.addWidget(self.rename_edit)

        page_text = f"{info.page_count} pág." if info.page_count == 1 else f"{info.page_count} págs."
        self.badge_label = QLabel(page_text)
        self.badge_label.setObjectName("PageBadge")
        self.badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.badge_label)

        self._page_count = info.page_count
        self._refresh_name_display()
        self._update_style()

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._update_style()

    def _refresh_name_display(self) -> None:
        filename = os.path.basename(self.pdf_path)
        self.name_label.setToolTip(f"{self.pdf_path}\n{self._page_count} página(s)")
        metrics = self.name_label.fontMetrics()
        self.name_label.setText(metrics.elidedText(filename, Qt.TextElideMode.ElideMiddle, 156))

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._update_style()

    def _update_style(self) -> None:
        self.setProperty("selected", self._selected)
        self.setProperty("dropHover", self._drop_hover)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def start_inline_rename(self) -> None:
        if self._renaming:
            return
        self._renaming = True
        stem = os.path.splitext(os.path.basename(self.pdf_path))[0]
        self.name_label.hide()
        self.rename_edit.setText(stem)
        self.rename_edit.show()
        self.rename_edit.setFocus()
        self.rename_edit.selectAll()

    def _cancel_inline_rename(self) -> None:
        if not self._renaming:
            return
        self._renaming = False
        self.rename_edit.hide()
        self.name_label.show()
        self.setFocus()

    def _commit_inline_rename(self) -> None:
        if not self._renaming:
            return
        self._renaming = False
        raw_name = self.rename_edit.text().strip()
        self.rename_edit.hide()
        self.name_label.show()

        if not raw_name:
            return

        new_filename = raw_name if raw_name.lower().endswith(".pdf") else f"{raw_name}.pdf"
        if any(ch in INVALID_FILENAME_CHARS for ch in new_filename):
            QMessageBox.warning(
                self,
                "Nombre inválido",
                "El nombre del archivo contiene caracteres no permitidos.",
            )
            return

        old_path = self.pdf_path
        new_path = os.path.join(os.path.dirname(old_path), new_filename)
        if os.path.abspath(new_path) == os.path.abspath(old_path):
            return

        if os.path.exists(new_path):
            QMessageBox.warning(
                self,
                "Archivo existente",
                f"Ya existe un archivo llamado '{new_filename}' en esta carpeta.",
            )
            return

        try:
            os.rename(old_path, new_path)
        except OSError as exc:
            QMessageBox.critical(
                self,
                "Error al renombrar",
                f"No se pudo renombrar el archivo:\n{exc}",
            )
            return

        self.pdf_path = new_path
        self._refresh_name_display()
        self.renamed.emit(old_path, new_path)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_F2 and not self._renaming:
            self.start_inline_rename()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint()
            self.clicked.emit(self.pdf_path)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._renaming:
            self.double_clicked.emit(self.pdf_path)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        open_action = menu.addAction(
            get_icon("fa5s.eye", self._palette.icon),
            "Abrir / Editar páginas",
        )
        print_action = menu.addAction(
            get_icon("fa5s.print", self._palette.icon),
            "Imprimir... (Ctrl+P)",
        )
        quick_print_action = menu.addAction(
            get_icon("fa5s.bolt", self._palette.accent),
            "Impresión rápida (Ctrl+Shift+P)",
        )
        rename_action = menu.addAction(get_icon("fa5s.edit", self._palette.icon), "Renombrar (F2)")
        ocr_action = menu.addAction(
            get_icon("fa5s.magic", self._palette.accent),
            "Aplicar OCR (Hacer PDF buscable)",
        )
        zonal_ocr_action = menu.addAction(
            get_icon("fa5s.crop-alt", self._palette.accent),
            "Extraer dato (OCR Zonal)",
        )
        export_docx_action = menu.addAction(
            get_icon("fa5s.file-word", self._palette.accent),
            "Exportar a Word (.docx)",
        )
        export_xlsx_action = menu.addAction(
            get_icon("fa5s.file-excel", self._palette.accent),
            "Exportar a Excel (.xlsx)",
        )
        split_qr_action = menu.addAction(
            get_icon("fa5s.qrcode", self._palette.icon),
            "Dividir lote por QR",
        )
        email_action = menu.addAction(
            get_icon("fa5s.envelope", self._palette.accent),
            "Enviar por correo...",
        )
        menu.addSeparator()
        delete_action = menu.addAction(
            get_icon("fa5s.trash-alt", self._palette.danger),
            "Eliminar archivo",
        )
        chosen = menu.exec(event.globalPos())
        if chosen == open_action:
            self.open_requested.emit(self.pdf_path)
        elif chosen == print_action:
            self.print_requested.emit(self.pdf_path)
        elif chosen == quick_print_action:
            self.quick_print_requested.emit(self.pdf_path)
        elif chosen == rename_action:
            self.start_inline_rename()
        elif chosen == ocr_action:
            self.ocr_requested.emit(self.pdf_path)
        elif chosen == zonal_ocr_action:
            self.zonal_ocr_requested.emit(self.pdf_path)
        elif chosen == export_docx_action:
            self.export_docx_requested.emit(self.pdf_path)
        elif chosen == export_xlsx_action:
            self.export_xlsx_requested.emit(self.pdf_path)
        elif chosen == split_qr_action:
            self.split_qr_requested.emit(self.pdf_path)
        elif chosen == email_action:
            self.email_requested.emit(self.pdf_path)
        elif chosen == delete_action:
            self.delete_requested.emit(self.pdf_path)

    def mouseMoveEvent(self, event) -> None:
        if self._renaming or not (event.buttons() & Qt.MouseButton.LeftButton) or self._drag_start_pos is None:
            return
        if (event.position().toPoint() - self._drag_start_pos).manhattanLength() < QApplication.startDragDistance():
            return

        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(PDF_MIME_TYPE, self.pdf_path.encode("utf-8"))
        mime.setUrls([QUrl.fromLocalFile(self.pdf_path)])
        drag.setMimeData(mime)

        pixmap = self.thumb_label.pixmap()
        if not pixmap.isNull():
            drag.setPixmap(pixmap.scaled(96, 120, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        drag.exec(Qt.DropAction.MoveAction)

    def dragEnterEvent(self, event) -> None:
        if self._can_accept_drop(event.mimeData()):
            self._drop_hover = True
            self._update_style()
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if self._can_accept_drop(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._drop_hover = False
        self._update_style()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self._drop_hover = False
        self._update_style()
        mime = event.mimeData()
        if not self._can_accept_drop(mime):
            event.ignore()
            return

        source_path = bytes(mime.data(PDF_MIME_TYPE)).decode("utf-8")
        event.acceptProposedAction()
        self.stack_dropped.emit(source_path, self.pdf_path)

    def _can_accept_drop(self, mime: QMimeData) -> bool:
        if not mime.hasFormat(PDF_MIME_TYPE):
            return False
        source_path = bytes(mime.data(PDF_MIME_TYPE)).decode("utf-8")
        return os.path.abspath(source_path) != os.path.abspath(self.pdf_path)


class DesktopPanel(QWidget):
    """Panel central: escritorio de miniaturas PDF, búsqueda y apilamiento Drag & Drop."""

    pdf_selected = Signal(str)
    pdf_open_requested = Signal(str)
    print_requested = Signal(str)
    quick_print_requested = Signal(str)
    pdf_stacked = Signal(str, int)    # (target_pdf, new_page_count)
    pdf_renamed = Signal(str, str)    # (old_path, new_path)
    ocr_requested = Signal(str)
    zonal_ocr_requested = Signal(str)
    export_docx_requested = Signal(str)
    export_xlsx_requested = Signal(str)
    split_qr_requested = Signal(str)
    email_requested = Signal(str)
    delete_requested = Signal(str)
    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.current_folder: str | None = None
        self.selected_pdf: str | None = None
        self._cards: dict[str, PdfCardWidget] = {}
        self._visible_cards: list[PdfCardWidget] = []
        self._text_cache: dict[str, tuple[int, int, str]] = {}
        self._palette = get_palette("light")
        self._search_icon_action: QAction | None = None

        self.setAcceptDrops(True)
        self.setMinimumWidth(340)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        header = QHBoxLayout()
        self.title_label = QLabel("Escritorio de Documentos")
        self.title_label.setObjectName("PanelTitle")
        header.addWidget(self.title_label, 1)

        self.hint_label = QLabel("Arrastra para apilar o mover a carpeta • F2 renombra")
        self.hint_label.setObjectName("MutedText")
        header.addWidget(self.hint_label)

        self.refresh_btn = QPushButton("Refrescar")
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        layout.addLayout(header)

        search_row = QHBoxLayout()
        self.search_input = QLineEdit(self)
        self.search_input.setPlaceholderText("Buscar texto dentro de los PDFs...")
        self.search_input.setClearButtonEnabled(True)
        self._search_icon_action = self.search_input.addAction(
            get_icon("fa5s.search", self._palette.icon_muted),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.search_input.textChanged.connect(self._apply_search_filter)
        search_row.addWidget(self.search_input, 1)
        layout.addLayout(search_row)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)

        self.grid_host = QWidget()
        self.grid_layout = QGridLayout(self.grid_host)
        self.grid_layout.setContentsMargins(4, 4, 4, 4)
        self.grid_layout.setSpacing(12)
        self.grid_layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        self.scroll.setWidget(self.grid_host)
        layout.addWidget(self.scroll, 1)

        self.empty_label = QLabel("Selecciona un espacio de trabajo con archivos PDF.")
        self.empty_label.setObjectName("MutedText")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty_label)

        self._f2_shortcut = QShortcut(QKeySequence(Qt.Key.Key_F2), self)
        self._f2_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._f2_shortcut.activated.connect(self.rename_selected_card)

        self.apply_theme(self._palette)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.refresh_btn.setIcon(get_icon("fa5s.sync-alt", palette.icon))
        if self._search_icon_action is not None:
            self._search_icon_action.setIcon(get_icon("fa5s.search", palette.icon_muted))
        for card in self._cards.values():
            card.apply_theme(palette)

    def rename_selected_card(self) -> None:
        if not self.selected_pdf:
            return
        card = self._cards.get(os.path.abspath(self.selected_pdf))
        if card is not None and card.isVisible():
            card.start_inline_rename()

    def invalidate_text_cache(self, pdf_path: str | None = None) -> None:
        if pdf_path is None:
            self._text_cache.clear()
        else:
            self._text_cache.pop(os.path.abspath(pdf_path), None)

    def load_folder(self, folder_path: str, preserve_selection: str | None = None) -> None:
        self.current_folder = folder_path
        target_selection = preserve_selection or self.selected_pdf
        self._clear_cards()

        if not folder_path or not os.path.isdir(folder_path):
            self.title_label.setText("Escritorio de Documentos")
            self.empty_label.setText("Carpeta no válida o inaccesible.")
            self.empty_label.show()
            return

        try:
            entries = sorted(
                (
                    os.path.join(folder_path, name)
                    for name in os.listdir(folder_path)
                    if name.lower().endswith(".pdf") and not name.startswith(".")
                ),
                key=lambda p: os.path.basename(p).lower(),
            )
        except OSError as exc:
            self.empty_label.setText(f"No se pudo listar la carpeta: {exc}")
            self.empty_label.show()
            return

        if not entries:
            self.title_label.setText(f"Escritorio — {os.path.basename(folder_path) or folder_path} (0 PDFs)")
            self.empty_label.setText("No hay archivos PDF en esta carpeta.")
            self.empty_label.show()
            self.selected_pdf = None
            self.pdf_selected.emit("")
            return

        for pdf_path in entries:
            card = PdfCardWidget(pdf_path, self._palette, self.grid_host)
            card.clicked.connect(self._on_card_clicked)
            card.double_clicked.connect(self.pdf_open_requested.emit)
            card.open_requested.connect(self.pdf_open_requested.emit)
            card.print_requested.connect(self.print_requested.emit)
            card.quick_print_requested.connect(self.quick_print_requested.emit)
            card.stack_dropped.connect(self._on_stack_dropped)
            card.ocr_requested.connect(self.ocr_requested.emit)
            card.zonal_ocr_requested.connect(self.zonal_ocr_requested.emit)
            card.export_docx_requested.connect(self.export_docx_requested.emit)
            card.export_xlsx_requested.connect(self.export_xlsx_requested.emit)
            card.split_qr_requested.connect(self.split_qr_requested.emit)
            card.email_requested.connect(self.email_requested.emit)
            card.delete_requested.connect(self.delete_requested.emit)
            card.renamed.connect(self._on_card_renamed)
            self._cards[os.path.abspath(pdf_path)] = card

        self._apply_search_filter(target_selection=target_selection)

    def _get_pdf_search_text(self, pdf_path: str) -> str:
        abs_path = os.path.abspath(pdf_path)
        try:
            stat = os.stat(pdf_path)
            sig = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            return ""

        cached = self._text_cache.get(abs_path)
        if cached and cached[0] == sig[0] and cached[1] == sig[1]:
            return cached[2]

        try:
            text = extract_pdf_text(pdf_path).lower()
        except Exception:
            text = ""
        self._text_cache[abs_path] = (sig[0], sig[1], text)
        return text

    def _apply_search_filter(
        self,
        _text: str | None = None,
        target_selection: str | None = None,
    ) -> None:
        if not self._cards:
            return

        raw_query = self.search_input.text().strip()
        query = raw_query.lower()

        while self.grid_layout.count():
            self.grid_layout.takeAt(0)

        matching: list[PdfCardWidget] = []
        for card in self._cards.values():
            if not query or query in self._get_pdf_search_text(card.pdf_path):
                card.show()
                matching.append(card)
            else:
                card.hide()

        self._visible_cards = matching
        folder_name = os.path.basename(self.current_folder or "") or (self.current_folder or "")
        if query:
            self.title_label.setText(f"Escritorio — {folder_name} ({len(matching)}/{len(self._cards)} PDFs)")
        else:
            self.title_label.setText(f"Escritorio — {folder_name} ({len(self._cards)} PDFs)")

        if not matching:
            self.empty_label.setText(f"Ningún PDF contiene '{raw_query}'.")
            self.empty_label.show()
            return

        self.empty_label.hide()
        cols = self._calculate_columns()
        for idx, card in enumerate(matching):
            row, col = divmod(idx, cols)
            self.grid_layout.addWidget(card, row, col)

        selection = target_selection or self.selected_pdf
        visible_paths = {os.path.abspath(c.pdf_path) for c in matching}
        if selection and os.path.abspath(selection) in visible_paths:
            self._select_card(selection, emit_signal=target_selection is not None)
        else:
            self._select_card(matching[0].pdf_path, emit_signal=True)

    def refresh(self) -> None:
        if self.current_folder:
            self.load_folder(self.current_folder, preserve_selection=self.selected_pdf)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._visible_cards:
            self._relayout_cards()

    def dragEnterEvent(self, event) -> None:
        mime = event.mimeData()
        if mime.hasUrls() and not mime.hasFormat(PDF_MIME_TYPE) and self.current_folder:
            if any(u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf") for u in mime.urls()):
                event.acceptProposedAction()
                return
        event.ignore()

    def dropEvent(self, event) -> None:
        if not self.current_folder:
            event.ignore()
            return
        copied = 0
        for url in event.mimeData().urls():
            if not url.isLocalFile():
                continue
            src = url.toLocalFile()
            if not src.lower().endswith(".pdf") or not os.path.isfile(src):
                continue
            dest = os.path.join(self.current_folder, os.path.basename(src))
            if os.path.abspath(src) == os.path.abspath(dest):
                continue
            shutil.copy2(src, dest)
            copied += 1
        if copied:
            event.acceptProposedAction()
            self.status_message.emit(f"Se copiaron {copied} PDF(s) a {self.current_folder}.")
            self.refresh()
        else:
            event.ignore()

    def _calculate_columns(self) -> int:
        avail = max(self.scroll.viewport().width(), 190)
        return max(1, avail // 190)

    def _relayout_cards(self) -> None:
        cols = self._calculate_columns()
        while self.grid_layout.count():
            self.grid_layout.takeAt(0)
        for idx, card in enumerate(self._visible_cards):
            row, col = divmod(idx, cols)
            self.grid_layout.addWidget(card, row, col)

    def _clear_cards(self) -> None:
        while self.grid_layout.count():
            item = self.grid_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._cards.clear()
        self._visible_cards.clear()

    def _select_card(self, pdf_path: str, emit_signal: bool) -> None:
        abs_target = os.path.abspath(pdf_path)
        self.selected_pdf = pdf_path
        for abs_path, card in self._cards.items():
            card.set_selected(abs_path == abs_target)
        if emit_signal:
            self.pdf_selected.emit(pdf_path)

    def _on_card_clicked(self, pdf_path: str) -> None:
        self._select_card(pdf_path, emit_signal=True)

    def _on_card_renamed(self, old_path: str, new_path: str) -> None:
        old_abs = os.path.abspath(old_path)
        new_abs = os.path.abspath(new_path)

        card = self._cards.pop(old_abs, None)
        if card is not None:
            self._cards[new_abs] = card

        cached = self._text_cache.pop(old_abs, None)
        if cached is not None:
            self._text_cache[new_abs] = cached

        if self.selected_pdf and os.path.abspath(self.selected_pdf) == old_abs:
            self.selected_pdf = new_path

        self.pdf_renamed.emit(old_path, new_path)
        self.status_message.emit(f"Renombrado a '{os.path.basename(new_path)}'.")

    def _on_stack_dropped(self, source_pdf: str, target_pdf: str) -> None:
        try:
            new_count = stack_pdfs(target_pdf, source_pdf)
        except Exception as exc:
            QMessageBox.critical(
                self,
                "Error al apilar PDFs",
                f"No se pudo apilar '{os.path.basename(source_pdf)}' sobre '{os.path.basename(target_pdf)}':\n{exc}",
            )
            return

        self.invalidate_text_cache(source_pdf)
        self.invalidate_text_cache(target_pdf)
        self.selected_pdf = target_pdf
        self.load_folder(self.current_folder or os.path.dirname(target_pdf), preserve_selection=target_pdf)
        self.pdf_stacked.emit(target_pdf, new_count)
        self.status_message.emit(
            f"Apilado: '{os.path.basename(source_pdf)}' dentro de '{os.path.basename(target_pdf)}' ({new_count} págs.)."
        )
