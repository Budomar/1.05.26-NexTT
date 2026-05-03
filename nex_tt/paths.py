"""Пути к каталогу данных приложения (рядом с .exe или корень проекта в режиме разработки)."""

from __future__ import annotations

import sys
from pathlib import Path


def app_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent
