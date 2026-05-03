# -*- coding: utf-8 -*-
"""Одноразовое извлечение классов из next1.51.py (диапазоны строк 1-based inclusive start)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "next1.51.py"
OUT = ROOT / "nex_tt"

# (path, start_line, end_line) end inclusive
RANGES = [
    ("pattern_manager.py", 49, 812),
    ("debug_tools.py", 813, 914),
    ("pdf_parser.py", 915, 2660),
    ("dialogs.py", 2661, 2709),
    ("pdf_page_selector.py", 2710, 3460),
    ("column_selector.py", 3461, 4273),
    ("correspondence_manager.py", 4274, 5118),
    ("meteor_selector.py", 5119, 5695),
    ("interface_builder.py", 5696, 6863),
    ("spec_generator.py", 6864, 7866),
    ("radiator_app_body.py", 7867, 12796),
]


def main() -> None:
    lines = SRC.read_text(encoding="utf-8").splitlines(keepends=True)
    OUT.mkdir(exist_ok=True)
    for name, a, b in RANGES:
        chunk = "".join(lines[a - 1 : b])
        (OUT / name).write_text(chunk, encoding="utf-8")
        print(f"wrote {name} ({b - a + 1} lines)")


if __name__ == "__main__":
    main()
