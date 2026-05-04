"""Точка входа NexTT (тонкая обёртка для запуска и PyInstaller)."""
import sys
import traceback

import tkinter as tk
from tkinter import messagebox

from nex_tt.radiator_app import RadiatorApp


if __name__ == "__main__":
    try:
        root = tk.Tk()
        app = RadiatorApp(root)
        root.mainloop()
    except Exception as e:
        error_msg = f"Ошибка при запуске приложения: {e}\n{traceback.format_exc()}"
        print(error_msg)
        messagebox.showerror("Ошибка", f"Не удалось запустить приложение: {e}")
        sys.exit(1)
