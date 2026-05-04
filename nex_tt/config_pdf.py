"""Опциональные библиотеки PDF и изображений (PyMuPDF, Pillow, pdfplumber)."""

try:
    import fitz  # PyMuPDF  # noqa: F401
    from PIL import Image, ImageTk  # noqa: F401
    from io import BytesIO  # noqa: F401

    HAS_PDF_LIBS = True
except ImportError:
    print("[WARNING] Библиотеки для миниатюр PDF не установлены")
    HAS_PDF_LIBS = False

try:
    import pdfplumber  # noqa: F401

    HAS_PDFPLUMBER = True
except ImportError:
    HAS_PDFPLUMBER = False
    print("[WARNING] pdfplumber не установлен, PDF функциональность ограничена")
