#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Настройки сортировщика: выбранная пользователем папка назначения."""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_SETTINGS_PATH = Path.home() / "Library" / "Application Support" / "PhotoSorterElit" / "settings.json"


def load_settings(path: Path = DEFAULT_SETTINGS_PATH) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(path: Path, settings: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")


def resolve_destination(settings: dict, fallback: Path) -> Path:
    """Папка пользователя, если существует, иначе папка по умолчанию."""
    saved = str(settings.get("destination") or "").strip()
    if saved and Path(saved).is_dir():
        return Path(saved)
    return Path(fallback)
