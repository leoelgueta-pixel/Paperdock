"""Envío de documentos PDF por correo SMTP (SSL/STARTTLS) en segundo plano."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import smtplib
import ssl
from dataclasses import asdict, dataclass
from email.message import EmailMessage
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app_paths import ARCHIVO_SMTP
from theme import ThemePalette, get_icon, get_palette

SMTP_CONFIG_JSON_PATH = str(ARCHIVO_SMTP)
_RECIPIENT_SPLIT_RE = re.compile(r"[,;]+")


@dataclass
class SmtpConfig:
    host: str = ""
    port: int = 587
    security: str = "STARTTLS"  # "STARTTLS" | "SSL" | "NONE"
    username: str = ""
    password: str = ""
    sender_email: str = ""
    test_recipient: str = ""


def load_smtp_config(json_path: str = SMTP_CONFIG_JSON_PATH) -> SmtpConfig:
    if not os.path.isfile(json_path):
        return SmtpConfig()
    try:
        with open(json_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if not isinstance(raw, dict):
            return SmtpConfig()
        security = str(raw.get("security", "STARTTLS")).strip().upper()
        if security not in ("STARTTLS", "SSL", "NONE"):
            security = "STARTTLS"
        return SmtpConfig(
            host=str(raw.get("host", "")).strip(),
            port=max(1, min(65535, int(raw.get("port", 587)))),
            security=security,
            username=str(raw.get("username", "")).strip(),
            password=str(raw.get("password", "")),
            sender_email=str(raw.get("sender_email", "")).strip(),
            test_recipient=str(raw.get("test_recipient", "")).strip(),
        )
    except Exception:
        return SmtpConfig()


def save_smtp_config(config: SmtpConfig, json_path: str = SMTP_CONFIG_JSON_PATH) -> None:
    parent = os.path.dirname(json_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = f"{json_path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(asdict(config), fh, indent=2, ensure_ascii=False)
    os.replace(tmp_path, json_path)


def parse_recipients(to_emails: str | list[str]) -> list[str]:
    if isinstance(to_emails, str):
        parts = _RECIPIENT_SPLIT_RE.split(to_emails)
    else:
        parts = [str(x) for x in to_emails]
    return [p.strip() for p in parts if p and p.strip()]


def send_email_with_attachments(
    config: SmtpConfig,
    to_emails: str | list[str],
    subject: str,
    body: str,
    attachments: list[str] | None = None,
    timeout: int = 20,
) -> list[str]:
    """Envía un correo SMTP (SSL/STARTTLS/sin cifrado) con PDFs adjuntos."""
    host = (config.host or "").strip()
    if not host:
        raise ValueError("El servidor SMTP (host) no está configurado.")

    recipients = parse_recipients(to_emails)
    if not recipients:
        raise ValueError("Debes indicar al menos un correo destinatario.")

    sender = (config.sender_email or "").strip() or (config.username or "").strip() or "paperdock@localhost"

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = subject.strip() or "Documento enviado desde PaperDock"
    msg.set_content(body or "")

    for file_path in attachments or []:
        path_obj = Path(file_path)
        if not path_obj.is_file():
            raise FileNotFoundError(f"Adjunto no encontrado: {file_path}")
        guessed_type, _ = mimetypes.guess_type(str(path_obj))
        if guessed_type and "/" in guessed_type:
            maintype, subtype = guessed_type.split("/", 1)
        elif path_obj.suffix.lower() == ".pdf":
            maintype, subtype = "application", "pdf"
        else:
            maintype, subtype = "application", "octet-stream"
        data = path_obj.read_bytes()
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=path_obj.name)

    sec = (config.security or "STARTTLS").strip().upper()
    ssl_ctx = ssl.create_default_context()

    if sec == "SSL":
        server_cm = smtplib.SMTP_SSL(host, int(config.port), timeout=timeout, context=ssl_ctx)
    else:
        server_cm = smtplib.SMTP(host, int(config.port), timeout=timeout)

    with server_cm as server:
        server.ehlo()
        if sec == "STARTTLS":
            server.starttls(context=ssl_ctx)
            server.ehlo()
        if config.username.strip():
            server.login(config.username.strip(), config.password)
        server.send_message(msg)

    return recipients


class SmtpSendWorker(QThread):
    """QThread para enviar correos con adjuntos en segundo plano sin bloquear la UI."""

    send_finished = Signal(str)
    error_occurred = Signal(str)

    def __init__(
        self,
        config: SmtpConfig,
        to_emails: str | list[str],
        subject: str,
        body: str,
        attachments: list[str] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._to_emails = to_emails
        self._subject = subject
        self._body = body
        self._attachments = list(attachments or [])

    def run(self) -> None:
        try:
            sent_to = send_email_with_attachments(
                self._config,
                self._to_emails,
                self._subject,
                self._body,
                attachments=self._attachments,
            )
            self.send_finished.emit(f"Correo enviado correctamente a: {', '.join(sent_to)}")
        except Exception as exc:
            self.error_occurred.emit(f"Error al enviar correo SMTP: {exc}")


class SmtpConfigDialog(QDialog):
    """Diálogo de configuración de servidor SMTP y prueba de envío compatible con Claro/Oscuro."""

    config_saved = Signal(object)

    def __init__(
        self,
        palette: ThemePalette | None = None,
        config_path: str = SMTP_CONFIG_JSON_PATH,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette or get_palette("light")
        self._config_path = config_path
        self._worker: SmtpSendWorker | None = None
        cfg = load_smtp_config(self._config_path)

        self.setWindowTitle("Configuración de Correo SMTP")
        self.setMinimumWidth(520)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(12)

        srv_box = QGroupBox("Servidor de correo saliente (SMTP)", self)
        form = QFormLayout(srv_box)
        form.setSpacing(8)

        self.host_input = QLineEdit(srv_box)
        self.host_input.setPlaceholderText("Ej. smtp.office365.com o smtp.gmail.com")
        self.host_input.setText(cfg.host)
        form.addRow("Servidor (Host):", self.host_input)

        sec_row = QHBoxLayout()
        self.security_combo = QComboBox(srv_box)
        self.security_combo.addItem("STARTTLS (Recomendado)", "STARTTLS")
        self.security_combo.addItem("SSL / TLS", "SSL")
        self.security_combo.addItem("Sin cifrado", "NONE")
        sec_idx = self.security_combo.findData(cfg.security)
        if sec_idx >= 0:
            self.security_combo.setCurrentIndex(sec_idx)
        self.security_combo.currentIndexChanged.connect(self._on_security_changed)
        sec_row.addWidget(self.security_combo, 1)

        sec_row.addWidget(QLabel("Puerto:", srv_box))
        self.port_spin = QSpinBox(srv_box)
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(cfg.port)
        sec_row.addWidget(self.port_spin)
        form.addRow("Seguridad:", sec_row)

        self.username_input = QLineEdit(srv_box)
        self.username_input.setPlaceholderText("usuario@empresa.com")
        self.username_input.setText(cfg.username)
        form.addRow("Usuario:", self.username_input)

        pwd_row = QHBoxLayout()
        self.password_input = QLineEdit(srv_box)
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setText(cfg.password)
        pwd_row.addWidget(self.password_input, 1)

        self.show_pwd_check = QCheckBox("Mostrar", srv_box)
        self.show_pwd_check.toggled.connect(
            lambda checked: self.password_input.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        pwd_row.addWidget(self.show_pwd_check)
        form.addRow("Contraseña:", pwd_row)

        self.sender_input = QLineEdit(srv_box)
        self.sender_input.setPlaceholderText("Opcional (por defecto usa el usuario)")
        self.sender_input.setText(cfg.sender_email)
        form.addRow("Remitente (From):", self.sender_input)

        root.addWidget(srv_box)

        test_box = QGroupBox("Probar envío de correo", self)
        test_layout = QHBoxLayout(test_box)
        test_layout.setSpacing(8)

        self.test_to_input = QLineEdit(test_box)
        self.test_to_input.setPlaceholderText("Correo destino para la prueba")
        self.test_to_input.setText(cfg.test_recipient)
        test_layout.addWidget(self.test_to_input, 1)

        self.test_send_btn = QPushButton("Probar envío", test_box)
        self.test_send_btn.clicked.connect(self._on_test_send)
        test_layout.addWidget(self.test_send_btn)
        root.addWidget(test_box)

        footer = QHBoxLayout()
        self.status_label = QLabel("Listo", self)
        self.status_label.setObjectName("MutedText")
        footer.addWidget(self.status_label, 1)

        self.cancel_btn = QPushButton("Cancelar", self)
        self.cancel_btn.clicked.connect(self.reject)
        footer.addWidget(self.cancel_btn)

        self.save_btn = QPushButton("Guardar configuración", self)
        self.save_btn.setObjectName("PrimaryScanButton")
        self.save_btn.clicked.connect(self._on_save)
        footer.addWidget(self.save_btn)
        root.addLayout(footer)

        self.apply_theme(self._palette)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.test_send_btn.setIcon(get_icon("fa5s.paper-plane", palette.accent))
        self.save_btn.setIcon(get_icon("fa5s.save", palette.on_primary))

    def _on_security_changed(self) -> None:
        sec = str(self.security_combo.currentData())
        cur_port = self.port_spin.value()
        if cur_port in (587, 465, 25):
            if sec == "SSL":
                self.port_spin.setValue(465)
            elif sec == "STARTTLS":
                self.port_spin.setValue(587)
            else:
                self.port_spin.setValue(25)

    def _build_config(self) -> SmtpConfig:
        return SmtpConfig(
            host=self.host_input.text().strip(),
            port=self.port_spin.value(),
            security=str(self.security_combo.currentData() or "STARTTLS"),
            username=self.username_input.text().strip(),
            password=self.password_input.text(),
            sender_email=self.sender_input.text().strip(),
            test_recipient=self.test_to_input.text().strip(),
        )

    def _on_test_send(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        cfg = self._build_config()
        if not cfg.host:
            QMessageBox.warning(self, "Host requerido", "Ingresa la dirección del servidor SMTP.")
            return
        to_addr = cfg.test_recipient or cfg.username
        if not to_addr:
            QMessageBox.warning(self, "Destinatario requerido", "Ingresa un correo destino para probar el envío.")
            return

        self.test_send_btn.setEnabled(False)
        self.save_btn.setEnabled(False)
        self.status_label.setText(f"Enviando prueba a {to_addr}...")

        self._worker = SmtpSendWorker(
            config=cfg,
            to_emails=to_addr,
            subject="Prueba SMTP — PaperDock",
            body="Este es un correo de prueba enviado desde PaperDock (100% local).",
            attachments=[],
            parent=self,
        )
        self._worker.send_finished.connect(self._on_test_finished)
        self._worker.error_occurred.connect(self._on_test_error)
        self._worker.finished.connect(self._cleanup_worker)
        self._worker.start()

    def _cleanup_worker(self) -> None:
        self.test_send_btn.setEnabled(True)
        self.save_btn.setEnabled(True)
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None

    def _on_test_finished(self, message: str) -> None:
        self.status_label.setText(message)
        QMessageBox.information(self, "Prueba SMTP exitosa", message)

    def _on_test_error(self, message: str) -> None:
        self.status_label.setText(message)
        QMessageBox.warning(self, "Error en prueba SMTP", message)

    def _on_save(self) -> None:
        cfg = self._build_config()
        save_smtp_config(cfg, self._config_path)
        self.config_saved.emit(cfg)
        self.accept()

    def closeEvent(self, event) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.quit()
            self._worker.wait(3000)
        super().closeEvent(event)


class SendEmailDialog(QDialog):
    """Diálogo rápido para enviar uno o más PDFs adjuntos por correo SMTP."""

    def __init__(
        self,
        attachment_paths: list[str],
        palette: ThemePalette | None = None,
        config_path: str = SMTP_CONFIG_JSON_PATH,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette or get_palette("light")
        self._config_path = config_path
        self._attachments = [p for p in attachment_paths if p and os.path.isfile(p)]
        self._worker: SmtpSendWorker | None = None

        self.setWindowTitle("Enviar documento por correo (SMTP)")
        self.setMinimumWidth(520)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)

        names = ", ".join(os.path.basename(p) for p in self._attachments) or "(Ningún archivo)"
        self.attachments_label = QLabel(names, self)
        self.attachments_label.setObjectName("MutedText")
        self.attachments_label.setWordWrap(True)
        form.addRow("Adjunto(s):", self.attachments_label)

        self.to_input = QLineEdit(self)
        self.to_input.setPlaceholderText("destinatario@empresa.com (separa varios con coma)")
        form.addRow("Para:", self.to_input)

        default_subject = (
            f"Documento: {os.path.basename(self._attachments[0])}"
            if len(self._attachments) == 1
            else f"Documentos PaperDock ({len(self._attachments)} archivos)"
        )
        self.subject_input = QLineEdit(self)
        self.subject_input.setText(default_subject)
        form.addRow("Asunto:", self.subject_input)

        self.body_input = QPlainTextEdit(self)
        self.body_input.setPlainText("Adjunto el documento procesado desde PaperDock.")
        self.body_input.setMaximumHeight(120)
        form.addRow("Mensaje:", self.body_input)

        root.addLayout(form)

        footer = QHBoxLayout()
        self.config_smtp_btn = QPushButton("Configurar SMTP...", self)
        self.config_smtp_btn.clicked.connect(self._open_smtp_config)
        footer.addWidget(self.config_smtp_btn)

        self.status_label = QLabel("Listo", self)
        self.status_label.setObjectName("MutedText")
        footer.addWidget(self.status_label, 1)

        self.cancel_btn = QPushButton("Cancelar", self)
        self.cancel_btn.clicked.connect(self.reject)
        footer.addWidget(self.cancel_btn)

        self.send_btn = QPushButton("Enviar", self)
        self.send_btn.setObjectName("PrimaryScanButton")
        self.send_btn.clicked.connect(self._on_send)
        footer.addWidget(self.send_btn)
        root.addLayout(footer)

        self.apply_theme(self._palette)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.config_smtp_btn.setIcon(get_icon("fa5s.cog", palette.icon))
        self.send_btn.setIcon(get_icon("fa5s.paper-plane", palette.on_primary))

    def _open_smtp_config(self) -> None:
        dlg = SmtpConfigDialog(palette=self._palette, config_path=self._config_path, parent=self)
        dlg.exec()

    def _on_send(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        cfg = load_smtp_config(self._config_path)
        if not cfg.host:
            QMessageBox.information(
                self,
                "SMTP sin configurar",
                "Configura primero el servidor SMTP antes de enviar correos.",
            )
            self._open_smtp_config()
            cfg = load_smtp_config(self._config_path)
            if not cfg.host:
                return

        to_text = self.to_input.text().strip()
        if not parse_recipients(to_text):
            QMessageBox.warning(self, "Destinatario requerido", "Ingresa al menos un correo destinatario.")
            return

        self.send_btn.setEnabled(False)
        self.config_smtp_btn.setEnabled(False)
        self.status_label.setText("Enviando correo en segundo plano...")

        self._worker = SmtpSendWorker(
            config=cfg,
            to_emails=to_text,
            subject=self.subject_input.text().strip(),
            body=self.body_input.toPlainText(),
            attachments=self._attachments,
            parent=self,
        )
        self._worker.send_finished.connect(self._on_sent)
        self._worker.error_occurred.connect(self._on_error)
        self._worker.finished.connect(self._cleanup_worker)
        self._worker.start()

    def _cleanup_worker(self) -> None:
        self.send_btn.setEnabled(True)
        self.config_smtp_btn.setEnabled(True)
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None

    def _on_sent(self, message: str) -> None:
        self.status_label.setText(message)
        QMessageBox.information(self, "Correo enviado", message)
        self.accept()

    def _on_error(self, message: str) -> None:
        self.status_label.setText(message)
        QMessageBox.warning(self, "Error al enviar correo", message)

    def closeEvent(self, event) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.quit()
            self._worker.wait(3000)
        super().closeEvent(event)
