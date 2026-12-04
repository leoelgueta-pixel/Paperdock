"""Puente QThread entre la interfaz PySide6 y dist_offline/bin/scan_worker.exe."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app_paths import RUTA_SCAN_WORKER, obtener_dir_instalacion
from scanners_store import StoredScanner, extract_ipv4


@dataclass(frozen=True)
class ScannerDevice:
    id: str
    name: str
    driver: str
    ip: str = ""
    manual: bool = False


@dataclass(frozen=True)
class ProbeIpResult:
    exito: bool
    id: str = ""
    nombre: str = ""
    driver: str = "escl"
    ip: str = ""
    error: str = ""


def find_scan_worker_exe(explicit_path: str | None = None) -> str:
    """Localiza scan_worker.exe usando RUTA_SCAN_WORKER y rutas de respaldo."""
    candidates: list[Path] = []
    if explicit_path:
        candidates.append(Path(explicit_path))

    candidates.append(RUTA_SCAN_WORKER)

    base_dir = obtener_dir_instalacion()
    candidates.extend([
        base_dir / "bin" / "scan_worker.exe",
        base_dir / "dist_offline" / "bin" / "scan_worker.exe",
        base_dir / "release_paperdock" / "bin" / "scan_worker.exe",
        base_dir / "scan_worker.exe",
        Path.cwd() / "dist_offline" / "bin" / "scan_worker.exe",
    ])

    for path in candidates:
        if path.is_file():
            return str(path)

    raise FileNotFoundError(
        f"No se encontró scan_worker.exe (esperado en {RUTA_SCAN_WORKER})."
    )


def _subprocess_kwargs() -> dict:
    kwargs: dict = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return kwargs


def parse_scanner_list_json(raw_stdout: str) -> list[ScannerDevice]:
    """Parsea la salida JSON de `scan_worker.exe --list`."""
    text = raw_stdout.strip()
    if not text:
        return []
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError("La salida de --list no es una lista JSON válida.")

    devices: list[ScannerDevice] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        dev_id = str(item.get("id", "")).strip()
        name = str(item.get("name", "")).strip()
        driver = str(item.get("driver", "")).strip()
        if dev_id:
            ip = extract_ipv4(dev_id) or extract_ipv4(name)
            devices.append(ScannerDevice(id=dev_id, name=name or dev_id, driver=driver, ip=ip, manual=False))
    return devices


def parse_probe_ip_json(raw_stdout: str) -> ProbeIpResult:
    """Parsea la salida JSON de `scan_worker.exe --probe-ip <ip>`."""
    text = raw_stdout.strip()
    if not text:
        return ProbeIpResult(exito=False, error="Respuesta vacía de scan_worker.exe.")
    data = json.loads(text)
    if not isinstance(data, dict):
        return ProbeIpResult(exito=False, error="Formato JSON inesperado en --probe-ip.")

    exito = bool(data.get("exito", False))
    if not exito:
        return ProbeIpResult(
            exito=False,
            error=str(data.get("error", "No se pudo conectar al escáner en esa IP.")),
        )

    return ProbeIpResult(
        exito=True,
        id=str(data.get("id", "")).strip(),
        nombre=str(data.get("nombre", "")).strip(),
        driver=str(data.get("driver", "escl")).strip() or "escl",
        ip=str(data.get("ip", "")).strip(),
    )


def probe_scanner_ip(ip: str, worker_path: str | None = None) -> ProbeIpResult:
    """Ejecuta `scan_worker.exe --probe-ip <ip>` de forma síncrona."""
    exe_path = find_scan_worker_exe(worker_path)
    proc = subprocess.run([exe_path, "--probe-ip", ip.strip()], **_subprocess_kwargs())
    stdout_text = proc.stdout.strip()
    if stdout_text:
        try:
            return parse_probe_ip_json(stdout_text)
        except json.JSONDecodeError:
            pass
    err = proc.stderr.strip() or stdout_text or f"Código de salida {proc.returncode}"
    return ProbeIpResult(exito=False, error=err)


def merge_scanners(saved: list[StoredScanner], detected: list[ScannerDevice]) -> list[ScannerDevice]:
    """Combina escáneres guardados en scanners.json y detectados por --list sin duplicar por ID/IP."""
    merged: list[ScannerDevice] = []
    seen_ids: set[str] = set()
    seen_escl_ips: set[str] = set()

    for s in saved:
        norm_id = s.id.strip().lower()
        norm_ip = s.ip.strip()
        if not norm_id or norm_id in seen_ids:
            continue
        seen_ids.add(norm_id)
        if s.driver.strip().lower() == "escl" and norm_ip:
            seen_escl_ips.add(norm_ip)
        merged.append(
            ScannerDevice(
                id=s.id,
                name=s.name,
                driver=s.driver,
                ip=norm_ip,
                manual=s.manual,
            )
        )

    for d in detected:
        norm_id = d.id.strip().lower()
        norm_ip = (d.ip or extract_ipv4(d.id) or extract_ipv4(d.name)).strip()
        if not norm_id or norm_id in seen_ids:
            continue
        if d.driver.strip().lower() == "escl" and norm_ip and norm_ip in seen_escl_ips:
            continue
        seen_ids.add(norm_id)
        if d.driver.strip().lower() == "escl" and norm_ip:
            seen_escl_ips.add(norm_ip)
        merged.append(
            ScannerDevice(
                id=d.id,
                name=d.name,
                driver=d.driver,
                ip=norm_ip,
                manual=d.manual,
            )
        )

    return merged


def build_scan_command(
    worker_exe: str,
    device_id: str,
    source_mode: str,
    dpi: int,
    out_dir: str,
    driver: str = "",
) -> list[str]:
    """Construye los argumentos CLI exactos aceptados por scan_worker.exe --scan."""
    normalized_source = source_mode.strip().lower()
    if normalized_source == "duplex":
        cli_source = "feeder"
        cli_duplex = "true"
    elif normalized_source == "feeder":
        cli_source = "feeder"
        cli_duplex = "false"
    else:
        cli_source = "glass"
        cli_duplex = "false"

    cmd = [
        worker_exe,
        "--scan",
        "--device",
        device_id,
        "--source",
        cli_source,
        "--duplex",
        cli_duplex,
        "--dpi",
        str(int(dpi)),
        "--out",
        out_dir,
    ]

    normalized_driver = driver.strip().lower()
    if normalized_driver in ("wia", "twain", "escl"):
        cmd.extend(["--driver", normalized_driver])

    return cmd


class ScannerListThread(QThread):
    """Hilo QThread que ejecuta `scan_worker.exe --list` y parsea el JSON resultante."""

    devices_loaded = Signal(list)
    error_occurred = Signal(str)

    def __init__(self, worker_path: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self.worker_path = worker_path

    def run(self) -> None:
        try:
            exe_path = find_scan_worker_exe(self.worker_path)
            proc = subprocess.run([exe_path, "--list"], **_subprocess_kwargs())
            if proc.returncode != 0:
                err = proc.stderr.strip() or f"Código de salida {proc.returncode}"
                self.error_occurred.emit(f"Error al listar escáneres: {err}")
                return

            devices = parse_scanner_list_json(proc.stdout)
            self.devices_loaded.emit(devices)
        except Exception as exc:
            self.error_occurred.emit(f"No se pudieron listar los escáneres: {exc}")


class ScannerProbeThread(QThread):
    """Hilo QThread que ejecuta `scan_worker.exe --probe-ip <ip>` sin bloquear la UI."""

    probe_finished = Signal(object)  # ProbeIpResult

    def __init__(self, ip: str, worker_path: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self.ip = ip.strip()
        self.worker_path = worker_path

    def run(self) -> None:
        try:
            res = probe_scanner_ip(self.ip, worker_path=self.worker_path)
        except Exception as exc:
            res = ProbeIpResult(exito=False, error=f"Error al probar IP: {exc}")
        self.probe_finished.emit(res)


class ScanWorkerThread(QThread):
    """Hilo QThread que ejecuta `scan_worker.exe --scan` con los parámetros elegidos."""

    scan_finished = Signal(list, str)  # (png_paths, color_mode)
    error_occurred = Signal(str)

    def __init__(
        self,
        device_id: str,
        source_mode: str,
        dpi: int,
        color_mode: str,
        out_dir: str,
        driver: str = "",
        worker_path: str | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.device_id = device_id
        self.source_mode = source_mode
        self.dpi = dpi
        self.color_mode = color_mode
        self.out_dir = out_dir
        self.driver = driver
        self.worker_path = worker_path

    def run(self) -> None:
        try:
            exe_path = find_scan_worker_exe(self.worker_path)
            os.makedirs(self.out_dir, exist_ok=True)
            cmd = build_scan_command(
                worker_exe=exe_path,
                device_id=self.device_id,
                source_mode=self.source_mode,
                dpi=self.dpi,
                out_dir=self.out_dir,
                driver=self.driver,
            )

            proc = subprocess.run(cmd, **_subprocess_kwargs())
            if proc.returncode != 0:
                err = proc.stderr.strip() or proc.stdout.strip() or f"Código de salida {proc.returncode}"
                self.error_occurred.emit(f"Error al escanear: {err}")
                return

            png_files: list[str] = []
            stdout_text = proc.stdout.strip()
            if stdout_text:
                try:
                    payload = json.loads(stdout_text)
                    files = payload.get("files") if isinstance(payload, dict) else None
                    if isinstance(files, list):
                        png_files = [str(p) for p in files if os.path.isfile(str(p))]
                except json.JSONDecodeError:
                    png_files = []

            if not png_files:
                png_files = sorted(
                    os.path.join(self.out_dir, name)
                    for name in os.listdir(self.out_dir)
                    if name.lower().endswith(".png")
                )

            if not png_files:
                self.error_occurred.emit(
                    "El escáner finalizó sin generar páginas PNG. Verifica el papel o la conexión."
                )
                return

            self.scan_finished.emit(png_files, self.color_mode)
        except Exception as exc:
            self.error_occurred.emit(f"Fallo durante el escaneo: {exc}")
