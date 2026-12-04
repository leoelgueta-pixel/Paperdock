"""Diálogo para gestionar escáneres persistentes por IP (eSCL)."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from scanner_bridge import ProbeIpResult, ScannerProbeThread
from scanners_store import (
    SCANNERS_JSON_PATH,
    StoredScanner,
    load_scanners,
    remove_scanner,
    update_scanner_ip,
    upsert_scanner,
)
from theme import ThemePalette, get_icon, get_palette


class ScannerManagerDialog(QDialog):
    """QDialog para agregar por IP, cambiar IP o eliminar escáneres guardados en scanners.json."""

    scanners_changed = Signal()

    def __init__(
        self,
        palette: ThemePalette | None = None,
        scanners_file: str = SCANNERS_JSON_PATH,
        worker_path: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette or get_palette("light")
        self._scanners_file = scanners_file
        self._worker_path = worker_path
        self._probe_thread: ScannerProbeThread | None = None
        self._pending_edit_old_id: str | None = None
        self._pending_edit_ip: str | None = None

        self.setWindowTitle("Gestor de Escáneres")
        self.setMinimumWidth(560)
        self.setMinimumHeight(420)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(12)

        # Sección a) Agregar por IP
        add_box = QGroupBox("Agregar escáner de red por IP (eSCL)", self)
        add_layout = QHBoxLayout(add_box)
        add_layout.setSpacing(8)

        self.ip_input = QLineEdit(add_box)
        self.ip_input.setPlaceholderText("Dirección IP (ej. 192.168.1.205)")
        self.ip_input.returnPressed.connect(self._on_probe_and_add)
        add_layout.addWidget(self.ip_input, 1)

        self.probe_add_btn = QPushButton("Probar y Agregar", add_box)
        self.probe_add_btn.setObjectName("PrimaryScanButton")
        self.probe_add_btn.clicked.connect(self._on_probe_and_add)
        add_layout.addWidget(self.probe_add_btn)

        layout.addWidget(add_box)

        # Sección b) Editar IP / Eliminar
        saved_box = QGroupBox("Escáneres guardados (scanners.json)", self)
        saved_layout = QVBoxLayout(saved_box)
        saved_layout.setSpacing(8)

        self.scanners_list = QListWidget(saved_box)
        self.scanners_list.currentRowChanged.connect(lambda _r: self._update_buttons())
        saved_layout.addWidget(self.scanners_list, 1)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)

        self.change_ip_btn = QPushButton("Cambiar IP", saved_box)
        self.change_ip_btn.clicked.connect(self._on_change_ip)
        actions_row.addWidget(self.change_ip_btn)

        self.delete_btn = QPushButton("Eliminar", saved_box)
        self.delete_btn.setObjectName("DangerButton")
        self.delete_btn.clicked.connect(self._on_delete_selected)
        actions_row.addWidget(self.delete_btn)

        actions_row.addStretch(1)
        saved_layout.addLayout(actions_row)
        layout.addWidget(saved_box, 1)

        footer = QHBoxLayout()
        self.status_label = QLabel("Listo", self)
        self.status_label.setObjectName("MutedText")
        footer.addWidget(self.status_label, 1)

        self.close_btn = QPushButton("Cerrar", self)
        self.close_btn.clicked.connect(self.accept)
        footer.addWidget(self.close_btn)
        layout.addLayout(footer)

        self.apply_theme(self._palette)
        self.reload_list()

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.probe_add_btn.setIcon(get_icon("fa5s.plus", palette.on_primary))
        self.change_ip_btn.setIcon(get_icon("fa5s.edit", palette.icon))
        self.delete_btn.setIcon(get_icon("fa5s.trash-alt", palette.danger))
        self.reload_list()

    def reload_list(self) -> None:
        self.scanners_list.clear()
        scanners = load_scanners(self._scanners_file)
        for scanner in scanners:
            label = f"{scanner.name}  —  {scanner.id} [{scanner.driver}]"
            item = QListWidgetItem(get_icon("fa5s.network-wired", self._palette.accent), label)
            item.setData(Qt.ItemDataRole.UserRole, scanner)
            item.setToolTip(f"ID: {scanner.id}\nIP: {scanner.ip or '-'}\nDriver: {scanner.driver}")
            self.scanners_list.addItem(item)

        if scanners:
            self.scanners_list.setCurrentRow(0)
        self._update_buttons()

    def _selected_scanner(self) -> StoredScanner | None:
        item = self.scanners_list.currentItem()
        if item is None:
            return None
        data = item.data(Qt.ItemDataRole.UserRole)
        return data if isinstance(data, StoredScanner) else None

    def _update_buttons(self) -> None:
        busy = self._probe_thread is not None and self._probe_thread.isRunning()
        has_sel = self._selected_scanner() is not None
        self.ip_input.setEnabled(not busy)
        self.probe_add_btn.setEnabled(not busy)
        self.change_ip_btn.setEnabled(not busy and has_sel)
        self.delete_btn.setEnabled(not busy and has_sel)

    def _on_probe_and_add(self) -> None:
        ip = self.ip_input.text().strip()
        if not ip:
            QMessageBox.warning(self, "IP requerida", "Ingresa una dirección IP válida.")
            return
        if self._probe_thread is not None and self._probe_thread.isRunning():
            return

        self._pending_edit_old_id = None
        self._pending_edit_ip = None
        self.status_label.setText(f"Probando servicio eSCL en {ip} (puertos 80, 8080, 443)...")

        self._probe_thread = ScannerProbeThread(ip, worker_path=self._worker_path, parent=self)
        self._probe_thread.probe_finished.connect(self._on_add_probe_finished)
        self._probe_thread.finished.connect(self._cleanup_probe_thread)
        self._update_buttons()
        self._probe_thread.start()

    def _on_add_probe_finished(self, result: ProbeIpResult) -> None:
        if not result.exito:
            self.status_label.setText(result.error)
            QMessageBox.warning(self, "No se detectó escáner", result.error)
            return

        stored = StoredScanner(
            id=result.id,
            name=result.nombre,
            driver=result.driver,
            ip=result.ip,
            manual=True,
        )
        upsert_scanner(stored, self._scanners_file)
        self.ip_input.clear()
        self.reload_list()
        self.scanners_changed.emit()
        self.status_label.setText(f"Escáner agregado: {stored.name}")

    def _on_change_ip(self) -> None:
        selected = self._selected_scanner()
        if selected is None:
            return
        if self._probe_thread is not None and self._probe_thread.isRunning():
            return

        new_ip, ok = QInputDialog.getText(
            self,
            "Cambiar IP del escáner",
            f"Nueva dirección IP para '{selected.name}':",
            text=selected.ip,
        )
        if not ok or not new_ip.strip():
            return

        clean_ip = new_ip.strip()
        if clean_ip == selected.ip.strip():
            return

        self._pending_edit_old_id = selected.id
        self._pending_edit_ip = clean_ip
        self.status_label.setText(f"Validando nueva IP {clean_ip}...")

        self._probe_thread = ScannerProbeThread(clean_ip, worker_path=self._worker_path, parent=self)
        self._probe_thread.probe_finished.connect(self._on_edit_probe_finished)
        self._probe_thread.finished.connect(self._cleanup_probe_thread)
        self._update_buttons()
        self._probe_thread.start()

    def _on_edit_probe_finished(self, result: ProbeIpResult) -> None:
        old_id = self._pending_edit_old_id
        new_ip = self._pending_edit_ip
        self._pending_edit_old_id = None
        self._pending_edit_ip = None

        if not old_id or not new_ip:
            return

        if result.exito:
            probed = StoredScanner(
                id=result.id,
                name=result.nombre,
                driver=result.driver,
                ip=result.ip,
                manual=True,
            )
            update_scanner_ip(old_id, new_ip, probed=probed, json_path=self._scanners_file)
            self.reload_list()
            self.scanners_changed.emit()
            self.status_label.setText(f"IP actualizada y verificada: {probed.name}")
            return

        reply = QMessageBox.question(
            self,
            "Escáner sin respuesta",
            f"{result.error}\n\n¿Deseas actualizar la IP a '{new_ip}' directamente en la URL guardada?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            update_scanner_ip(old_id, new_ip, probed=None, json_path=self._scanners_file)
            self.reload_list()
            self.scanners_changed.emit()
            self.status_label.setText(f"IP actualizada manualmente a {new_ip}.")
        else:
            self.status_label.setText("Cambio de IP cancelado.")

    def _on_delete_selected(self) -> None:
        selected = self._selected_scanner()
        if selected is None:
            return
        reply = QMessageBox.question(
            self,
            "Eliminar escáner guardado",
            f"¿Eliminar '{selected.name}' de la lista de escáneres guardados?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        remove_scanner(selected.id, self._scanners_file)
        self.reload_list()
        self.scanners_changed.emit()
        self.status_label.setText(f"Escáner eliminado: {selected.name}")

    def _cleanup_probe_thread(self) -> None:
        if self._probe_thread is not None:
            self._probe_thread.deleteLater()
            self._probe_thread = None
        self._update_buttons()

    def done(self, result: int) -> None:
        if self._probe_thread is not None and self._probe_thread.isRunning():
            self._probe_thread.quit()
            self._probe_thread.wait(5000)
        super().done(result)
