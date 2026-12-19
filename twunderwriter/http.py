"""Small HTTP helper with a disk cache, so repeated lookups are instant and
the app keeps working on data already downloaded."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import requests

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
HEADERS = {"User-Agent": "Mozilla/5.0 (taiwan-property-underwriter; student portfolio project)"}


class SourceError(RuntimeError):
    """A data source could not be reached or answered unexpectedly."""


def _key(url: str, params: dict | None) -> Path:
    raw = url + json.dumps(params or {}, sort_keys=True)
    return CACHE_DIR / hashlib.sha1(raw.encode()).hexdigest()


def get_json(url: str, params: dict | None = None, max_age_days: float = 7, timeout: int = 20) -> dict:
    path = _key(url, params).with_suffix(".json")
    if path.exists() and time.time() - path.stat().st_mtime < max_age_days * 86400:
        return json.loads(path.read_text())
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        if path.exists():                       # stale cache beats nothing
            return json.loads(path.read_text())
        raise SourceError(f"{url} → {e}") from e
    path.write_text(json.dumps(data))
    return data


def get_file(url: str, suffix: str, max_age_days: float = 30, timeout: int = 120) -> Path | None:
    """Download a file once and keep it. Returns None on 404."""
    path = _key(url, None).with_suffix(suffix)
    if path.exists() and time.time() - path.stat().st_mtime < max_age_days * 86400:
        return path
    try:
        with requests.get(url, headers=HEADERS, timeout=timeout, stream=True) as r:
            if r.status_code == 404:
                return None
            r.raise_for_status()
            tmp = path.with_suffix(suffix + ".part")
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
            tmp.replace(path)
    except requests.RequestException as e:
        if path.exists():
            return path
        raise SourceError(f"{url} → {e}") from e
    return path
