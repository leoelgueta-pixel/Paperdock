"""Diálogo de configuración de Carpetas Vigiladas (Hot Folder) y Flujos Automáticos."""

from __future__ import annotations

import os
import re
import uuid

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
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
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from hot_folder import (
    DEFAULT_TEMPLATE,
    HOT_FOLDER_JSON_PATH,
    HotFolderConfig,
    HotFolderLogEntry,
    HotFolderRule,
    default_fallback_destination,
    load_hot_folder_config,
    save_hot_folder_config,
)
from theme import ThemePalette, get_icon, get_palette
from zonal_ocr import ZONAL_TEMPLATES_JSON_PATH, load_zonal_templates


class HotFolderRuleEditorDialog(QDialog):
    """Subdiálogo para crear o editar una regla de flujo automático."""

    def __init__(
        self,
        rule: HotFolderRule | None = None,
        palette: ThemePalette | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._rule_id = rule.id if rule is not None else uuid.uuid4().hex[:10]
        self._palette = palette or get_palette("light")

        self.setWindowTitle("Editar regla Hot Folder" if rule is not None else "Nueva regla Hot Folder")
        self.setMinimumWidth(560)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self.name_input = QLineEdit(self)
        self.name_input.setPlaceholderText("Ej. Facturas Proveedores")
        if rule is not None:
            self.name_input.setText(rule.name)
        form.addRow("Nombre de regla:", self.name_input)

        watch_row = QHBoxLayout()
        watch_row.setSpacing(6)
        self.watch_input = QLineEdit(self)
        self.watch_input.setPlaceholderText("Carpeta local o de red (ej. C:\\Escaneos o \\\\SERVIDOR\\Scans)")
        if rule is not None:
            self.watch_input.setText(rule.watch_folder)
        watch_row.addWidget(self.watch_input, 1)
        self.watch_browse_btn = QPushButton("Examinar...", self)
        self.watch_browse_btn.clicked.connect(self._browse_watch_folder)
        watch_row.addWidget(self.watch_browse_btn)
        form.addRow("Carpeta vigilada (origen):", watch_row)

        pattern_box = QVBoxLayout()
        pattern_box.setSpacing(4)
        self.pattern_input = QLineEdit(self)
        self.pattern_input.setPlaceholderText("Palabra clave o RegEx en OCR (vacío = coincide todo)")
        if rule is not None:
            self.pattern_input.setText(rule.pattern)
        pattern_box.addWidget(self.pattern_input)

        self.regex_check = QCheckBox("Evaluar como expresión regular (RegEx)", self)
        self.regex_check.setChecked(rule.is_regex if rule is not None else False)
        pattern_box.addWidget(self.regex_check)
        form.addRow("Texto / Patrón OCR:", pattern_box)

        self.prefix_input = QLineEdit(self)
        self.prefix_input.setPlaceholderText("Ej. Factura")
        if rule is not None:
            self.prefix_input.setText(rule.prefix)
        form.addRow("Prefijo:", self.prefix_input)

        tpl_box = QVBoxLayout()
        tpl_box.setSpacing(4)
        self.template_input = QLineEdit(self)
        self.template_input.setPlaceholderText(DEFAULT_TEMPLATE)
        self.template_input.setText(rule.template if rule is not None else DEFAULT_TEMPLATE)
        tpl_box.addWidget(self.template_input)

        hint = QLabel(
            "Variables: {prefijo}, {zona}, {fecha}, {fecha_compacta}, {hora}, {fecha_hora}, {contador}, {original}, {regla}",
            self,
        )
        hint.setObjectName("MutedText")
        hint.setWordWrap(True)
        tpl_box.addWidget(hint)
        form.addRow("Plantilla de nombre:", tpl_box)

        dest_row = QHBoxLayout()
        dest_row.setSpacing(6)
        self.dest_input = QLineEdit(self)
        self.dest_input.setPlaceholderText("Carpeta destino donde se guardará el PDF con OCR")
        if rule is not None:
            self.dest_input.setText(rule.destination)
        dest_row.addWidget(self.dest_input, 1)
        self.dest_browse_btn = QPushButton("Examinar...", self)
        self.dest_browse_btn.clicked.connect(self._browse_dest_folder)
        dest_row.addWidget(self.dest_browse_btn)
        form.addRow("Carpeta destino:", dest_row)

        self.zonal_combo = QComboBox(self)
        self.zonal_combo.addItem("(Ninguna — sin OCR zonal)", "")
        for tpl in load_zonal_templates(ZONAL_TEMPLATES_JSON_PATH):
            self.zonal_combo.addItem(tpl.name, tpl.id)
        if rule is not None and rule.zonal_template_id:
            z_idx = self.zonal_combo.findData(rule.zonal_template_id)
            if z_idx >= 0:
                self.zonal_combo.setCurrentIndex(z_idx)
        form.addRow("Plantilla OCR Zonal ({zona}):", self.zonal_combo)

        self.email_to_input = QLineEdit(self)
        self.email_to_input.setPlaceholderText("Opcional: ej. contabilidad@empresa.com (separar con coma)")
        if rule is not None:
            self.email_to_input.setText(rule.email_to)
        form.addRow("Enviar por correo a:", self.email_to_input)

        self.split_qr_check = QCheckBox("Dividir lote automáticamente por hojas QR separadoras", self)
        self.split_qr_check.setChecked(rule.split_by_qr if rule is not None else False)
        form.addRow("Separación QR:", self.split_qr_check)

        self.enabled_check = QCheckBox("Regla activa", self)
        self.enabled_check.setChecked(rule.enabled if rule is not None else True)
        form.addRow("Estado:", self.enabled_check)

        root.addLayout(form)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_btn = QPushButton("Cancelar", self)
        self.cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_btn)

        self.save_btn = QPushButton("Guardar regla", self)
        self.save_btn.setObjectName("PrimaryScanButton")
        self.save_btn.clicked.connect(self._on_accept)
        buttons.addWidget(self.save_btn)
        root.addLayout(buttons)

        self.apply_theme(self._palette)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.watch_browse_btn.setIcon(get_icon("fa5s.folder-open", palette.icon))
        self.dest_browse_btn.setIcon(get_icon("fa5s.folder-open", palette.icon))
        self.save_btn.setIcon(get_icon("fa5s.check", palette.on_primary))

    def _browse_watch_folder(self) -> None:
        start_dir = self.watch_input.text().strip() or os.path.expanduser("~/Documents")
        selected = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta vigilada (origen)", start_dir)
        if selected:
            self.watch_input.setText(os.path.normpath(selected))

    def _browse_dest_folder(self) -> None:
        start_dir = self.dest_input.text().strip() or os.path.expanduser("~/Documents")
        selected = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta destino", start_dir)
        if selected:
            self.dest_input.setText(os.path.normpath(selected))

    def _on_accept(self) -> None:
        name = self.name_input.text().strip()
        watch_folder = self.watch_input.text().strip()
        dest_folder = self.dest_input.text().strip()
        pattern = self.pattern_input.text().strip()

        if not name:
            QMessageBox.warning(self, "Campo requerido", "Ingresa un nombre para la regla.")
            return
        if not watch_folder:
            QMessageBox.warning(self, "Campo requerido", "Selecciona la carpeta vigilada (origen).")
            return
        if not dest_folder:
            QMessageBox.warning(self, "Campo requerido", "Selecciona la carpeta de destino.")
            return
        if self.regex_check.isChecked() and pattern:
            try:
                re.compile(pattern)
            except re.error as exc:
                QMessageBox.warning(self, "RegEx inválida", f"La expresión regular no es válida:\n{exc}")
                return
        if not os.path.isdir(watch_folder):
            reply = QMessageBox.question(
                self,
                "Carpeta origen no encontrada",
                f"La carpeta vigilada no existe todavía:\n{watch_folder}\n\n¿Deseas crearla ahora?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply == QMessageBox.StandardButton.Yes:
                try:
                    os.makedirs(watch_folder, exist_ok=True)
                except OSError as exc:
                    QMessageBox.critical(self, "Error al crear carpeta", str(exc))
                    return

        self.accept()

    def build_rule(self) -> HotFolderRule:
        template = self.template_input.text().strip() or DEFAULT_TEMPLATE
        return HotFolderRule(
            id=self._rule_id,
            name=self.name_input.text().strip(),
            watch_folder=os.path.normpath(self.watch_input.text().strip()),
            pattern=self.pattern_input.text().strip(),
            is_regex=self.regex_check.isChecked(),
            prefix=self.prefix_input.text().strip(),
            template=template,
            destination=os.path.normpath(self.dest_input.text().strip()),
            enabled=self.enabled_check.isChecked(),
            split_by_qr=self.split_qr_check.isChecked(),
            zonal_template_id=str(self.zonal_combo.currentData() or ""),
            email_to=self.email_to_input.text().strip(),
        )


class HotFolderDialog(QDialog):
    """Diálogo principal de Flujos Automáticos (Hot Folder) compatible con Modo Claro/Oscuro."""

    rules_changed = Signal()

    def __init__(
        self,
        palette: ThemePalette | None = None,
        config_path: str = HOT_FOLDER_JSON_PATH,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette or get_palette("light")
        self._config_path = config_path
        self._config: HotFolderConfig = load_hot_folder_config(self._config_path)

        self.setWindowTitle("Flujos Automáticos (Hot Folder)")
        self.resize(780, 620)
        self.setMinimumWidth(680)
        self.setMinimumHeight(520)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)

        # Configuración general
        general_box = QGroupBox("Configuración general", self)
        general_layout = QVBoxLayout(general_box)
        general_layout.setSpacing(8)

        self.global_enabled_check = QCheckBox("Activar monitoreo automático en segundo plano (Hot Folder)", general_box)
        self.global_enabled_check.setChecked(self._config.enabled)
        self.global_enabled_check.toggled.connect(self._on_global_toggled)
        general_layout.addWidget(self.global_enabled_check)

        default_row = QHBoxLayout()
        default_row.setSpacing(8)
        default_lbl = QLabel("Destino por defecto (si ninguna regla coincide):", general_box)
        default_row.addWidget(default_lbl)

        self.default_dest_input = QLineEdit(general_box)
        self.default_dest_input.setText(self._config.default_destination or default_fallback_destination())
        self.default_dest_input.editingFinished.connect(self._on_default_dest_changed)
        default_row.addWidget(self.default_dest_input, 1)

        self.default_dest_btn = QPushButton("Examinar...", general_box)
        self.default_dest_btn.clicked.connect(self._browse_default_dest)
        default_row.addWidget(self.default_dest_btn)
        general_layout.addLayout(default_row)

        root.addWidget(general_box)

        # Reglas
        rules_box = QGroupBox("Reglas de clasificación automática (OCR + renombrado)", self)
        rules_layout = QVBoxLayout(rules_box)
        rules_layout.setSpacing(8)

        self.rules_list = QListWidget(rules_box)
        self.rules_list.currentRowChanged.connect(lambda _r: self._update_buttons())
        self.rules_list.itemDoubleClicked.connect(lambda _item: self._on_edit_rule())
        rules_layout.addWidget(self.rules_list, 1)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)

        self.new_rule_btn = QPushButton("Nueva regla", rules_box)
        self.new_rule_btn.setObjectName("PrimaryScanButton")
        self.new_rule_btn.clicked.connect(self._on_new_rule)
        actions_row.addWidget(self.new_rule_btn)

        self.edit_rule_btn = QPushButton("Editar", rules_box)
        self.edit_rule_btn.clicked.connect(self._on_edit_rule)
        actions_row.addWidget(self.edit_rule_btn)

        self.toggle_rule_btn = QPushButton("Activar / Desactivar", rules_box)
        self.toggle_rule_btn.clicked.connect(self._on_toggle_rule)
        actions_row.addWidget(self.toggle_rule_btn)

        self.delete_rule_btn = QPushButton("Eliminar", rules_box)
        self.delete_rule_btn.setObjectName("DangerButton")
        self.delete_rule_btn.clicked.connect(self._on_delete_rule)
        actions_row.addWidget(self.delete_rule_btn)

        actions_row.addStretch(1)
        rules_layout.addLayout(actions_row)
        root.addWidget(rules_box, 3)

        # Registro de actividad reciente
        log_box = QGroupBox("Registro de últimos archivos procesados", self)
        log_layout = QVBoxLayout(log_box)
        log_layout.setSpacing(6)

        self.log_list = QListWidget(log_box)
        self.log_list.setMinimumHeight(130)
        log_layout.addWidget(self.log_list, 1)

        log_actions = QHBoxLayout()
        self.log_count_label = QLabel("0 registros", log_box)
        self.log_count_label.setObjectName("MutedText")
        log_actions.addWidget(self.log_count_label, 1)

        self.clear_log_btn = QPushButton("Limpiar registro", log_box)
        self.clear_log_btn.clicked.connect(self._on_clear_logs)
        log_actions.addWidget(self.clear_log_btn)
        log_layout.addLayout(log_actions)

        root.addWidget(log_box, 2)

        # Pie
        footer = QHBoxLayout()
        self.status_label = QLabel("Listo", self)
        self.status_label.setObjectName("MutedText")
        footer.addWidget(self.status_label, 1)

        self.close_btn = QPushButton("Cerrar", self)
        self.close_btn.clicked.connect(self.accept)
        footer.addWidget(self.close_btn)
        root.addLayout(footer)

        self.apply_theme(self._palette)
        self.reload_views()

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.default_dest_btn.setIcon(get_icon("fa5s.folder-open", palette.icon))
        self.new_rule_btn.setIcon(get_icon("fa5s.plus", palette.on_primary))
        self.edit_rule_btn.setIcon(get_icon("fa5s.edit", palette.icon))
        self.toggle_rule_btn.setIcon(get_icon("fa5s.power-off", palette.accent))
        self.delete_rule_btn.setIcon(get_icon("fa5s.trash-alt", palette.danger))
        self.clear_log_btn.setIcon(get_icon("fa5s.eraser", palette.icon_muted))
        self._populate_rules()
        self._populate_logs()

    def reload_views(self) -> None:
        self._config = load_hot_folder_config(self._config_path)
        self.global_enabled_check.blockSignals(True)
        self.global_enabled_check.setChecked(self._config.enabled)
        self.global_enabled_check.blockSignals(False)
        self.default_dest_input.setText(self._config.default_destination)
        self._populate_rules()
        self._populate_logs()

    def _populate_rules(self) -> None:
        current_id = self._selected_rule_id()
        self.rules_list.clear()

        selected_row = -1
        for idx, rule in enumerate(self._config.rules):
            state_tag = "ACTIVA" if rule.enabled else "PAUSADA"
            mode_tag = "RegEx" if rule.is_regex else "Texto"
            extra_tags = ""
            if rule.split_by_qr:
                extra_tags += " • [QR]"
            if rule.zonal_template_id:
                extra_tags += " • [Zonal]"
            if rule.email_to:
                extra_tags += " • [SMTP]"
            pattern_txt = rule.pattern or "(cualquiera)"
            label = (
                f"[{state_tag}]{extra_tags} {rule.name}  •  {mode_tag}: \"{pattern_txt}\"  "
                f"→  {rule.template}"
            )
            icon_name = "fa5s.bolt" if rule.enabled else "fa5s.pause-circle"
            icon_color = self._palette.accent if rule.enabled else self._palette.icon_muted
            item = QListWidgetItem(get_icon(icon_name, icon_color), label)
            item.setData(Qt.ItemDataRole.UserRole, rule.id)
            item.setToolTip(
                f"Regla: {rule.name}\n"
                f"Origen: {rule.watch_folder}\n"
                f"Destino: {rule.destination}\n"
                f"Patrón ({mode_tag}): {pattern_txt}\n"
                f"Plantilla: {rule.template}\n"
                f"Dividir por QR: {'Sí' if rule.split_by_qr else 'No'}\n"
                f"OCR Zonal ID: {rule.zonal_template_id or 'Ninguna'}\n"
                f"Correo destino: {rule.email_to or 'No'}"
            )
            self.rules_list.addItem(item)
            if current_id and rule.id == current_id:
                selected_row = idx

        if self._config.rules:
            self.rules_list.setCurrentRow(selected_row if selected_row >= 0 else 0)
        self._update_buttons()

    def _populate_logs(self) -> None:
        self.log_list.clear()
        recent = list(reversed(self._config.logs[-50:]))
        for entry in recent:
            src_name = os.path.basename(entry.source_file) if entry.source_file else "-"
            if entry.status == "error":
                icon = get_icon("fa5s.exclamation-triangle", self._palette.danger)
            elif entry.status == "default":
                icon = get_icon("fa5s.inbox", self._palette.icon_muted)
            else:
                icon = get_icon("fa5s.check-circle", self._palette.accent)
            text = f"[{entry.timestamp}] {src_name} — {entry.message}"
            item = QListWidgetItem(icon, text)
            item.setToolTip(
                f"Origen: {entry.source_file}\n"
                f"Destino: {entry.destination_file or '-'}\n"
                f"Regla: {entry.rule_name or '-'}\n"
                f"Detalle: {entry.message}"
            )
            self.log_list.addItem(item)

        self.log_count_label.setText(f"{len(self._config.logs)} evento(s) registrado(s)")

    def append_live_log(self, entry: HotFolderLogEntry) -> None:
        self._config.logs.append(entry)
        self._config.logs = self._config.logs[-100:]
        self._populate_logs()
        self.status_label.setText(entry.message)

    def _selected_rule_id(self) -> str | None:
        item = self.rules_list.currentItem()
        if item is None:
            return None
        val = item.data(Qt.ItemDataRole.UserRole)
        return str(val) if val else None

    def _selected_rule(self) -> HotFolderRule | None:
        rule_id = self._selected_rule_id()
        if not rule_id:
            return None
        for rule in self._config.rules:
            if rule.id == rule_id:
                return rule
        return None

    def _update_buttons(self) -> None:
        rule = self._selected_rule()
        has_sel = rule is not None
        self.edit_rule_btn.setEnabled(has_sel)
        self.toggle_rule_btn.setEnabled(has_sel)
        self.delete_rule_btn.setEnabled(has_sel)
        if rule is not None:
            self.toggle_rule_btn.setText("Desactivar" if rule.enabled else "Activar")
        else:
            self.toggle_rule_btn.setText("Activar / Desactivar")

    def _persist_and_notify(self, status_msg: str) -> None:
        save_hot_folder_config(self._config, self._config_path)
        self._populate_rules()
        self.rules_changed.emit()
        self.status_label.setText(status_msg)

    def _on_global_toggled(self, checked: bool) -> None:
        self._config = load_hot_folder_config(self._config_path)
        self._config.enabled = checked
        self._persist_and_notify("Monitoreo Hot Folder activado." if checked else "Monitoreo Hot Folder pausado.")

    def _browse_default_dest(self) -> None:
        start_dir = self.default_dest_input.text().strip() or default_fallback_destination()
        selected = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta destino por defecto", start_dir)
        if selected:
            self.default_dest_input.setText(os.path.normpath(selected))
            self._on_default_dest_changed()

    def _on_default_dest_changed(self) -> None:
        new_dest = self.default_dest_input.text().strip() or default_fallback_destination()
        if new_dest == self._config.default_destination:
            return
        self._config = load_hot_folder_config(self._config_path)
        self._config.default_destination = new_dest
        self._persist_and_notify(f"Destino por defecto guardado: {new_dest}")

    def _on_new_rule(self) -> None:
        editor = HotFolderRuleEditorDialog(palette=self._palette, parent=self)
        if editor.exec() != QDialog.DialogCode.Accepted:
            return
        new_rule = editor.build_rule()
        self._config = load_hot_folder_config(self._config_path)
        self._config.rules.append(new_rule)
        self._persist_and_notify(f"Regla creada: {new_rule.name}")
        self.rules_list.setCurrentRow(len(self._config.rules) - 1)

    def _on_edit_rule(self) -> None:
        current = self._selected_rule()
        if current is None:
            return
        editor = HotFolderRuleEditorDialog(rule=current, palette=self._palette, parent=self)
        if editor.exec() != QDialog.DialogCode.Accepted:
            return
        updated_rule = editor.build_rule()
        self._config = load_hot_folder_config(self._config_path)
        self._config.rules = [updated_rule if r.id == current.id else r for r in self._config.rules]
        self._persist_and_notify(f"Regla actualizada: {updated_rule.name}")

    def _on_toggle_rule(self) -> None:
        current = self._selected_rule()
        if current is None:
            return
        self._config = load_hot_folder_config(self._config_path)
        new_state = False
        for rule in self._config.rules:
            if rule.id == current.id:
                rule.enabled = not rule.enabled
                new_state = rule.enabled
                break
        self._persist_and_notify(
            f"Regla '{current.name}' {'activada' if new_state else 'desactivada'}."
        )

    def _on_delete_rule(self) -> None:
        current = self._selected_rule()
        if current is None:
            return
        reply = QMessageBox.question(
            self,
            "Eliminar regla",
            f"¿Eliminar la regla '{current.name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._config = load_hot_folder_config(self._config_path)
        self._config.rules = [r for r in self._config.rules if r.id != current.id]
        self._persist_and_notify(f"Regla eliminada: {current.name}")

    def _on_clear_logs(self) -> None:
        self._config = load_hot_folder_config(self._config_path)
        self._config.logs = []
        save_hot_folder_config(self._config, self._config_path)
        self._populate_logs()
        self.status_label.setText("Registro de actividad limpiado.")
