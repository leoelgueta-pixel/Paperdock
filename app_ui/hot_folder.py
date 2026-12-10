"""Módulo de Carpeta Vigilada (Hot Folder) y Flujos Automáticos 100% offline."""

from __future__ import annotations

import os
import queue
import re
import shutil
import tempfile
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

import pymupdf
from PIL import Image, ImageOps, ImageSequence
from PySide6.QtCore import QThread, Signal
from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer
from watchdog.observers.polling import PollingObserver

from app_paths import ARCHIVO_HOT_FOLDER
from batch_splitter import split_pdf_by_qr
from ocr_engine import apply_ocr_to_existing_pdf, build_searchable_pdf_from_pngs
from pdf_ops import _temp_pdf_path, extract_pdf_text
from smtp_sender import SMTP_CONFIG_JSON_PATH, load_smtp_config, send_email_with_attachments
from zonal_ocr import ZONAL_TEMPLATES_JSON_PATH, extract_zonal_text_from_pdf, get_zonal_template_by_id

SUPPORTED_HOT_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff"}
IMAGE_HOT_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
DEFAULT_TEMPLATE = "{prefijo}_{fecha}_{contador}.pdf"
HOT_FOLDER_JSON_PATH = str(ARCHIVO_HOT_FOLDER)

_INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_WHITESPACE_COLLAPSE_RE = re.compile(r"\s+")
_TEMPLATE_TOKEN_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


@dataclass
class HotFolderRule:
    id: str
    name: str
    watch_folder: str
    pattern: str
    is_regex: bool = False
    prefix: str = ""
    template: str = DEFAULT_TEMPLATE
    destination: str = ""
    enabled: bool = True
    split_by_qr: bool = False
    zonal_template_id: str = ""
    email_to: str = ""


@dataclass
class HotFolderLogEntry:
    timestamp: str
    source_file: str
    destination_file: str
    rule_name: str
    status: str  # "ok" | "default" | "error"
    message: str


@dataclass
class HotFolderConfig:
    enabled: bool = True
    default_destination: str = ""
    rules: list[HotFolderRule] = field(default_factory=list)
    logs: list[HotFolderLogEntry] = field(default_factory=list)


def default_fallback_destination() -> str:
    docs = Path.home() / "Documents"
    base = docs if docs.is_dir() else Path.home()
    return str(base / "PaperDock Procesados")


def _normalize_dir_key(path_str: str) -> str:
    cleaned = (path_str or "").strip()
    if not cleaned:
        return ""
    return os.path.normcase(os.path.abspath(cleaned))


def sanitize_filename_part(value: str, fallback: str = "Doc") -> str:
    cleaned = _INVALID_FILENAME_CHARS_RE.sub("_", value or "")
    cleaned = _WHITESPACE_COLLAPSE_RE.sub(" ", cleaned).strip(" .")
    return cleaned or fallback


def load_hot_folder_config(json_path: str = HOT_FOLDER_JSON_PATH) -> HotFolderConfig:
    if not os.path.isfile(json_path):
        return HotFolderConfig(
            enabled=True,
            default_destination=default_fallback_destination(),
            rules=[],
            logs=[],
        )

    try:
        import json

        with open(json_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if not isinstance(raw, dict):
            raise ValueError("Formato inválido")

        enabled = bool(raw.get("enabled", True))
        default_dest = str(raw.get("default_destination", "") or "").strip()
        if not default_dest:
            default_dest = default_fallback_destination()

        rules: list[HotFolderRule] = []
        for entry in raw.get("rules", []) or []:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name", "")).strip()
            watch_folder = str(entry.get("watch_folder", "")).strip()
            destination = str(entry.get("destination", "")).strip()
            if not name or not watch_folder or not destination:
                continue
            rules.append(
                HotFolderRule(
                    id=str(entry.get("id", "")).strip() or uuid.uuid4().hex[:10],
                    name=name,
                    watch_folder=watch_folder,
                    pattern=str(entry.get("pattern", "")),
                    is_regex=bool(entry.get("is_regex", False)),
                    prefix=str(entry.get("prefix", "")).strip(),
                    template=str(entry.get("template", "")).strip() or DEFAULT_TEMPLATE,
                    destination=destination,
                    enabled=bool(entry.get("enabled", True)),
                    split_by_qr=bool(entry.get("split_by_qr", False)),
                    zonal_template_id=str(entry.get("zonal_template_id", "")).strip(),
                    email_to=str(entry.get("email_to", "")).strip(),
                )
            )

        logs: list[HotFolderLogEntry] = []
        for entry in raw.get("logs", []) or []:
            if not isinstance(entry, dict):
                continue
            logs.append(
                HotFolderLogEntry(
                    timestamp=str(entry.get("timestamp", "")),
                    source_file=str(entry.get("source_file", "")),
                    destination_file=str(entry.get("destination_file", "")),
                    rule_name=str(entry.get("rule_name", "")),
                    status=str(entry.get("status", "ok")),
                    message=str(entry.get("message", "")),
                )
            )

        return HotFolderConfig(
            enabled=enabled,
            default_destination=default_dest,
            rules=rules,
            logs=logs[-100:],
        )
    except Exception:
        return HotFolderConfig(
            enabled=True,
            default_destination=default_fallback_destination(),
            rules=[],
            logs=[],
        )


def save_hot_folder_config(config: HotFolderConfig, json_path: str = HOT_FOLDER_JSON_PATH) -> None:
    import json

    parent = os.path.dirname(json_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = f"{json_path}.tmp"
    payload = {
        "enabled": bool(config.enabled),
        "default_destination": (config.default_destination or "").strip() or default_fallback_destination(),
        "rules": [asdict(rule) for rule in config.rules],
        "logs": [asdict(entry) for entry in config.logs[-100:]],
    }
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    os.replace(tmp_path, json_path)


def append_hot_folder_log(
    entry: HotFolderLogEntry,
    json_path: str = HOT_FOLDER_JSON_PATH,
    max_entries: int = 100,
) -> HotFolderConfig:
    config = load_hot_folder_config(json_path)
    config.logs.append(entry)
    if len(config.logs) > max_entries:
        config.logs = config.logs[-max_entries:]
    save_hot_folder_config(config, json_path)
    return config


def match_rule_against_text(rule: HotFolderRule, ocr_text: str) -> bool:
    if not rule.enabled:
        return False
    pattern = (rule.pattern or "").strip()
    if not pattern:
        return True
    haystack = ocr_text or ""
    if rule.is_regex:
        try:
            return re.search(pattern, haystack, re.IGNORECASE | re.MULTILINE) is not None
        except re.error:
            return False
    return pattern.lower() in haystack.lower()


def evaluate_rules(
    rules: list[HotFolderRule],
    source_dir: Path,
    ocr_text: str,
) -> HotFolderRule | None:
    source_key = _normalize_dir_key(str(source_dir))
    for rule in rules:
        if not rule.enabled:
            continue
        if _normalize_dir_key(rule.watch_folder) != source_key:
            continue
        if match_rule_against_text(rule, ocr_text):
            return rule
    return None


def render_output_filename(
    template: str,
    prefix: str,
    rule_name: str,
    original_stem: str,
    dest_dir: Path,
    now: datetime | None = None,
    zonal_value: str = "",
) -> Path:
    current = now or datetime.now()
    safe_prefix = sanitize_filename_part(prefix or rule_name or "Doc", fallback="Doc")
    safe_rule = sanitize_filename_part(rule_name or "Regla", fallback="Regla")
    safe_original = sanitize_filename_part(original_stem or "Documento", fallback="Documento")
    safe_zonal = sanitize_filename_part(zonal_value, fallback="SinDato") if (zonal_value or "").strip() else "SinDato"

    raw_template = (template or "").strip() or DEFAULT_TEMPLATE
    has_counter = "{contador}" in raw_template

    static_values = {
        "prefijo": safe_prefix,
        "regla": safe_rule,
        "fecha": current.strftime("%Y-%m-%d"),
        "fecha_compacta": current.strftime("%Y%m%d"),
        "hora": current.strftime("%H%M%S"),
        "fecha_hora": current.strftime("%Y-%m-%d_%H%M%S"),
        "original": safe_original,
        "zona": safe_zonal,
    }

    def _format_with_counter(counter: int) -> str:
        values = dict(static_values)
        values["contador"] = f"{counter:03d}"

        def _replace(match: re.Match[str]) -> str:
            key = match.group(1)
            return values.get(key, match.group(0))

        rendered = _TEMPLATE_TOKEN_RE.sub(_replace, raw_template)
        rendered = sanitize_filename_part(rendered, fallback=f"{safe_prefix}_{current.strftime('%Y-%m-%d')}")
        if not rendered.lower().endswith(".pdf"):
            rendered = f"{rendered}.pdf"
        return rendered

    if has_counter:
        counter = 1
        while True:
            candidate = dest_dir / _format_with_counter(counter)
            if not candidate.exists():
                return candidate
            counter += 1

    base_name = _format_with_counter(1)
    candidate = dest_dir / base_name
    if not candidate.exists():
        return candidate

    stem = candidate.stem
    suffix = 1
    while True:
        alt = dest_dir / f"{stem}_{suffix}.pdf"
        if not alt.exists():
            return alt
        suffix += 1


def unique_default_pdf_path(dest_dir: Path, original_stem: str) -> Path:
    safe_stem = sanitize_filename_part(original_stem or "Documento", fallback="Documento")
    candidate = dest_dir / f"{safe_stem}.pdf"
    if not candidate.exists():
        return candidate

    suffix = 1
    while True:
        alt = dest_dir / f"{safe_stem}_{suffix}.pdf"
        if not alt.exists():
            return alt
        suffix += 1


def is_supported_hot_file(path: Path) -> bool:
    name = path.name
    lower_name = name.lower()
    if not name or name.startswith(".") or name.startswith("~$"):
        return False
    if ".tmp." in lower_name or lower_name.endswith(".tmp"):
        return False
    return path.suffix.lower() in SUPPORTED_HOT_EXTENSIONS


def _probe_readable_document(file_path: Path) -> bool:
    """Comprueba que el archivo se pueda abrir y su estructura sea válida (escritura finalizada)."""
    try:
        with open(file_path, "rb") as fh:
            header = fh.read(16)
        if not header:
            return False

        ext = file_path.suffix.lower()
        if ext == ".pdf":
            with pymupdf.open(str(file_path)) as doc:
                return len(doc) > 0
        if ext in IMAGE_HOT_EXTENSIONS:
            with Image.open(file_path) as img:
                img.verify()
            return True
        return False
    except Exception:
        return False


def wait_for_file_stable(
    file_path: Path,
    stop_event: threading.Event,
    poll_interval: float = 0.5,
    stable_checks: int = 2,
    timeout_seconds: float = 60.0,
) -> bool:
    """Espera a que un archivo recién creado termine de escribirse (útil para escaneos SMB)."""
    deadline = time.monotonic() + timeout_seconds
    last_sig: tuple[int, int] | None = None
    consecutive_stable = 0

    while not stop_event.is_set() and time.monotonic() < deadline:
        try:
            if not file_path.is_file():
                last_sig = None
                consecutive_stable = 0
                if stop_event.wait(poll_interval):
                    return False
                continue

            st = file_path.stat()
            sig = (st.st_size, st.st_mtime_ns)
            if st.st_size > 0 and sig == last_sig:
                consecutive_stable += 1
            else:
                consecutive_stable = 0
            last_sig = sig

            if consecutive_stable >= stable_checks and _probe_readable_document(file_path):
                return True
        except OSError:
            last_sig = None
            consecutive_stable = 0

        if stop_event.wait(poll_interval):
            return False

    return False


def convert_image_to_searchable_pdf(
    image_path: Path,
    output_pdf_path: Path,
    dpi: int = 300,
) -> tuple[int, int]:
    """Convierte .jpg/.jpeg/.png/.tif (incluyendo TIFF multipágina) a PDF buscable con RapidOCR."""
    with tempfile.TemporaryDirectory(prefix="paperdock_hf_img_") as tmp_dir:
        png_paths: list[str] = []
        with Image.open(image_path) as img:
            for idx, frame in enumerate(ImageSequence.Iterator(img)):
                normalized = ImageOps.exif_transpose(frame)
                if normalized.mode not in ("RGB", "L"):
                    normalized = normalized.convert("RGB")
                png_file = os.path.join(tmp_dir, f"page_{idx + 1:04d}.png")
                normalized.save(png_file, format="PNG")
                png_paths.append(png_file)

        if not png_paths:
            raise ValueError(f"La imagen no contiene páginas legibles: {image_path}")

        return build_searchable_pdf_from_pngs(
            png_paths=png_paths,
            output_pdf_path=str(output_pdf_path),
            color_mode="color",
            dpi=dpi,
        )


def _atomic_write_pdf_copy(src_pdf: Path, dest_pdf: Path) -> None:
    dest_pdf.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = Path(_temp_pdf_path(str(dest_pdf)))
    try:
        shutil.copyfile(src_pdf, tmp_dest)
        os.replace(tmp_dest, dest_pdf)
    except Exception:
        if tmp_dest.exists():
            try:
                tmp_dest.unlink()
            except OSError:
                pass
        raise


def _remove_source_with_retry(source_path: Path, retries: int = 5, delay: float = 0.2) -> None:
    for attempt in range(retries):
        try:
            source_path.unlink()
            return
        except FileNotFoundError:
            return
        except OSError:
            if attempt == retries - 1:
                raise
            time.sleep(delay)


def _send_rule_email_note(
    rule: HotFolderRule,
    attachments: list[Path],
    smtp_config_path: str,
) -> str:
    recipients = (rule.email_to or "").strip()
    if not recipients or not attachments:
        return ""
    smtp_cfg = load_smtp_config(smtp_config_path)
    if not smtp_cfg.host:
        return " • SMTP no configurado"
    try:
        names = ", ".join(p.name for p in attachments[:5])
        if len(attachments) > 5:
            names += f" (+{len(attachments) - 5})"
        sent_to = send_email_with_attachments(
            smtp_cfg,
            recipients,
            subject=f"PaperDock [{rule.name}]: {attachments[0].name}",
            body=(
                f"Documento procesado automáticamente por la regla '{rule.name}' en PaperDock.\n"
                f"Archivo(s): {names}"
            ),
            attachments=[str(p) for p in attachments],
        )
        return f" • Correo enviado a {', '.join(sent_to)}"
    except Exception as exc:
        return f" • Aviso SMTP: {exc}"


def process_hot_file(
    source_path: Path,
    config: HotFolderConfig,
    on_output_created: Callable[[Path], None] | None = None,
    zonal_templates_path: str = ZONAL_TEMPLATES_JSON_PATH,
    smtp_config_path: str = SMTP_CONFIG_JSON_PATH,
) -> HotFolderLogEntry:
    """Convierte a PDF (si es imagen), aplica RapidOCR, evalúa reglas y mueve al destino."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if not source_path.is_file():
        return HotFolderLogEntry(
            timestamp=timestamp,
            source_file=str(source_path),
            destination_file="",
            rule_name="",
            status="error",
            message="El archivo origen desapareció antes de procesarse.",
        )

    try:
        with tempfile.TemporaryDirectory(prefix="paperdock_hf_work_") as tmp_dir:
            work_pdf = Path(tmp_dir) / "ocr_work.pdf"
            ext = source_path.suffix.lower()

            if ext in IMAGE_HOT_EXTENSIONS:
                page_count, block_count = convert_image_to_searchable_pdf(source_path, work_pdf)
            elif ext == ".pdf":
                shutil.copyfile(source_path, work_pdf)
                page_count, block_count = apply_ocr_to_existing_pdf(str(work_pdf))
            else:
                raise ValueError(f"Extensión no soportada: {ext}")

            ocr_text = extract_pdf_text(str(work_pdf))
            matched_rule = evaluate_rules(config.rules, source_path.parent, ocr_text)

            if matched_rule is not None:
                dest_dir = Path(matched_rule.destination)
                dest_dir.mkdir(parents=True, exist_ok=True)
                rule_label = matched_rule.name
                status = "ok"

                zonal_value = ""
                zonal_note = ""
                if matched_rule.zonal_template_id:
                    zonal_tpl = get_zonal_template_by_id(
                        matched_rule.zonal_template_id,
                        zonal_templates_path,
                    )
                    if zonal_tpl is not None:
                        try:
                            zres = extract_zonal_text_from_pdf(str(work_pdf), zonal_tpl)
                            zonal_value = zres.extracted_value
                            if zonal_value:
                                zonal_note = f" [Zona: {zonal_value}]"
                        except Exception as zexc:
                            zonal_note = f" [Aviso Zonal: {zexc}]"

                if matched_rule.split_by_qr:
                    def _build_qr_segment_path(seg_prefix: str, target_dir: Path) -> Path:
                        candidate = render_output_filename(
                            template=matched_rule.template,
                            prefix=seg_prefix or matched_rule.prefix,
                            rule_name=matched_rule.name,
                            original_stem=source_path.stem,
                            dest_dir=target_dir,
                            zonal_value=zonal_value,
                        )
                        if on_output_created is not None:
                            on_output_created(candidate)
                        return candidate

                    split_res = split_pdf_by_qr(
                        pdf_path=str(work_pdf),
                        output_dir=str(dest_dir),
                        default_prefix=matched_rule.prefix or matched_rule.name,
                        drop_separator_pages=True,
                        filename_builder=_build_qr_segment_path,
                    )
                    if split_res.qr_pages and split_res.segments:
                        _remove_source_with_retry(source_path)
                        created_paths = [seg.output_path for seg in split_res.segments]
                        email_note = _send_rule_email_note(matched_rule, created_paths, smtp_config_path)
                        first_out = created_paths[0]
                        detail = (
                            f"Regla '{matched_rule.name}' [QR]{zonal_note} -> {len(created_paths)} PDF(s) "
                            f"({len(split_res.qr_pages)} separador(es) QR, {block_count} bloques OCR){email_note}"
                        )
                        return HotFolderLogEntry(
                            timestamp=timestamp,
                            source_file=str(source_path),
                            destination_file=str(first_out),
                            rule_name=rule_label,
                            status=status,
                            message=detail,
                        )

                dest_pdf = render_output_filename(
                    template=matched_rule.template,
                    prefix=matched_rule.prefix,
                    rule_name=matched_rule.name,
                    original_stem=source_path.stem,
                    dest_dir=dest_dir,
                    zonal_value=zonal_value,
                )
                detail = (
                    f"Regla '{matched_rule.name}'{zonal_note} -> {dest_pdf.name} "
                    f"({page_count} pág(s)., {block_count} bloques OCR)"
                )
            else:
                default_dest_str = (config.default_destination or "").strip()
                if default_dest_str:
                    dest_dir = Path(default_dest_str)
                else:
                    dest_dir = source_path.parent / "Procesados"
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_pdf = unique_default_pdf_path(dest_dir, source_path.stem)
                rule_label = "Por defecto"
                status = "default"
                detail = (
                    f"Sin coincidencias -> {dest_pdf.name} "
                    f"({page_count} pág(s)., {block_count} bloques OCR)"
                )

            if on_output_created is not None:
                on_output_created(dest_pdf)

            _atomic_write_pdf_copy(work_pdf, dest_pdf)
            _remove_source_with_retry(source_path)

            if matched_rule is not None:
                detail += _send_rule_email_note(matched_rule, [dest_pdf], smtp_config_path)

            return HotFolderLogEntry(
                timestamp=timestamp,
                source_file=str(source_path),
                destination_file=str(dest_pdf),
                rule_name=rule_label,
                status=status,
                message=detail,
            )
    except Exception as exc:
        return HotFolderLogEntry(
            timestamp=timestamp,
            source_file=str(source_path),
            destination_file="",
            rule_name="",
            status="error",
            message=f"Error al procesar '{source_path.name}': {exc}",
        )


class _HotFolderEventHandler(FileSystemEventHandler):
    """Captura archivos creados o movidos dentro de una carpeta vigilada (sin subcarpetas)."""

    def __init__(self, watched_dir: Path, enqueue_fn: Callable[[Path], None]) -> None:
        super().__init__()
        self._watched_key = _normalize_dir_key(str(watched_dir))
        self._enqueue = enqueue_fn

    def _maybe_enqueue(self, path_str: str) -> None:
        if not path_str:
            return
        candidate = Path(path_str)
        if _normalize_dir_key(str(candidate.parent)) != self._watched_key:
            return
        if is_supported_hot_file(candidate):
            self._enqueue(candidate)

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._maybe_enqueue(str(event.src_path))

    def on_moved(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            dest_path = getattr(event, "dest_path", "")
            self._maybe_enqueue(str(dest_path))


class HotFolderMonitorThread(QThread):
    """QThread seguro para PySide6 que vigila carpetas con watchdog y procesa reglas OCR."""

    file_processed = Signal(object)  # HotFolderLogEntry
    status_changed = Signal(str)
    error_occurred = Signal(str)

    def __init__(self, config_path: str = HOT_FOLDER_JSON_PATH, parent=None) -> None:
        super().__init__(parent)
        self._config_path = config_path
        self._stop_event = threading.Event()
        self._reload_event = threading.Event()
        self._queue: queue.Queue[Path | None] = queue.Queue()
        self._state_lock = threading.Lock()
        self._pending_keys: set[str] = set()
        self._recent_outputs: dict[str, float] = {}
        self._observers: list[object] = []

    def stop(self) -> None:
        self._stop_event.set()
        self._queue.put(None)
        self._stop_observers()

    def reload_config(self) -> None:
        self._reload_event.set()
        self._queue.put(None)

    def _mark_recent_output(self, path: Path) -> None:
        key = os.path.normcase(os.path.abspath(str(path)))
        with self._state_lock:
            self._recent_outputs[key] = time.monotonic() + 15.0

    def _enqueue_path(self, path: Path) -> None:
        if self._stop_event.is_set():
            return
        key = os.path.normcase(os.path.abspath(str(path)))
        now = time.monotonic()
        with self._state_lock:
            expired = [k for k, exp in self._recent_outputs.items() if exp <= now]
            for k in expired:
                self._recent_outputs.pop(k, None)
            if key in self._recent_outputs or key in self._pending_keys:
                return
            self._pending_keys.add(key)
        self._queue.put(path)

    def _release_pending(self, path: Path) -> None:
        key = os.path.normcase(os.path.abspath(str(path)))
        with self._state_lock:
            self._pending_keys.discard(key)

    def _stop_observers(self) -> None:
        for obs in self._observers:
            try:
                obs.stop()
            except Exception:
                pass
        for obs in self._observers:
            try:
                obs.join(timeout=2.0)
            except Exception:
                pass
        self._observers = []

    def _start_observers(self, config: HotFolderConfig) -> int:
        self._stop_observers()
        if not config.enabled:
            return 0

        unique_dirs: dict[str, Path] = {}
        for rule in config.rules:
            if not rule.enabled:
                continue
            key = _normalize_dir_key(rule.watch_folder)
            if key and key not in unique_dirs:
                unique_dirs[key] = Path(rule.watch_folder)

        if not unique_dirs:
            return 0

        native_observer = Observer()
        native_observer.daemon = True
        native_count = 0
        polling_dirs: list[Path] = []

        for watch_dir in unique_dirs.values():
            if not watch_dir.is_dir():
                self.error_occurred.emit(f"Carpeta vigilada no accesible: {watch_dir}")
                continue
            handler = _HotFolderEventHandler(watch_dir, self._enqueue_path)
            try:
                native_observer.schedule(handler, str(watch_dir), recursive=False)
                native_count += 1
            except Exception:
                polling_dirs.append(watch_dir)

        active_count = 0
        if native_count > 0:
            try:
                native_observer.start()
                self._observers.append(native_observer)
                active_count += native_count
            except Exception as exc:
                polling_dirs.extend(unique_dirs.values())
                self.error_occurred.emit(f"Observer nativo no disponible, usando sondeo: {exc}")

        if polling_dirs:
            poll_observer = PollingObserver(timeout=1.5)
            poll_observer.daemon = True
            poll_count = 0
            for watch_dir in polling_dirs:
                if not watch_dir.is_dir():
                    continue
                handler = _HotFolderEventHandler(watch_dir, self._enqueue_path)
                try:
                    poll_observer.schedule(handler, str(watch_dir), recursive=False)
                    poll_count += 1
                except Exception as exc:
                    self.error_occurred.emit(f"No se pudo vigilar '{watch_dir}': {exc}")
            if poll_count > 0:
                poll_observer.start()
                self._observers.append(poll_observer)
                active_count += poll_count

        return active_count

    def run(self) -> None:
        config = load_hot_folder_config(self._config_path)
        watched_count = self._start_observers(config)
        if config.enabled and watched_count > 0:
            self.status_changed.emit(f"Hot Folder activo ({watched_count} carpeta(s) vigilada(s)).")
        elif not config.enabled:
            self.status_changed.emit("Hot Folder pausado.")

        try:
            while not self._stop_event.is_set():
                if self._reload_event.is_set():
                    self._reload_event.clear()
                    config = load_hot_folder_config(self._config_path)
                    watched_count = self._start_observers(config)
                    if config.enabled and watched_count > 0:
                        self.status_changed.emit(
                            f"Hot Folder actualizado ({watched_count} carpeta(s) vigilada(s))."
                        )
                    elif not config.enabled:
                        self.status_changed.emit("Hot Folder pausado.")
                    else:
                        self.status_changed.emit("Hot Folder sin reglas activas.")

                try:
                    item = self._queue.get(timeout=0.5)
                except queue.Empty:
                    continue

                if item is None:
                    continue

                try:
                    if self._stop_event.is_set():
                        break
                    config = load_hot_folder_config(self._config_path)
                    if not config.enabled:
                        continue
                    if not wait_for_file_stable(item, self._stop_event):
                        continue
                    if self._stop_event.is_set():
                        break

                    self.status_changed.emit(f"Procesando Hot Folder: {item.name}...")
                    entry = process_hot_file(
                        item,
                        config,
                        on_output_created=self._mark_recent_output,
                    )
                    append_hot_folder_log(entry, self._config_path)
                    self.file_processed.emit(entry)
                finally:
                    self._release_pending(item)
        finally:
            self._stop_observers()
