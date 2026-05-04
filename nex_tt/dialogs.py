"""Простые модальные диалоги Tkinter."""
import tkinter as tk
from tkinter import ttk


class ProgressDialog:
    """Диалог прогресса для загрузки миниатюр"""
    def __init__(self, parent, title, message):
        self.dialog = tk.Toplevel(parent)
        self.dialog.title(title)
        self.dialog.geometry("400x120")
        self.dialog.resizable(False, False)
        self.dialog.transient(parent)
        self.dialog.grab_set()
        
        # Центрирование
        self.dialog.update_idletasks()
        width = self.dialog.winfo_width()
        height = self.dialog.winfo_height()
        x = (self.dialog.winfo_screenwidth() // 2) - (width // 2)
        y = (self.dialog.winfo_screenheight() // 2) - (height // 2)
        self.dialog.geometry(f"{width}x{height}+{x}+{y}")
        
        # Сообщение
        self.message_label = ttk.Label(self.dialog, text=message)
        self.message_label.pack(pady=10)
        
        # Прогресс-бар
        self.progress_bar = ttk.Progressbar(
            self.dialog, 
            mode='determinate', 
            length=350
        )
        self.progress_bar.pack(pady=10)
        
        # Проценты
        self.percent_label = ttk.Label(self.dialog, text="0%")
        self.percent_label.pack(pady=5)
        
        self.dialog.update()
    
    def update(self, percent, message=None):
        """Обновляет прогресс"""
        if message:
            self.message_label.config(text=message)
        self.progress_bar['value'] = percent
        self.percent_label.config(text=f"{percent}%")
        self.dialog.update_idletasks()
    
    def close(self):
        """Закрывает диалог"""
        if self.dialog and self.dialog.winfo_exists():
            self.dialog.destroy()

