"""Rutas de datos de usuario (%APPDATA%\\PaperDock), configuración y binarios."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "PaperDock"


def obtener_dir_datos_usuario() -> Path:
    """Devuelve %APPDATA%\\PaperDock en Windows (con escritura garantizada sin ser Admin)."""
    base_appdata = os.environ.get("APPDATA")
    if base_appdata:
        ruta = Path(base_appdata) / APP_NAME
    else:
        ruta = Path.home() / f".{APP_NAME.lower()}"

    ruta.mkdir(parents=True, exist_ok=True)
    return ruta


def obtener_dir_instalacion() -> Path:
    """Devuelve la carpeta donde reside PaperDock.exe (o la raíz del proyecto en desarrollo)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


DIR_DATOS = obtener_dir_datos_usuario()
ARCHIVO_SCANNERS = DIR_DATOS / "scanners.json"
ARCHIVO_WORKSPACES = DIR_DATOS / "workspaces.json"
ARCHIVO_CONFIG = DIR_DATOS / "config.json"
ARCHIVO_HOT_FOLDER = DIR_DATOS / "hot_folder.json"
ARCHIVO_PLANTILLAS_ZONALES = DIR_DATOS / "zonal_templates.json"
ARCHIVO_SMTP = DIR_DATOS / "smtp_config.json"

DIR_BASE = obtener_dir_instalacion()
RUTA_SCAN_WORKER = (
    DIR_BASE / "bin" / "scan_worker.exe"
    if getattr(sys, "frozen", False)
    else DIR_BASE / "dist_offline" / "bin" / "scan_worker.exe"
)
RUTA_ICONO = (
    DIR_BASE / "paperdock.ico"
    if getattr(sys, "frozen", False)
    else DIR_BASE / "build" / "paperdock.ico"
)


def obtener_ruta_icono() -> Path | None:
    """Resuelve paperdock.ico tanto en modo desarrollo como dentro de release_paperdock/."""
    candidatos = [RUTA_ICONO]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidatos.extend([exe_dir / "paperdock.ico", exe_dir / "_internal" / "paperdock.ico"])
    else:
        candidatos.append(Path(__file__).resolve().parent.parent / "build" / "paperdock.ico")

    for ruta in candidatos:
        if ruta.is_file():
            return ruta
    return None


def migrar_datos_antiguos(
    dir_datos: Path | None = None,
    legacy_dirs: list[Path] | None = None,
) -> list[Path]:
    """Migra scanners.json y workspaces.json antiguos a %APPDATA%\\PaperDock si aún no existen ahí."""
    destino_base = dir_datos or obtener_dir_datos_usuario()
    destino_base.mkdir(parents=True, exist_ok=True)

    if legacy_dirs is None:
        candidatos: list[Path] = [Path(__file__).resolve().parent]
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).resolve().parent
            candidatos.extend([exe_dir, exe_dir / "_internal"])
        legacy_dirs = candidatos

    migrados: list[Path] = []
    for nombre in ("scanners.json", "workspaces.json"):
        destino = destino_base / nombre
        if destino.exists():
            continue
        for origen_dir in legacy_dirs:
            origen = origen_dir / nombre
            if origen.is_file() and origen.resolve() != destino.resolve():
                shutil.copy2(origen, destino)
                migrados.append(destino)
                break

    return migrados
