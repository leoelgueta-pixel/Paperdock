"""Almacenamiento persistente de escáneres en app_ui/scanners.json."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from urllib.parse import urlparse, urlunparse

from app_paths import ARCHIVO_SCANNERS

SCANNERS_JSON_PATH = str(ARCHIVO_SCANNERS)
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


@dataclass(frozen=True)
class StoredScanner:
    id: str
    name: str
    driver: str
    ip: str = ""
    manual: bool = True


def extract_ipv4(text: str) -> str:
    match = _IPV4_RE.search(text or "")
    return match.group(0) if match else ""


def load_scanners(json_path: str = SCANNERS_JSON_PATH) -> list[StoredScanner]:
    if not os.path.isfile(json_path):
        return []
    try:
        with open(json_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        items = raw.get("scanners", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        result: list[StoredScanner] = []
        for entry in items:
            if not isinstance(entry, dict):
                continue
            dev_id = str(entry.get("id", "")).strip()
            if not dev_id:
                continue
            name = str(entry.get("name", "")).strip() or dev_id
            driver = str(entry.get("driver", "escl")).strip() or "escl"
            ip = str(entry.get("ip", "")).strip() or extract_ipv4(dev_id) or extract_ipv4(name)
            manual = bool(entry.get("manual", True))
            result.append(StoredScanner(id=dev_id, name=name, driver=driver, ip=ip, manual=manual))
        return result
    except Exception:
        return []


def save_scanners(scanners: list[StoredScanner], json_path: str = SCANNERS_JSON_PATH) -> None:
    os.makedirs(os.path.dirname(json_path), exist_ok=True)
    tmp_path = f"{json_path}.tmp"
    payload = {"scanners": [asdict(s) for s in scanners]}
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    os.replace(tmp_path, json_path)


def upsert_scanner(scanner: StoredScanner, json_path: str = SCANNERS_JSON_PATH) -> list[StoredScanner]:
    scanners = load_scanners(json_path)
    norm_id = scanner.id.strip().lower()
    norm_ip = scanner.ip.strip()

    updated: list[StoredScanner] = []
    replaced = False
    for item in scanners:
        same_id = item.id.strip().lower() == norm_id
        same_ip = bool(norm_ip and item.ip.strip() == norm_ip and item.driver.lower() == scanner.driver.lower())
        if same_id or same_ip:
            if not replaced:
                updated.append(scanner)
                replaced = True
        else:
            updated.append(item)

    if not replaced:
        updated.append(scanner)

    save_scanners(updated, json_path)
    return updated


def replace_ip_in_stored_scanner(entry: StoredScanner, new_ip: str) -> StoredScanner:
    """Actualiza la IP dentro del campo `id` (URL eSCL), `name` e `ip`."""
    clean_ip = new_ip.strip()
    old_ip = entry.ip.strip() or extract_ipv4(entry.id) or extract_ipv4(entry.name)

    new_id = entry.id
    if old_ip and old_ip in new_id:
        new_id = new_id.replace(old_ip, clean_ip)
    elif new_id.lower().startswith(("http://", "https://")):
        parsed = urlparse(new_id)
        port = f":{parsed.port}" if parsed.port else ""
        new_id = urlunparse(parsed._replace(netloc=f"{clean_ip}{port}"))

    new_name = entry.name
    if old_ip and old_ip in new_name:
        new_name = new_name.replace(old_ip, clean_ip)
    elif f"({clean_ip})" not in new_name:
        new_name = f"{new_name} ({clean_ip})"

    return StoredScanner(
        id=new_id,
        name=new_name,
        driver=entry.driver,
        ip=clean_ip,
        manual=entry.manual,
    )


def update_scanner_ip(
    old_id: str,
    new_ip: str,
    probed: StoredScanner | None = None,
    json_path: str = SCANNERS_JSON_PATH,
) -> list[StoredScanner]:
    scanners = load_scanners(json_path)
    target_key = old_id.strip().lower()
    updated: list[StoredScanner] = []
    found = False
    for item in scanners:
        if item.id.strip().lower() == target_key:
            updated.append(probed if probed is not None else replace_ip_in_stored_scanner(item, new_ip))
            found = True
        else:
            updated.append(item)

    if not found and probed is not None:
        updated.append(probed)

    save_scanners(updated, json_path)
    return updated


def remove_scanner(scanner_id: str, json_path: str = SCANNERS_JSON_PATH) -> list[StoredScanner]:
    key = scanner_id.strip().lower()
    scanners = [s for s in load_scanners(json_path) if s.id.strip().lower() != key]
    save_scanners(scanners, json_path)
    return scanners
