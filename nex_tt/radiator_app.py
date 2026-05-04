"""Главное окно приложения NexTT."""
from __future__ import annotations

import gc
import json
import os
import queue
import re
import subprocess
import sys
import threading
import traceback
import platform
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

import chardet
import pandas as pd
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from spec_normalizer import SpecNormalizer

from nex_tt.column_selector import ColumnSelector
from nex_tt.correspondence_manager import CorrespondenceManager
from nex_tt.debug_tools import DebugTools
from nex_tt.dialogs import ProgressDialog
from nex_tt.interface_builder import InterfaceBuilder
from nex_tt.meteor_selector import MeteorSelector
from nex_tt.paths import app_base_dir
from nex_tt.pdf_parser import PDFParser
from nex_tt.pdf_page_selector import PdfPageSelector
from nex_tt.pattern_manager import PatternManager
from nex_tt.spec_generator import SpecGenerator


class RadiatorApp:
    def __init__(self, root):
        """
        Инициализация главного окна программы
        """
        self.root = root
        # --- ПОЛНОСТЬЮ СКРЫВАЕМ ОКНО ДО НАСТРОЙКИ ---
        self.root.withdraw()  # Скрываем сразу
        # --- Добавляем атрибут для хранения пути к последнему загруженному файлу ---
        self.last_loaded_foreign_spec_path = None
        self.tooltip = None
        self.log_window = None  # Инициализируем как None
        # Устанавливаем заголовок окна
        self.root.title("NexTT 1.8")
        self.correspondence_manager = None
        self._modal_window_open = False
        # --- ДОБАВЛЯЕМ КОНСТАНТУ ПОРОГА СТРАНИЦ ---
        self.PDF_PAGE_THRESHOLD = 10  # Если PDF больше 10 страниц - показывать диалог выбора
        try:
            icon_path = self.resource_path("icon.ico")
            self.root.iconbitmap(icon_path)
        except Exception as e:
            print(f"Не удалось установить иконку: {e}")
        self.pattern_manager = PatternManager()
        self.debug_tools = DebugTools(self.root, self.pattern_manager)
        self._window_sizes = {}
        # По умолчанию подсказки включены
        self.show_tooltips_var = tk.BooleanVar(value=False)
        # === ИЗМЕНЕНИЕ: Создаем построитель интерфейса ===
        self.interface_builder = InterfaceBuilder(self.root, self)
        self.logo_image = None  # Для хранения ссылки на изображение логотипа
        self.logo_label = None  # Для хранения ссылки на виджет с логотипом
        self.logo_text = None   # Для хранения ссылки на текстовую заглушку
        # Настройка стилей через построитель интерфейса
        self.interface_builder.setup_styles()
        # Инициализация переменных
        self.connection_var = tk.StringVar(value="VK-правое")
        self.connection_radio_buttons = []
        self.radiator_type_var = tk.StringVar(value="10")
        self.last_type_per_connection = {
            "VK-правое": "10",
            "VK-левое": "10",
            "K-боковое": "10"
        }
        self.bracket_var = tk.StringVar(value="Настенные кронштейны")
        self.radiator_discount_var = tk.StringVar(value="0")
        self.bracket_discount_var = tk.StringVar(value="0")
        self.entry_values = {}
        self.entries = {}
        # Подписываем переменные скидок на обработчик пересчёта
        self.radiator_discount_var.trace_add("write", self.update_preview_on_discount_change)
        self.bracket_discount_var.trace_add("write", self.update_preview_on_discount_change)
        # === 🔥 КРИТИЧЕСКИ ВАЖНО: Инициализация window_position_var ДО создания интерфейса ===
        self.window_position_var = tk.BooleanVar(value=True)  # True = окно сверху, False = окно снизу
        self.manual_window_x = None  # ← НОВОЕ: ручная X-координата
        self.manual_window_y = None  # ← НОВОЕ: ручная Y-координата

        # ← НОВОЕ: загружаем настройки из единого файла settings.json
        # ЭТОТ БЛОК ДОЛЖЕН БЫТЬ ВЫПОЛНЕН ДО setup_window_geometry()
        base_path = str(app_base_dir())
        settings_path = os.path.join(base_path, "settings.json")
        
        if os.path.exists(settings_path):
            try:
                with open(settings_path, "r", encoding="utf-8") as f:
                    settings = json.load(f)
                    
                    # Загружаем режим окна
                    if "window_position" in settings:
                        window_settings = settings["window_position"]
                        position_mode = window_settings.get("mode", "top")
                        
                        if position_mode == "bottom":
                            self.window_position_var.set(False)
                            
                            # Загружаем координаты
                            x_val = window_settings.get("manual_x")
                            y_val = window_settings.get("manual_y")
                            
                            if isinstance(x_val, int):
                                self.manual_window_x = x_val
                            if isinstance(y_val, int) and y_val >= 0:
                                self.manual_window_y = y_val
            except Exception as e:
                print(f"Не удалось загрузить настройки из settings.json: {e}")

        # Загрузка данных
        self.load_data()
        # self.load_correspondence_dict()
        # === ИЗМЕНЕНИЕ: Создание интерфейса через построитель ===
        self.interface_builder.create_main_interface()
        self.update_radiator_types()
        self.interface_builder.show_selected_matrix()
        # === ИЗМЕНЕНИЕ: Комплексная настройка геометрии окна ===
        # Теперь, когда настройки загружены, можно корректно настроить геометрию
        self.interface_builder.setup_window_geometry()
        self.tooltip = None
        # Обработчик закрытия окна
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._preview_window = None  # Добавляем атрибут для хранения ссылки на окно предпросмотра
        # --- ПОКАЗЫВАЕМ ОКНО ТОЛЬКО ПОСЛЕ ПОЛНОЙ НАСТРОЙКИ ---
        # Принудительно обновляем геометрию
        self.root.update_idletasks()
        self.spec_generator = SpecGenerator(self)

    def _log_debug(self, message: str, data: dict = None, level: str = "DEBUG"):
        """Упрощенное логирование для отладки"""
        timestamp = datetime.now().strftime('%H:%M:%S.%f')[:-3]
        print(f"[{timestamp}][{level}] {message}")
        if data:
            import json
            try:
                print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
            except:
                print(data)

    def refresh_matrix(self):
        """Обновляет матрицу - вызывает метод построителя"""
        self.interface_builder.show_selected_matrix()

    def toggle_tooltips(self):
        """Включает/выключает подсказки при наведении"""
        if self.show_tooltips_var.get():
            # Включаем подсказки - обработчики уже привязаны
            pass
        else:
            # Выключаем подсказки - скрываем текущую, если есть
            self.hide_tooltip_on_leave()
            
    def find_laggar_by_meteor_art(self, meteor_art: str) -> Tuple[Optional[str], Optional[str]]:
        """
        Преобразует артикул METEOR (77246xxxxx) в артикул LaggarTT (77247xxxxx)
        и проверяет его наличие в матрице.
        Возвращает (артикул, наименование) или (None, None), если не найдено.
        """
        if not isinstance(meteor_art, str):
            return None, None

        # Убираем всё, кроме цифр
        clean_art = re.sub(r'\D', '', meteor_art)
        if len(clean_art) != 10 or not clean_art.startswith('77246'):
            return None, None

        # Заменяем пятый символ '6' → '7'
        laggar_art = clean_art[:4] + '7' + clean_art[5:]

        # Ищем в едином DataFrame
        mask = self.radiators_df['Артикул'].astype(str).str.strip() == laggar_art
        match = self.radiators_df[mask]
        if not match.empty:
            product = match.iloc[0]
            return str(product['Артикул']).strip(), str(product['Наименование'])
        return None, None

    def load_foreign_spec_from_path(self, file_path: str):
        """
        Загружает данные из иной спецификации по прямому пути.
        Используется для единой кнопки загрузки.
        """
        try:
            _, file_extension = os.path.splitext(file_path)
            file_extension = file_extension.lower()

            df = None
            if file_extension in ['.xlsx', '.xls', '.xlsm']:
                if file_extension in ['.xlsx', '.xlsm']:
                    engine = 'openpyxl'
                else:
                    try:
                        import xlrd
                        engine = 'xlrd'
                    except ImportError:
                        messagebox.showerror("Ошибка",
                             "Для чтения .xls файлов требуется библиотека xlrd.\n"
                             "Установите её командой: pip install xlrd")
                        return
                df = pd.read_excel(file_path, header=None, engine=engine)
            elif file_extension == '.ods':
                try:
                    import odf
                    df = pd.read_excel(file_path, header=None, engine='odf')
                except ImportError:
                    messagebox.showerror("Ошибка",
                         "Для чтения .ods файлов требуется библиотека odfpy.\n"
                         "Установите её командой: pip install odfpy")
                    return
            elif file_extension in ['.csv', '.tsv', '.txt']:
                try:
                    with open(file_path, 'rb') as f:
                        raw_data = f.read()
                    result = chardet.detect(raw_data)
                    encoding = result['encoding'] if result['encoding'] else 'utf-8'

                    with open(file_path, 'r', encoding=encoding, errors='ignore') as f:
                        first_line = f.readline()
                    if '\t' in first_line:
                        sep = '\t'
                    elif ';' in first_line:
                        sep = ';'
                    elif ',' in first_line:
                        sep = ','
                    else:
                        sep = None

                    df = pd.read_csv(file_path, sep=sep, header=None, encoding=encoding,
                                     on_bad_lines='skip', engine='python')
                except Exception as e:
                    messagebox.showerror("Ошибка",
                        f"Не удалось прочитать текстовый файл:\n{str(e)}")
                    return
            else:
                messagebox.showerror("Ошибка", f"Неподдерживаемый формат файла: {file_extension}")
                return

            if df is None or df.empty:
                messagebox.showerror("Ошибка", "Файл пуст или не удалось прочитать")
                return

            # 🔥 ПРОВЕРКА: Является ли файл спецификацией LaggarTT?
            if self._is_laggar_specification(df):
                print("[INFO] Обнаружена спецификация LaggarTT. Прямой импорт артикулов.")
                self._process_laggar_specification(df, file_path)
                return

            # Если не LaggarTT — передаём в стандартный обработчик чужих спецификаций из next1.43
            print("[INFO] Обработка как чужой спецификации (парсинг названий)")
            self._process_foreign_specification(df, file_path)

        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось загрузить файл:\n{str(e)}")
            print(f"Ошибка загрузки: {traceback.format_exc()}")

    def load_pdf_spec_from_path(self, file_path: str):
        """
        Загружает данные из PDF файла по прямому пути.
        Используется для единой кнопки загрузки.
        """
        # Просто вызываем существующий метод load_pdf_spec, но с переданным путем
        # Нужно модифицировать load_pdf_spec, чтобы он принимал путь параметром
        
        # Сохраняем путь для использования
        self._pending_pdf_path = file_path
        # Вызываем существующий метод (он откроет диалог, но мы его модифицируем ниже)
        self.load_pdf_spec()

    def hide_header_tooltip(self):
        """Скрывает подсказку"""
        if self.tooltip:
            self.tooltip.destroy()
            self.tooltip = None

    def setup_styles(self):
        """Настройка стилей - вызывает метод построителя"""
        self.interface_builder.setup_styles()    
  
    def _toggle_all_pages(self, all_var, range_entry):
        """Включает/выключает поле ввода диапазона"""
        if all_var.get():
            range_entry.config(state="disabled")
        else:
            range_entry.config(state="normal")
    
    def _set_page_range(self, entry_widget, start, end):
        """Устанавливает диапазон страниц в поле ввода"""
        entry_widget.delete(0, tk.END)
        entry_widget.insert(0, f"{start}-{end}")
    
    def _parse_page_range(self, range_str, total_pages):
        """
        Парсит строку диапазона страниц (например: "1-5, 7, 9-12")
        Возвращает список номеров страниц
        """
        pages = []
        parts = range_str.split(',')
        
        for part in parts:
            part = part.strip()
            if '-' in part:
                # Диапазон
                try:
                    start, end = part.split('-')
                    start = int(start.strip())
                    end = int(end.strip())
                    
                    if 1 <= start <= total_pages and 1 <= end <= total_pages and start <= end:
                        pages.extend(range(start, end + 1))
                    else:
                        return None
                except:
                    return None
            else:
                # Одиночная страница
                try:
                    page = int(part)
                    if 1 <= page <= total_pages:
                        pages.append(page)
                    else:
                        return None
                except:
                    return None
        
        # Удаляем дубликаты и сортируем
        return sorted(list(set(pages)))

    def load_pdf_spec(self, file_path: str = None):
        """
        Загружает данные из PDF файла.
        Если file_path передан - использует его, иначе открывает диалог выбора.
        """
        if file_path is None:
            file_path = filedialog.askopenfilename(filetypes=[("PDF Files", "*.pdf")])
            if not file_path:
                return

        result_queue = queue.Queue()
        progress = None

        def get_page_count(pdf_path):
            """Вспомогательная функция для получения количества страниц"""
            try:
                import PyPDF2
                with open(pdf_path, 'rb') as file:
                    pdf_reader = PyPDF2.PdfReader(file)
                    return len(pdf_reader.pages)
            except ImportError:
                try:
                    import pdfplumber
                    with pdfplumber.open(pdf_path) as pdf:
                        return len(pdf.pages)
                except ImportError:
                    return None
        
        def pdf_worker():
            nonlocal progress
            try:
                # ШАГ 1: Получаем количество страниц
                total_pages = get_page_count(file_path)
                
                # Если не удалось получить количество страниц, продолжаем как раньше
                if total_pages is None:
                    print("[INFO] Не удалось определить количество страниц, продолжаем стандартную обработку")
                    pages_to_process = None
                    # Создаем прогресс-бар
                    progress = ProgressDialog(self.root, "Загрузка PDF", "Начинаю анализ PDF-файла...")
                else:
                    print(f"[INFO] PDF содержит {total_pages} страниц")
                    
                    # Если страниц больше порога - показываем диалог выбора
                    if total_pages > self.PDF_PAGE_THRESHOLD:
                        # Используем новый модуль для выбора страниц
                        selector = PdfPageSelector(
                            parent=self.root,
                            total_pages=total_pages,
                            pdf_path=file_path,
                            title="Выбор страниц PDF"
                        )
                        pages_to_process = selector.show()
                        
                        if pages_to_process is None:
                            # Пользователь отменил
                            result_queue.put(("cancelled", None, None))
                            return
                        
                        print(f"[INFO] Выбрано страниц для обработки: {len(pages_to_process)}")
                        
                        # Создаем прогресс-бар для основной обработки
                        progress = ProgressDialog(self.root, "Обработка PDF", 
                                                    f"Обработка {len(pages_to_process)} страниц...")
                    else:
                        # Обрабатываем все страницы (мало страниц)
                        pages_to_process = None
                        # Создаем прогресс-бар
                        progress = ProgressDialog(self.root, "Загрузка PDF", "Начинаю анализ PDF-файла...")
                
                # Обновляем прогресс
                def update_progress(current_page: int, total_pages: int):
                    percent = int((current_page / total_pages) * 100)
                    msg = f"Обработка страницы {current_page} из {total_pages} ({percent}%)"
                    self.root.after(0, lambda: progress.update(percent, msg) if progress and progress.dialog.winfo_exists() else None)

                # ШАГ 2: Парсинг PDF с учетом выбранных страниц - ИСПОЛЬЗУЕМ КЛАСС НАПРЯМУЮ
                parser = PDFParser(progress_callback=update_progress)
                
                # Передаем страницы для обработки в парсер
                if pages_to_process:
                    df = parser.parse_to_dataframe(file_path, pages=pages_to_process)
                else:
                    df = parser.parse_to_dataframe(file_path)
                    
                result_queue.put(("success", df, file_path))
                
            except Exception as e:
                result_queue.put(("error", str(e), traceback.format_exc()))
            finally:
                # Закрываем прогресс-бар в конце
                if progress and hasattr(progress, 'dialog') and progress.dialog.winfo_exists():
                    progress.close()

        def check_result():
            try:
                status, data, extra = result_queue.get_nowait()
                
                # Закрываем прогресс-бар если он еще открыт
                if progress and hasattr(progress, 'dialog') and progress.dialog.winfo_exists():
                    progress.close()

                if status == "success":
                    df = data
                    if df.empty:
                        messagebox.showwarning("PDF", "PDF-файл не содержит данных или не удалось распарсить.")
                        return

                    # 🔥 ФИЛЬТРАЦИЯ: оставляем только радиаторы
                    filtered_rows = []
                    for idx, row in df.iterrows():
                        full_text = ' '.join(str(cell) for cell in row if pd.notna(cell))
                        if self._is_radiator_row_loose(full_text):
                            filtered_rows.append(row)

                    if not filtered_rows:
                        messagebox.showwarning("Предупреждение", "В PDF не найдено строк, похожих на радиаторы.")
                        return

                    df_filtered = pd.DataFrame(filtered_rows, columns=df.columns)
                    df_filtered.columns = [f"Col_{i}" for i in range(len(df_filtered.columns))]

                    self.last_loaded_foreign_spec_path = extra
                    name_col_idx, qty_col_idx = self.select_columns_interactive(df_filtered, extra)
                    if name_col_idx is None or qty_col_idx is None:
                        return

                    self._process_parsed_pdf_data(df_filtered, name_col_idx, qty_col_idx)
                
                elif status == "cancelled":
                    # Пользователь отменил выбор страниц
                    print("[INFO] Обработка PDF отменена пользователем")
                    return

                elif status == "error":
                    messagebox.showerror("Ошибка PDF", f"Не удалось загрузить PDF:\n{data}")
                    self.log_error(f"Ошибка загрузки PDF: {extra}")

            except queue.Empty:
                self.root.after(100, check_result)

        thread = threading.Thread(target=pdf_worker, daemon=True)
        thread.start()
        self.root.after(100, check_result)

    def _process_parsed_pdf_data(self, df, name_col_idx, qty_col_idx):
        """
        Обрабатывает распарсенные данные из PDF.
        🔥 НОВОЕ: проверяет флаг is_article_column.
        Если True — сразу заполняет матрицу (как _process_laggar_specification).
        Если False — парсит названия и открывает таблицу соответствия.
        """
        # 🔥 Проверяем, не артикулы ли это
        is_article_column = False
        if hasattr(self, '_last_column_selection_result') and self._last_column_selection_result:
            is_article_column = self._last_column_selection_result.get('is_article_column', False)
        
        print(f"[PDF_PROCESS] is_article_column = {is_article_column}")
        
        if is_article_column:
            # Режим прямого импорта артикулов — сразу в матрицу
            print("[PDF_PROCESS] Режим прямого импорта артикулов LaggarTT из PDF")
            self._process_article_import_to_matrix(df, name_col_idx, qty_col_idx)
            return
        
        # ========== ОБЫЧНЫЙ РЕЖИМ: парсинг названий ==========
        print("[PDF_PROCESS] Режим парсинга названий радиаторов из PDF")
        
        # Создаём нормализатор для использования
        normalizer = SpecNormalizer(debug=True)
        
        # Используем словарь для суммирования количеств одинаковых названий
        name_to_qty = {}
        name_to_full_text = {}
        skipped_empty = 0
        skipped_zero_qty = 0

        for i, (index, row) in enumerate(df.iterrows()):
            if name_col_idx < len(row) and qty_col_idx < len(row):
                original_name = row.iloc[name_col_idx]
                qty_str = row.iloc[qty_col_idx]
            else:
                continue

            original_name_str = str(original_name).strip() if original_name is not None else ""
            qty_str_safe = str(qty_str).strip() if qty_str is not None else ""
            
            # Пропускаем явно пустые строки
            if not original_name_str:
                skipped_empty += 1
                continue

            try:
                qty = self.spec_generator.parse_quantity(qty_str_safe)
            except (ValueError, TypeError):
                qty = 0

            if qty <= 0:
                skipped_zero_qty += 1
                continue
            
            # Суммируем дубликаты
            if original_name_str in name_to_qty:
                old_qty = name_to_qty[original_name_str]
                new_qty = old_qty + qty
                name_to_qty[original_name_str] = new_qty
                print(f"[PDF_PROCESS] ДУБЛИКАТ #{i+1}: '{original_name_str[:60]}...' было {old_qty} + {qty} = {new_qty}")
            else:
                name_to_qty[original_name_str] = qty
                name_to_full_text[original_name_str] = ' '.join(str(cell) for cell in row if pd.notna(cell)).strip()
                print(f"[PDF_PROCESS] НОВЫЙ #{i+1}: '{original_name_str[:60]}...' qty={qty}")
        
        print(f"\n[PDF_PROCESS] ИТОГИ СБОРА:")
        print(f"[PDF_PROCESS]   Уникальных названий: {len(name_to_qty)}")
        print(f"[PDF_PROCESS]   Пропущено пустых: {skipped_empty}")
        print(f"[PDF_PROCESS]   Пропущено нулевых: {skipped_zero_qty}")
        print(f"[PDF_PROCESS]   Общее количество (суммированное): {sum(name_to_qty.values())}")

        # Формируем данные для таблицы соответствия
        data_for_table = []
        total_processed = 0
        total_found = 0
        total_not_found = 0
        
        for name_key, qty in name_to_qty.items():
            total_processed += 1
            original_name_str = name_key
            full_text_for_parsing = name_to_full_text.get(name_key, original_name_str)
            
            meteor_art = None
            meteor_name = None
            source = "Ожидает ручного подбора"
            match_confidence = 0
            
            # ПРИОРИТЕТ 1: Используем новый нормализатор
            parsed = normalizer.normalize_and_extract(full_text_for_parsing if full_text_for_parsing else original_name_str)
            
            if parsed.recognized and parsed.confidence >= 0.5:
                meteor_art, meteor_name = self.find_meteor_analog(
                    parsed.connection, parsed.rad_type, parsed.height, parsed.length
                )
                
                # Запасной вариант для универсальных типов
                if not meteor_art and parsed.connection == "VK-левое" and parsed.rad_type in ('20', '21', '22'):
                    print(f"[PDF_PROCESS]   Тип {parsed.rad_type} универсальный → пробую VK-правое")
                    meteor_art, meteor_name = self.find_meteor_analog(
                        "VK-правое", parsed.rad_type, parsed.height, parsed.length
                    )
                    if meteor_art:
                        parsed.connection = "VK-правое"
                
                if meteor_art:
                    total_found += 1
                    base_conf = parsed.confidence * 100
                    match_confidence = min(base_conf, 100)
                    source = f"Авто ({parsed.source}, увер.{int(match_confidence)}%)"
                    if parsed.brand:
                        source += f" [{parsed.brand}]"
                else:
                    total_not_found += 1

            # ПРИОРИТЕТ 2: Сохранённые паттерны
            if not meteor_art:
                search_text = full_text_for_parsing if full_text_for_parsing and len(full_text_for_parsing) > len(original_name_str) else original_name_str
                pattern_match = self.pattern_manager.find_match(search_text)
                if not pattern_match:
                    pattern_match = self.pattern_manager.find_match(original_name_str)
                
                if pattern_match:
                    conn = pattern_match['connection']
                    rt = pattern_match['rad_type']
                    h = pattern_match['height']
                    l = pattern_match['length']
                    meteor_art, meteor_name = self.find_meteor_analog(conn, rt, h, l)
                    if meteor_art:
                        total_found += 1
                        source = "Авто (обучено)"
                        match_confidence = 85
                    else:
                        total_not_found += 1
            
            # ПРИОРИТЕТ 3: Поиск по артикулу METEOR
            if not meteor_art:
                art_match = re.search(r'\b(77246\d{5})\b', original_name_str)
                if art_match:
                    extracted_art = art_match.group(1)
                    meteor_art, meteor_name = self.find_laggar_by_meteor_art(extracted_art)
                    if meteor_art:
                        total_found += 1
                        source = "Авто (по артикулу METEOR)"
                        match_confidence = 100
            
            data_for_table.append({
                "Наименование": original_name_str,
                "Кол-во": qty,
                "Наименование LaggarTT": meteor_name if meteor_name else "",
                "Артикул LaggarTT": meteor_art if meteor_art else "",
                "Источник": source,
                "Уверенность": f"{match_confidence}%" if match_confidence > 0 else ""
            })
            
            print(f"[PDF_PROCESS]   #{total_processed}: '{original_name_str[:50]}...' → {source}, уверенность={match_confidence}%")
        
        print(f"\n[PDF_PROCESS] ========== ФИНАЛЬНАЯ СТАТИСТИКА ==========")
        print(f"[PDF_PROCESS] Всего уникальных названий: {len(name_to_qty)}")
        print(f"[PDF_PROCESS] Найдено аналогов: {total_found}")
        print(f"[PDF_PROCESS] Не найдено аналогов: {total_not_found}")
        print(f"[PDF_PROCESS] ===============================================")

        correspondence_df = pd.DataFrame(data_for_table)
        
        if correspondence_df.empty:
            messagebox.showwarning("Предупреждение", "Не удалось извлечь ни одного радиатора.")
            return
        
        self.show_correspondence_table(correspondence_df)

    def get_smart_window_size(self, window_type, data=None, tree=None):
        """
        Автоматически подбирает размер окна в зависимости от контекста и данных
        """
        # Базовые размеры для разных типов окон
        base_sizes = {
            "preview": {"width": 1400, "height": 750},
            "correspondence": {"width": 1200, "height": 600},
            "debug": {"width": 1200, "height": 700},
            "selection": {"width": 900, "height": 600},
            "analog_selection": {"width": 700, "height": 1200},
            "default": {"width": 800, "height": 600}
        }
        
        # Получаем базовый размер для этого типа окна
        if window_type in base_sizes:
            size = base_sizes[window_type].copy()
        else:
            size = base_sizes["default"].copy()
        
        # Динамическая корректировка размеров в зависимости от контекста
        if window_type == "preview" and data is not None:
            # Для окна предпросмотра подстраиваем под количество строк в спецификации
            row_count = len(data)
            # Минимальная высота 400px, максимальная 900px
            min_height = 400
            max_height = 900
            # Расчет высоты: 200px на заголовки и кнопки + 25px на каждую строку
            content_height = 200 + row_count * 25
            # Ограничиваем минимальной и максимальной высотой
            if content_height < min_height:
                content_height = min_height
            if content_height > max_height:
                content_height = max_height
            size["height"] = content_height
            
            # Подстраиваем ширину под количество столбцов
            if hasattr(data, 'columns'):
                col_count = len(data.columns)
            else:
                col_count = 9  # Стандартное количество столбцов в спецификации
                
            min_width = 1000
            max_width = 1600
            # Расчет ширины: 200px на фиксированные элементы + 120px на каждый столбец
            content_width = 200 + col_count * 120
            # Ограничиваем минимальной и максимальной шириной
            if content_width < min_width:
                content_width = min_width
            if content_width > max_width:
                content_width = max_width
            size["width"] = content_width
            
        elif window_type == "correspondence" and data is not None:
            # Для таблицы соответствия подстраиваем под количество строк и столбцов
            row_count = len(data)
            if hasattr(data, 'columns'):
                col_count = len(data.columns)
            else:
                col_count = 5
                
            # Высота: минимум 400px, максимум 800px
            min_height = 400
            max_height = 800
            content_height = 150 + row_count * 25
            if content_height < min_height:
                content_height = min_height
            if content_height > max_height:
                content_height = max_height
            size["height"] = content_height
            
            # Ширина: зависит от количества и ширины столбцов
            min_width = 800
            max_width = 1400
            estimated_width = 200 + col_count * 200
            if estimated_width < min_width:
                estimated_width = min_width
            if estimated_width > max_width:
                estimated_width = max_width
            size["width"] = estimated_width
            
        elif window_type == "debug":
            # Для окна отладки подстраиваем под количество шаблонов
            pattern_count = len(self.pattern_manager.patterns)
            debug_height = 300 + pattern_count * 20
            if debug_height < 500:
                debug_height = 500
            if debug_height > 900:
                debug_height = 900
            size["height"] = debug_height
            
        elif window_type == "selection" and data is not None:
            # Для выбора столбцов подстраиваем под размер DataFrame
            row_count = len(data)
            if hasattr(data, 'columns'):
                col_count = len(data.columns)
            else:
                col_count = 1
                
            # Расчет высоты
            height = 200 + row_count * 25
            if height < 400:
                height = 400
            if height > 800:
                height = 800
                
            # Расчет ширины
            width = 200 + col_count * 120
            if width < 700:
                width = 700
            if width > 1200:
                width = 1200
                
            size["width"] = width
            size["height"] = height
            
        # Корректируем под размеры экрана
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        
        if size["width"] > screen_width - 100:
            size["width"] = screen_width - 100
            
        if size["height"] > screen_height - 100:
            size["height"] = screen_height - 100
            
        return size

    def create_smart_window(self, window_type, title, data=None, tree=None):
        """
        Создает окно с автоматически подобранными размерами
        """
        # Получаем автоматически подобранный размер
        size = self.get_smart_window_size(window_type, data, tree)
        
        # Создаем окно
        window = tk.Toplevel(self.root)
        window.title(title)
        window.geometry(f"{size['width']}x{size['height']}")
        
        # Устанавливаем минимальные размеры для удобства
        if window_type == "preview":
            window.minsize(1000, 400)
        elif window_type == "correspondence":
            window.minsize(800, 400)
        elif window_type == "debug":
            window.minsize(800, 400)
        elif window_type == "selection":
            window.minsize(600, 300)
        elif window_type == "analog_selection":
            window.minsize(500, 400)
        else:
            window.minsize(400, 300)
            
        return window

    def log_error(self, message):
        """Логирует ошибки в файл и/или окно логов"""
        print("[Ошибка]", message)
        try:
            if hasattr(self, 'log_window') and self.log_window and self.log_window.winfo_exists():
                self.log_message("[Ошибка] " + message)
            else:
                with open("error_log.txt", "a", encoding="utf-8") as f:
                    f.write(f"{datetime.now()}: {message}\n")
        except Exception as e:
            print(f"Ошибка записи в лог-файл: {e}")

    def check_excel_engines(self):
        """Проверяет доступность движков для чтения Excel файлов"""
        try:
            import openpyxl
        except ImportError:
            print("WARNING: openpyxl не установлен, .xlsx файлы могут не работать")
        
        try:
            import xlrd
        except ImportError:
            print("WARNING: xlrd не установлен, .xls файлы могут не работать")        

    def edit_correspondence_dict(self):
        """
        Открывает окно для редактирования словаря соответствий.
        Позволяет добавлять, удалять и изменять правила.
        """
        edit_window = tk.Toplevel(self.root)
        edit_window.title("Редактирование словаря соответствий")
        edit_window.geometry("800x600")

        # Создаем Treeview для отображения правил
        columns = ("keyword", "connection", "rad_type", "height", "length")
        tree = ttk.Treeview(edit_window, columns=columns, show="headings", selectmode="browse")
        for col in columns:
            tree.heading(col, text=col.upper())
            tree.column(col, width=150, anchor="w")
        tree.pack(fill="both", expand=True, padx=10, pady=10)

        # Заполняем Treeview данными
        for rule in self.correspondence_dict:
            tree.insert("", "end", values=(
                rule.get("keyword", ""),
                rule.get("connection", ""),
                rule.get("rad_type", ""),
                rule.get("height", ""),
                rule.get("length", "")
            ))

        # Кнопки управления
        button_frame = ttk.Frame(edit_window)
        button_frame.pack(fill="x", padx=10, pady=5)

        def add_rule():
            """Добавляет новое правило."""
            # Создаем диалоговое окно для ввода
            dialog = tk.Toplevel(edit_window)
            dialog.title("Добавить правило")
            dialog.geometry("400x300")
            dialog.grab_set()

            ttk.Label(dialog, text="Ключевое слово:").pack(pady=5)
            keyword_entry = ttk.Entry(dialog, width=50)
            keyword_entry.pack(pady=5)

            ttk.Label(dialog, text="Подключение:").pack(pady=5)
            connection_var = tk.StringVar(value="VK-правое")
            ttk.Combobox(dialog, textvariable=connection_var, values=["VK-правое", "K-боковое"], state="readonly").pack(pady=5)

            ttk.Label(dialog, text="Тип радиатора:").pack(pady=5)
            type_var = tk.StringVar(value="10")
            ttk.Combobox(dialog, textvariable=type_var, values=["10", "11", "20", "21", "22", "30", "33"], state="readonly").pack(pady=5)

            ttk.Label(dialog, text="Высота (мм):").pack(pady=5)
            height_entry = ttk.Entry(dialog, width=10)
            height_entry.insert(0, "500")
            height_entry.pack(pady=5)

            ttk.Label(dialog, text="Длина (мм):").pack(pady=5)
            length_entry = ttk.Entry(dialog, width=10)
            length_entry.insert(0, "1000")
            length_entry.pack(pady=5)

            def save_new_rule():
                keyword = keyword_entry.get().strip()
                if not keyword:
                    messagebox.showwarning("Ошибка", "Ключевое слово не может быть пустым.")
                    return
                try:
                    height = int(height_entry.get())
                    length = int(length_entry.get())
                except ValueError:
                    messagebox.showwarning("Ошибка", "Высота и длина должны быть числами.")
                    return

                new_rule = {
                    "keyword": keyword,
                    "connection": connection_var.get(),
                    "rad_type": type_var.get(),
                    "height": height,
                    "length": length
                }
                self.correspondence_dict.append(new_rule)
                tree.insert("", "end", values=(keyword, connection_var.get(), type_var.get(), height, length))
                dialog.destroy()

            ttk.Button(dialog, text="Сохранить", command=save_new_rule).pack(pady=10)
            ttk.Button(dialog, text="Отмена", command=dialog.destroy).pack(pady=5)

        def delete_rule():
            """Удаляет выбранное правило."""
            selected_item = tree.selection()
            if not selected_item:
                messagebox.showwarning("Ошибка", "Выберите правило для удаления.")
                return
            confirm = messagebox.askyesno("Подтверждение", "Вы уверены, что хотите удалить выбранное правило?")
            if not confirm:
                return
            item = selected_item[0]
            index = tree.index(item)
            del self.correspondence_dict[index]
            tree.delete(item)

        def save_changes():
            """Сохраняет изменения в файл."""
            self.save_correspondence_dict()
            messagebox.showinfo("Успех", "Словарь успешно сохранен.")
            edit_window.destroy()

        ttk.Button(button_frame, text="Добавить", command=add_rule).pack(side="left", padx=5)
        ttk.Button(button_frame, text="Удалить", command=delete_rule).pack(side="left", padx=5)
        ttk.Button(button_frame, text="Сохранить и закрыть", command=save_changes).pack(side="right", padx=5)

    def save_radiator_pattern(
        self,
        original_name: str,
        meteor_art: str,
        type_: str,
        height: int,
        length: int,
        connection_type: str,
        connection_side: str
    ):
        """Сохраняет новую форму названия в базу SQLite."""
        # Приводим типы подключения к единому формату
        connection_map = {
            "VK": "VK-нижнее",
            "K": "K-боковое"
        }
        connection_type = connection_map.get(connection_type, "Универсальное")
        # Сохраняем в базу
        self.pattern_db.add_pattern(
            original_name=original_name,
            type_=type_,
            height=height,
            length=length,
            connection_type=connection_type,
            connection_side=connection_side,
            meteor_art=meteor_art
        )

    def on_close(self):
        """
        Обработчик закрытия главного окна.
        Сохраняет фактическую X и Y позицию, если окно в режиме "снизу".
        """
        # --- Сохраняем точную позицию, если окно в нижнем режиме ---
        if not self.window_position_var.get():  # Если режим "снизу"
            try:
                current_x = self.root.winfo_x()
                current_y = self.root.winfo_y()
                screen_h = self.root.winfo_screenheight()
                
                # Всегда сохраняем координаты для режима "bottom" независимо от положения
                # (даже если окно не в самом низу экрана)
                print(f"[SAVE] Сохраняем координаты для режима bottom: x={current_x}, y={current_y}")
                self.save_window_settings("bottom", current_x, current_y)
                
            except Exception as e:
                print(f"Не удалось сохранить позицию окна: {e}")

        # --- Уничтожение дочерних Toplevel окон ---
        # Окно предпросмотра
        if hasattr(self, '_preview_window') and self._preview_window:
            try:
                if self._preview_window.winfo_exists(): # Проверяем, существует ли окно
                    self._preview_window.destroy()
            except tk.TclError:
                # Окно могло быть уничтожено другим способом
                pass
            self._preview_window = None # Удаляем ссылку
        # Окно таблицы соответствия
        if hasattr(self, '_correspondence_window') and self._correspondence_window:
            try:
                if self._correspondence_window.winfo_exists():
                    self._correspondence_window.destroy()
            except tk.TclError:
                pass
            self._correspondence_window = None
        # Окно лога (если используется как Toplevel)
        if hasattr(self, 'log_window') and self.log_window:
            try:
                if self.log_window.winfo_exists():
                    self.log_window.destroy()
            except tk.TclError:
                pass
            self.log_window = None
        # Окно отладки (если используется как Toplevel)
        if hasattr(self, 'debug_window') and self.debug_window:
            try:
                if self.debug_window.winfo_exists():
                    self.debug_window.destroy()
            except tk.TclError:
                pass
            self.debug_window = None
        # Всплывающие подсказки из show_tooltip_on_hover
        if hasattr(self, '_hover_tooltip') and self._hover_tooltip:
            try:
                if self._hover_tooltip.winfo_exists():
                    self._hover_tooltip.destroy()
            except tk.TclError:
                pass
            self._hover_tooltip = None
        # Всплывающие подсказки из show_tooltip
        if hasattr(self, 'vk_right_tooltip') and self.vk_right_tooltip:
            try:
                if self.vk_right_tooltip.winfo_exists():
                    self.vk_right_tooltip.destroy()
            except tk.TclError:
                pass
            self.vk_right_tooltip = None
        if hasattr(self, 'vk_left_tooltip') and self.vk_left_tooltip:
            try:
                if self.vk_left_tooltip.winfo_exists():
                    self.vk_left_tooltip.destroy()
            except tk.TclError:
                pass
            self.vk_left_tooltip = None
        # --- Уничтожение главного окна ---
        self.root.destroy()

    def has_any_value(self):
        """Проверяет, есть ли хотя бы одно значение во всех матрицах"""
        return any(value for value in self.entry_values.values()) 

    def global_highlight(self):
        """Принудительно включает подсветку для всех матриц"""
        color = '#e6f3ff' if self.has_any_value() else 'white'
        for entry in self.entries.values():
            try:
                if entry.winfo_exists():
                    # Не перекрашиваем заполненные ячейки (они желтые)
                    if not entry.get().strip():
                        entry.config(bg=color)
            except tk.TclError:
                continue

    def open_file_default_app(self, path):
        """
        Открывает файл в программе, связанной с его типом в системе.
        Работает на Windows, macOS и Linux.
        """
        try:
            if platform.system() == "Windows":
                os.startfile(path)
            elif platform.system() == "Darwin":  # macOS
                subprocess.call(["open", path])
            else:  # Linux и другие
                subprocess.call(["xdg-open", path])
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось открыть файл:\n{str(e)}")

    def hide_header_tooltip(self):
        """Скрывает подсказку"""
        if self.tooltip:
            self.tooltip.destroy()
            self.tooltip = None  

    def resource_path(self, relative_path):
        """Get absolute path to resource, works for dev and for PyInstaller"""
        try:
            base_path = sys._MEIPASS
        except Exception:
            base_path = os.path.abspath(".")
        return os.path.join(base_path, relative_path)         

    def load_excel_spec(self):
        """Загружает данные из Excel-спецификации METEOR или LAGART"""
        file_path = filedialog.askopenfilename(filetypes=[("Excel Files", "*.xlsx *.xls")])
        if not file_path:
            return
        try:
            if file_path.endswith('.xlsx'):
                engine = 'openpyxl'
            elif file_path.endswith('.xls'):
                engine = 'xlrd'
            else:
                messagebox.showerror("Ошибка", "Неподдерживаемый формат файла")
                return

            df = pd.read_excel(file_path, engine=engine, header=None)

            art_col = None
            qty_col = None
            header_row = 0
            for i, row in df.iterrows():
                for j, cell in enumerate(row):
                    cell_str = str(cell).strip().lower()
                    if not art_col and any(kw in cell_str for kw in ['артикул', 'art', 'код']):
                        art_col = j
                    if not qty_col and any(kw in cell_str for kw in ['кол-во', 'количество', 'qty']):
                        qty_col = j
                if art_col is not None and qty_col is not None:
                    header_row = i
                    break

            if art_col is None:
                art_col = 0
            if qty_col is None:
                qty_col = 1 if len(df.columns) > 1 else 0

            data_rows = []
            for i in range(header_row + 1, len(df)):
                art = str(df.iloc[i, art_col]).strip()
                qty = df.iloc[i, qty_col]
                if not art or art.lower() == 'итого':
                    continue
                try:
                    qty = float(qty)
                    if qty > 0:
                        data_rows.append((art, int(qty)))
                except (ValueError, TypeError):
                    continue

            self.entry_values.clear()
            total_loaded = 0
            total_qty = 0

            for art, qty in data_rows:
                meteor_art, meteor_name = self.find_laggar_art_from_input(art)
                if meteor_art:
                    # Находим подключение и тип радиатора по артикулу
                    mask = self.radiators_df['Артикул'].astype(str).str.strip() == meteor_art
                    product = self.radiators_df[mask]
                    if not product.empty:
                        conn = product.iloc[0].get('Connection', '')
                        rad_type = product.iloc[0].get('RadiatorType', '')
                        if conn and rad_type:
                            key = (f"{conn} {rad_type}", meteor_art)
                            self.entry_values[key] = str(qty)
                            total_loaded += 1
                            total_qty += qty
                else:
                    print(f"[INFO] Аналог не найден для артикула: {art}")

            self.interface_builder.show_selected_matrix()
            self.global_highlight()
            messagebox.showinfo("Успех", f"Загружено артикулов: {total_loaded}\nОбщее количество: {total_qty}")
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось загрузить файл: {str(e)}")
            print(f"Ошибка загрузки: {traceback.format_exc()}")

    def load_data(self):
        """
        Загружает данные из Мономатрицы (единый лист Радиаторы + Кронштейны)
        """
        try:
            self.file_path = self.resource_path("Мономатрица.xlsx")
            if not os.path.exists(self.file_path):
                # Если файл не найден, пробуем старое название для обратной совместимости
                self.file_path = self.resource_path("Матрица.xlsx")
                if not os.path.exists(self.file_path):
                    raise FileNotFoundError(f"Файл Мономатрица.xlsx (или Матрица.xlsx) не найден")
            
            # Загружаем все листы, но нас интересуют только два
            all_sheets = pd.read_excel(self.file_path, sheet_name=None, engine='openpyxl')
            
            # 1. Загружаем лист с радиаторами
            if "Радиаторы" in all_sheets:
                self.radiators_df = all_sheets["Радиаторы"].copy()
            else:
                # Если лист называется иначе, пробуем первый лист
                first_sheet_name = list(all_sheets.keys())[0]
                self.radiators_df = all_sheets[first_sheet_name].copy()
                print(f"[INFO] Лист 'Радиаторы' не найден, использую первый лист: {first_sheet_name}")
            
            # 2. Загружаем лист с кронштейнами
            if "Кронштейны" in all_sheets:
                self.brackets_df = all_sheets["Кронштейны"].copy()
            else:
                # Если нет листа с кронштейнами, создаем пустой DataFrame
                self.brackets_df = pd.DataFrame()
                print("[WARNING] Лист 'Кронштейны' не найден")
            
            # Обработка данных радиаторов
            self.radiators_df['Артикул'] = self.radiators_df['Артикул'].astype(str).str.strip()
            self.radiators_df['Вес, кг'] = pd.to_numeric(self.radiators_df['Вес, кг'], errors='coerce').fillna(0)
            self.radiators_df['Объем, м3'] = pd.to_numeric(self.radiators_df['Объем, м3'], errors='coerce').fillna(0)
            
            # Убеждаемся, что есть колонка мощности
            if 'Мощность, Вт' not in self.radiators_df.columns:
                self.radiators_df['Мощность, Вт'] = ''
            
            # Добавляем служебные колонки для фильтрации, если их нет
            self._add_filter_columns_to_radiators()
            
            # Обработка данных кронштейнов
            if not self.brackets_df.empty:
                self.brackets_df['Артикул'] = self.brackets_df['Артикул'].astype(str).str.strip()
            
            # Строим структуру для быстрого доступа (опционально, можно оставить для обратной совместимости)
            self._build_legacy_sheets_dict()
            
        except Exception as e:
            messagebox.showerror("Ошибка", f"Ошибка загрузки данных: {str(e)}")
            print(f"Ошибка загрузки: {traceback.format_exc()}")
            self.root.destroy()

    def _add_filter_columns_to_radiators(self):
        """
        Добавляет служебные колонки Connection и RadiatorType,
        если их еще нет в DataFrame.
        """
        # Если колонки уже есть - ничего не делаем
        if 'Connection' in self.radiators_df.columns and 'RadiatorType' in self.radiators_df.columns:
            return
        
        # Создаем новые колонки с пустыми значениями
        self.radiators_df['Connection'] = ''
        self.radiators_df['RadiatorType'] = ''
        
        # Счетчики для отладки (можно оставить, но без print)
        vk_right_count = 0
        vk_left_count = 0
        k_side_count = 0
        unknown_count = 0
        
        type_counts = {}
        
        for idx, row in self.radiators_df.iterrows():
            name = str(row['Наименование']).lower()
            
            # Определяем подключение
            if 'vk-profil' in name:
                if ' la' in name or '-l' in name or name.endswith(' la'):
                    self.radiators_df.at[idx, 'Connection'] = 'VK-левое'
                    vk_left_count += 1
                else:
                    self.radiators_df.at[idx, 'Connection'] = 'VK-правое'
                    vk_right_count += 1
            elif 'k-profil' in name:
                self.radiators_df.at[idx, 'Connection'] = 'K-боковое'
                k_side_count += 1
            else:
                # Пытаемся определить по окончанию ra/la
                if name.endswith(' la') or ' la' in name:
                    self.radiators_df.at[idx, 'Connection'] = 'VK-левое'
                    vk_left_count += 1
                elif name.endswith(' ra') or ' ra' in name:
                    self.radiators_df.at[idx, 'Connection'] = 'VK-правое'
                    vk_right_count += 1
                else:
                    self.radiators_df.at[idx, 'Connection'] = 'VK-правое'  # По умолчанию
                    unknown_count += 1
            
            # Определяем тип радиатора (ищем цифры после Profil/тип)
            type_match = re.search(r'(?:profil|тип)\s*(\d{2})', name)
            if type_match:
                rad_type = type_match.group(1)
                self.radiators_df.at[idx, 'RadiatorType'] = rad_type
                type_counts[rad_type] = type_counts.get(rad_type, 0) + 1
            else:
                # Ищем в формате /10/ или /11/ и т.д.
                type_match2 = re.search(r'/(\d{2})/', name)
                if type_match2:
                    rad_type = type_match2.group(1)
                    self.radiators_df.at[idx, 'RadiatorType'] = rad_type
                    type_counts[rad_type] = type_counts.get(rad_type, 0) + 1

    def filter_radiators_by_params(self, connection: str, radiator_type: str) -> pd.DataFrame:
        """
        Фильтрует общий DataFrame радиаторов по параметрам подключения и типа.
        Использует служебные колонки для быстрой фильтрации.
        """
        if self.radiators_df is None or self.radiators_df.empty:
            return pd.DataFrame()
        
        # Если служебные колонки заполнены - используем их
        if 'Connection' in self.radiators_df.columns and 'RadiatorType' in self.radiators_df.columns:
            # Преобразуем radiator_type в число для сравнения с числовыми значениями в колонке
            try:
                type_int = int(radiator_type)
                filtered = self.radiators_df[
                    (self.radiators_df['Connection'] == connection) & 
                    (self.radiators_df['RadiatorType'] == type_int)
                ].copy()
            except ValueError:
                # Если не получается преобразовать в число, используем строковое сравнение
                filtered = self.radiators_df[
                    (self.radiators_df['Connection'] == connection) & 
                    (self.radiators_df['RadiatorType'].astype(str) == radiator_type)
                ].copy()
            
            return filtered
        
        # Иначе фильтруем по тексту (медленно, но надежно)
        mask = pd.Series([False] * len(self.radiators_df))
        conn_keywords = {
            'VK-правое': ['vk-profil', ' ra', 'vk'],
            'VK-левое': ['vk-profil', ' la', 'vk', 'левое'],
            'K-боковое': ['k-profil', 'боковое']
        }
        
        keywords = conn_keywords.get(connection, [])
        
        for idx, name in enumerate(self.radiators_df['Наименование'].astype(str)):
            name_lower = name.lower()
            # Проверяем подключение
            conn_ok = any(kw in name_lower for kw in keywords)
            # Проверяем тип (ищем /тип/ в названии)
            type_ok = f'/{radiator_type}/' in name_lower
            
            if conn_ok and type_ok:
                mask.iloc[idx] = True
        
        result = self.radiators_df[mask].copy()
        return result

    def _build_legacy_sheets_dict(self):
        """
        Строит словарь self.sheets для обратной совместимости.
        Теперь используется только для методов, которые ещё не обновлены.
        """
        self.sheets = {}
        connections = ['VK-правое', 'VK-левое', 'K-боковое']
        types = ['10', '11', '20', '21', '22', '30', '33']
        
        for conn in connections:
            for rt in types:
                sheet_name = f"{conn} {rt}"
                filtered = self.filter_radiators_by_params(conn, rt)
                if not filtered.empty:
                    self.sheets[sheet_name] = filtered

    def get_brackets_list(self):
        """Возвращает список кронштейнов в формате для комбобокса"""
        brackets_list = []
        if not self.brackets_df.empty:
            for _, row in self.brackets_df.iterrows():
                brackets_list.append({
                    'Артикул': str(row['Артикул']).strip(),
                    'Наименование': str(row['Наименование']).strip()
                })
        return brackets_list        

    def open_instruction_pdf(self):
        """Открывает файл инструкции PDF"""
        try:
            # Получаем путь к файлу внутри EXE
            pdf_path = self.resource_path("Инструкция.pdf")
            if os.path.exists(pdf_path):
                self.open_file_default_app(pdf_path)
            else:
                messagebox.showerror("Ошибка", f"Файл инструкции не найден по пути: {pdf_path}")
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось открыть файл инструкции:\n{str(e)}")    

    def open_power_calculation(self):
        try:
            # Получаем путь к файлу внутри EXE
            power_calc_path = self.resource_path("Программа пересчета мощностей радиаторов LaggarTT.xlsx")
            if os.path.exists(power_calc_path):
                self.open_file_default_app(power_calc_path)
            else:
                messagebox.showerror("Ошибка", f"Файл не найден по пути: {power_calc_path}")
        except Exception as e:
            messagebox.showerror("Ошибка", f"Ошибка открытия файла: {str(e)}")

    def find_meteor_analog(self, connection_type, target_type, target_height, target_length, brand_keywords=""):
        """
        Находит аналог METEOR в едином DataFrame радиаторов.
        """
        # ========== ЛОГИРОВАНИЕ ==========
        print(f"\n[METEOR SEARCH] Ищу аналог для: {connection_type}, тип={target_type}, высота={target_height}, длина={target_length}")
        # =================================
        
        # ШАГ 1: Преобразование типа
        try:
            target_type_int = int(target_type)
        except ValueError:
            print(f"[METEOR SEARCH] ОШИБКА: тип '{target_type}' не число")
            return None, None

        # ШАГ 2: Проверка валидности высоты
        valid_heights = [300, 400, 500, 600, 900]
        if target_height not in valid_heights:
            print(f"[METEOR SEARCH] ОШИБКА: высота {target_height} не в {valid_heights}")
            return None, None

        # ШАГ 3: Проверка валидности длины
        valid_lengths = list(range(400, 3100, 100))
        if target_length not in valid_lengths:
            print(f"[METEOR SEARCH] ОШИБКА: длина {target_length} не в диапазоне 400-3000 (шаг 100)")
            return None, None

        # ШАГ 4: Проверка доступности типа для данного подключения
        types_for_connection = {
            "VK-правое": [10, 11, 20, 21, 22, 30, 33],
            "VK-левое": [10, 11, 30, 33],
            "K-боковое": [10, 11, 20, 21, 22, 30, 33]
        }
        available_types = types_for_connection.get(connection_type, [])
        
        if target_type_int not in available_types:
            print(f"[METEOR SEARCH] ОШИБКА: тип {target_type} не доступен для подключения {connection_type}")
            return None, None

        # ШАГ 5: Формирование паттерна для поиска в названии
        pattern = f"/{target_height}/{target_length}"
        print(f"[METEOR SEARCH] Паттерн поиска: '{pattern}'")

        # ШАГ 6: Выполнение поиска в DataFrame
        mask = (self.radiators_df['Connection'] == connection_type) & \
               (self.radiators_df['RadiatorType'] == target_type_int) & \
               (self.radiators_df['Наименование'].str.contains(pattern, na=False, regex=False))
        
        matching_rows = self.radiators_df[mask]
        print(f"[METEOR SEARCH] Найдено совпадений: {len(matching_rows)}")
        
        if len(matching_rows) > 1:
            print(f"[METEOR SEARCH] ВНИМАНИЕ: найдено несколько совпадений!")
            for idx, row in matching_rows.iterrows():
                print(f"   - {row['Артикул']}: {row['Наименование']}")
        
        # ШАГ 7: Обработка результата
        if not matching_rows.empty:
            found_row = matching_rows.iloc[0]
            art = found_row['Артикул']
            name = found_row['Наименование']
            print(f"[METEOR SEARCH] УСПЕХ! Найден аналог: арт={art}, имя={name}")
            return str(art), str(name)
        
        print(f"[METEOR SEARCH] НЕ УДАЛОСЬ найти аналог для {connection_type}, тип={target_type}, {target_height}x{target_length}")
        return None, None
        
    def find_laggar_art_from_input(self, input_art: str) -> Tuple[Optional[str], Optional[str]]:
        """
        Принимает входной артикул (77246... или 77247...), ищет его в LAGART-матрице.
        Если входной — METEOR (77246...), преобразует в LAGART (77247...) и ищет.
        Возвращает (артикул, наименование) или (None, None), если не найдено.
        """
        if not isinstance(input_art, str):
            return None, None
        clean_art = re.sub(r'\D', '', input_art)
        if len(clean_art) != 10:
            return None, None

        # Вариант 1: входной артикул — уже LAGART (77247...)
        if clean_art.startswith('77247'):
            laggar_art = clean_art
        # Вариант 2: входной артикул — METEOR (77246...) → преобразуем
        elif clean_art.startswith('77246'):
            laggar_art = clean_art[:4] + '7' + clean_art[5:]
        else:
            # Неизвестный формат
            return None, None

        # Ищем в едином DataFrame
        mask = self.radiators_df['Артикул'].astype(str).str.strip() == laggar_art
        match = self.radiators_df[mask]
        if not match.empty:
            product = match.iloc[0]
            return str(product['Артикул']).strip(), str(product['Наименование'])
        return None, None

    def extract_length_from_name(self, name):
        """
        Корректно извлекает длину радиатора из наименования METEOR.
        """
        try:
            name_str = str(name).lower()
            
            # Паттерны для извлечения длины из названий METEOR
            patterns = [
                # Формат: /500/1400 или /500/1400 ra
                r'/(\d{3,4})/(\d{3,4})(?:\s*ra|\s*мм|\s*|$)',
                # Формат: 500/1400 или 500/1400ra
                r'(\d{3})/(\d{3,4})(?:\s*ra|\s*мм|\s*|$)',
                # Формат: 500-1400
                r'(\d{3})-(\d{3,4})',
                # Ищем последнее число в названии (обычно это длина)
                r'(\d{3,4})(?:\s*мм|\s*ra|\s*|$)'
            ]
            
            for pattern in patterns:
                matches = re.findall(pattern, name_str)
                if matches:
                    # Берем последнее найденное число (обычно это длина)
                    if pattern in [r'/(\d{3,4})/(\d{3,4})(?:\s*ra|\s*мм|\s*|$)', 
                                r'(\d{3})/(\d{3,4})(?:\s*ra|\s*мм|\s*|$)']:
                        # Для формата высота/длина берем второй элемент
                        last_match = matches[-1]
                        if isinstance(last_match, tuple) and len(last_match) >= 2:
                            length_str = last_match[1]
                            return int(length_str)
                    else:
                        # Для других паттернов берем последнее число
                        last_number = matches[-1]
                        if isinstance(last_number, tuple):
                            last_number = last_number[0]
                        return int(last_number)
            
            # Альтернативный метод: ищем числа и берем подходящее
            all_numbers = re.findall(r'\d{3,4}', name_str)
            valid_lengths = [int(num) for num in all_numbers if 400 <= int(num) <= 3000]
            if valid_lengths:
                return max(valid_lengths)  # Берем наибольшее число (обычно это длина)
                
        except (ValueError, AttributeError, IndexError) as e:
            print(f"[DEBUG] Ошибка извлечения длины из '{name}': {e}")
        
        return 0
    
    def match_evra_bracket(self, name):
        """Сопоставляет кронштейны EVRA с аналогами Meteor"""
        name_lower = name.lower()
        bracket_map = {
            'k 9.2 br': 'К9.2R',
            'k 9.2 bl': 'К9.2L',
            'k15.4300': 'К15.4300',
            'k15.4400': 'К15.4400',
            'k15.4500': 'К15.4500',
            'k15.4600': 'К15.4600',
            'k15.4900': 'К15.4900'
        }
        for evra_pattern, meteor_art in bracket_map.items():
            if evra_pattern in name_lower:
                return meteor_art
        return None   

    def ask_user_to_select_columns(self, df: pd.DataFrame):
        """Окно выбора столбцов наименования и количества"""
        top = tk.Toplevel(self.root)
        top.title("Выберите столбцы")
        top.grab_set()
        top.geometry("400x200")
        tk.Label(top, text="Выберите столбец с наименованием:").pack(pady=5)
        name_var = tk.StringVar()
        name_combo = ttk.Combobox(top, textvariable=name_var, values=list(df.columns), state="readonly")
        name_combo.pack()
        tk.Label(top, text="Выберите столбец с количеством:").pack(pady=5)
        qty_var = tk.StringVar()
        qty_combo = ttk.Combobox(top, textvariable=qty_var, values=list(df.columns), state="readonly")
        qty_combo.pack()
        confirmed = tk.BooleanVar(value=False)
        def confirm():
            confirmed.set(True)
            top.destroy()
        tk.Button(top, text="Подтвердить", command=confirm).pack(pady=10)
        top.wait_window()
        if confirmed.get():
            return name_var.get(), qty_var.get()
        else:
            return None, None

    def find_best_meteor_by_params(self, connection, rad_type, height, length):
        """Ищет ближайший аналог METEOR по параметрам: подключение, тип, высота, длина"""
        try:
            if connection not in self.radiator_data:
                return None, None
            matrix = self.radiator_data[connection]  # VK-правое, VK-левое, K-боковое
            if rad_type not in matrix:
                return None, None
            height_str = str(height)
            if height_str not in matrix[rad_type]:
                return None, None
            lengths_available = list(matrix[rad_type][height_str].keys())
            if not lengths_available:
                return None, None
            # Поиск ближайшей длины
            lengths_available_int = [int(l) for l in lengths_available]
            closest_length = min(lengths_available_int, key=lambda x: abs(x - int(length)))
            closest_str = str(closest_length)
            record = matrix[rad_type][height_str].get(closest_str)
            if record:
                return record["Артикул"], record["Наименование"]
            return None, None
        except Exception:
            return None, None

    def select_columns_interactive(self, df, file_path):
        """
        Упрощенный интерфейс выбора столбцов через отдельный модуль.
        🔥 НОВОЕ: возвращает также флаг is_article_column.
        """
        selector = ColumnSelector(
            parent=self.root,
            df=df,
            file_path=file_path,
            callback=self._on_column_selection_complete
        )
        
        # Получаем результат напрямую
        result = selector.show()
        
        # 🔥 Сохраняем результат для последующего использования
        self._last_column_selection_result = result
        
        if result.get("confirmed"):
            return result["name_col"], result["qty_col"]
        else:
            self._selected_qty_part = 0
            return None, None

    def _on_column_selection_complete(self, result, progress_manager=None):
        """
        Callback, вызываемый после выбора столбцов для обработки прогресса.
        🔥 НОВОЕ: сохраняет результат выбора (включая флаг is_article_column).
        """
        # 🔥 Сохраняем результат для последующего использования
        self._last_column_selection_result = result
        
        if result.get("confirmed") and progress_manager:
            # Обновляем прогресс поэтапно
            progress_manager.update_progress(10, "Начинаем обработку данных...")
            
            # 🔥 Определяем текст в зависимости от типа импорта
            if result.get("is_article_column"):
                progress_manager.update_progress(30, "Обнаружены артикулы LaggarTT. Прямой импорт...")
            else:
                progress_manager.update_progress(30, "Анализ названий радиаторов...")
            
            self.root.after(500, lambda: progress_manager.update_progress(50, "Поиск аналогов..."))
            self.root.after(1000, lambda: progress_manager.update_progress(70, "Применение шаблонов..."))
            self.root.after(1500, lambda: progress_manager.update_progress(90, "Формирование таблицы соответствия..."))
            
            # Завершаем обработку
            self.root.after(2000, lambda: progress_manager.update_progress(100, "Обработка завершена!"))
            self.root.after(2500, lambda: progress_manager.complete_processing())

    def load_foreign_spec(self):
        """Загружает данные из спецификации.
        Автоматически определяет тип файла:
        - Если есть артикулы 77246/77247 → обрабатывает как спецификацию LaggarTT
        - Иначе → парсинг названий и подбор аналогов
        """
        file_path = filedialog.askopenfilename(filetypes=[
            ("Excel Files", "*.xlsx *.xls *.xlsm"),
            ("OpenOffice/LibreOffice", "*.ods"),
            ("CSV Files", "*.csv *.tsv *.txt"),
            ("PDF Files", "*.pdf"),
            ("All Files", "*.*")
        ])
        if not file_path:
            return

        try:
            _, file_extension = os.path.splitext(file_path)
            file_extension = file_extension.lower()

            # ========== 1. ЧТЕНИЕ ФАЙЛА ==========
            df = None
            
            if file_extension in ['.xlsx', '.xls', '.xlsm']:
                if file_extension == '.xlsx' or file_extension == '.xlsm':
                    engine = 'openpyxl'
                else:
                    try:
                        import xlrd
                        engine = 'xlrd'
                    except ImportError:
                        messagebox.showerror("Ошибка",
                            "Для чтения .xls файлов требуется библиотека xlrd.\n"
                            "Установите её командой: pip install xlrd")
                        return
                df = pd.read_excel(file_path, header=None, engine=engine)
                
            elif file_extension == '.ods':
                try:
                    import odf
                    df = pd.read_excel(file_path, header=None, engine='odf')
                except ImportError:
                    messagebox.showerror("Ошибка",
                        "Для чтения .ods файлов требуется библиотека odfpy.\n"
                        "Установите её командой: pip install odfpy")
                    return
                    
            elif file_extension in ['.csv', '.tsv', '.txt']:
                try:
                    with open(file_path, 'rb') as f:
                        raw_data = f.read()
                    result = chardet.detect(raw_data)
                    encoding = result['encoding'] if result['encoding'] else 'utf-8'

                    with open(file_path, 'r', encoding=encoding, errors='ignore') as f:
                        first_line = f.readline()
                    if '\t' in first_line:
                        sep = '\t'
                    elif ';' in first_line:
                        sep = ';'
                    elif ',' in first_line:
                        sep = ','
                    else:
                        sep = None

                    df = pd.read_csv(file_path, sep=sep, header=None, encoding=encoding,
                                     on_bad_lines='skip', engine='python')
                except Exception as e:
                    messagebox.showerror("Ошибка",
                        f"Не удалось прочитать текстовый файл:\n{str(e)}")
                    return
                    
            elif file_extension == '.pdf':
                # PDF файлы обрабатываем отдельно
                self.load_pdf_spec(file_path)
                return
                
            else:
                messagebox.showerror("Ошибка",
                    f"Неподдерживаемый формат файла: {file_extension}")
                return

            if df is None or df.empty:
                messagebox.showerror("Ошибка", "Файл пуст или не удалось прочитать")
                return

            # ========== 2. ОПРЕДЕЛЕНИЕ ТИПА ФАЙЛА ==========
            is_laggar = self._is_laggar_specification(df)
            
            if is_laggar:
                # ========== ОБРАБОТКА КАК СПЕЦИФИКАЦИИ LAGGARTT ==========
                print("[INFO] Обработка как спецификации LaggarTT (прямой импорт артикулов)")
                self._process_laggar_specification(df, file_path)
            else:
                # ========== ОБРАБОТКА КАК ЧУЖОЙ СПЕЦИФИКАЦИИ ==========
                print("[INFO] Обработка как чужой спецификации (парсинг названий)")
                self._process_foreign_specification(df, file_path)
                
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось загрузить файл:\n{str(e)}")
            print(f"Ошибка загрузки: {traceback.format_exc()}")

    def _continue_to_correspondence_table(self, parsed_rows):
        """Переход к таблице соответствия после окна диагностики"""
        df = pd.DataFrame({
            'Оригинальное наименование': [r['Оригинальное наименование'] for r in parsed_rows],
            'Количество': [r['Количество'] for r in parsed_rows],
            'Аналог LaggarTT': [r['Аналог LaggarTT'] for r in parsed_rows],
            'Артикул LaggarTT': ["" for _ in parsed_rows],
            'Комментарий': [r['Комментарий'] for r in parsed_rows]
        })
        self.show_correspondence_table(df)

    def _process_laggar_specification(self, df: pd.DataFrame, file_path: str):
        """
        Обрабатывает спецификацию LaggarTT (прямой импорт артикулов)
        🔥 ИСПРАВЛЕНО: игнорирует строки с кронштейнами и итогами.
        """
        print("[LAGGAR] ========== НАЧАЛО ОБРАБОТКИ LAGGART ==========")
        print(f"[LAGGAR] Размер DataFrame: {df.shape}")

        try:
            # Поиск столбцов с артикулами и количеством
            art_col = None
            qty_col = None
            header_row = 0

            for i, row in df.iterrows():
                for j, cell in enumerate(row):
                    cell_str = str(cell).strip().lower()
                    if not art_col and any(kw in cell_str for kw in ['артикул', 'art', 'код', 'article']):
                        art_col = j
                    if not qty_col and any(kw in cell_str for kw in ['кол-во', 'количество', 'qty', 'quantity']):
                        qty_col = j
                if art_col is not None and qty_col is not None:
                    header_row = i
                    break

            # Если не нашли заголовки, предполагаем что первый столбец - артикул, второй - количество
            if art_col is None:
                art_col = 0
            if qty_col is None:
                qty_col = 1 if len(df.columns) > 1 else 0

            # 🔥 Сбор данных ТОЛЬКО из строк с артикулами LaggarTT
            data_rows = []
            for i in range(header_row + 1, len(df)):
                art = str(df.iloc[i, art_col]).strip()
                qty = df.iloc[i, qty_col]
                
                # 🔥 ПРОПУСКАЕМ строки с кронштейнами, итогами и не-артикулами
                if not art or art.lower() == 'итого':
                    continue
                
                # Проверяем, что артикул похож на LaggarTT/METEOR (10 цифр, 77246/77247)
                art_clean = re.sub(r'\D', '', art)
                if len(art_clean) != 10 or not (art_clean.startswith('77246') or art_clean.startswith('77247')):
                    # Это не артикул LaggarTT — пропускаем (кронштейн, итог и т.д.)
                    print(f"[LAGGAR] ПРОПУСК (не LaggarTT): '{art}'")
                    continue
                
                try:
                    qty = float(qty)
                    if qty > 0:
                        data_rows.append((art, int(qty)))
                except (ValueError, TypeError):
                    continue

            if not data_rows:
                messagebox.showwarning("Предупреждение", "Не найдено данных для импорта")
                return

            # Очищаем текущие значения
            self.entry_values.clear()
            total_loaded = 0
            total_qty = 0

            # Обработка каждого артикула
            for art, qty in data_rows:
                # Конвертируем артикул METEOR в LaggarTT если нужно
                meteor_art, meteor_name = self.find_laggar_art_from_input(art)

                if meteor_art:
                    # Находим подключение и тип радиатора по артикулу
                    mask = self.radiators_df['Артикул'].astype(str).str.strip() == meteor_art
                    product = self.radiators_df[mask]
                    if not product.empty:
                        conn = product.iloc[0].get('Connection', '')
                        rad_type = product.iloc[0].get('RadiatorType', '')
                        if conn and rad_type:
                            key = (f"{conn} {rad_type}", meteor_art)
                            self.entry_values[key] = str(qty)
                            total_loaded += 1
                            total_qty += qty
                        else:
                            print(f"[WARNING] Не удалось определить параметры для артикула: {art}")
                    else:
                        print(f"[WARNING] Артикул не найден в матрице: {art}")
                else:
                    print(f"[INFO] Аналог не найден для артикула: {art}")

            # Обновляем матрицу
            self.interface_builder.show_selected_matrix()
            self.global_highlight()

            # Показываем сообщение об успехе
            messagebox.showinfo("Успех", f"Загружено артикулов: {total_loaded}\nОбщее количество: {total_qty}")

        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось обработать спецификацию LaggarTT:\n{str(e)}")
            print(f"Ошибка обработки: {traceback.format_exc()}")

    def _process_foreign_specification(self, df: pd.DataFrame, file_path: str):
        """
        Обрабатывает чужую спецификацию (парсинг названий и подбор аналогов)
        ИЛИ прямой импорт артикулов LaggarTT (если is_article_column == True).
        Версия 2.5 — исправлена двойная загрузка XLSX.
        """
        import re
        
        try:
            print(f"\n[PROCESS] Начало обработки файла: {os.path.basename(file_path)}")
            print(f"[PROCESS] Размер DataFrame до фильтрации: {df.shape}")
            
            # Сохраняем исходные заголовки, если они есть
            original_headers = None
            if not df.empty:
                first_row = df.iloc[0].astype(str).str.lower()
                if any('наименование' in str(cell) or 'колич' in str(cell) for cell in first_row):
                    original_headers = df.iloc[0].copy()
                    df = df.iloc[1:].reset_index(drop=True)
                    print(f"[PROCESS] Удалена строка с заголовками, новый размер: {df.shape}")

            # 🔥 ПРОВЕРКА: Является ли файл спецификацией LaggarTT?
            if self._is_laggar_specification(df):
                print("[PROCESS] Обнаружена спецификация LaggarTT. Прямой импорт артикулов.")
                self._process_laggar_specification(df, file_path)
                return  # 🔥 ВАЖНО: выходим, чтобы не было двойной загрузки

            # Фильтрация: оставляем только строки с радиаторами
            filtered_rows = []
            for idx, row in df.iterrows():
                # Собираем полный текст строки
                full_text = ' '.join(str(cell) for cell in row if pd.notna(cell))
                
                # ========== ОЧИСТКА ТЕКСТА ОТ МУСОРА ==========
                # Удаляем нумерацию разделов типа "1. ", "2. ", "2.1 "
                full_text = re.sub(r'^\s*\d{1,2}\.\s*', '', full_text)
                full_text = re.sub(r'\s+\d{1,2}\.\s+', ' ', full_text)
                
                # Удаляем всё до первого значимого слова (радиатор или бренд)
                # Но только если до него больше 30 символов мусора
                rad_match = re.search(
                    r'(радиатор|kermi|purmo|buderus|oasis|prado|evra|royal|korado|valfex|rommer|lemax|stelrad|ferroli|vogel)',
                    full_text,
                    re.IGNORECASE
                )
                if rad_match and rad_match.start() > 30:
                    full_text = full_text[rad_match.start():]
                
                # Удаляем спецсимволы и двойные пробелы
                full_text = re.sub(r'\s+', ' ', full_text).strip()
                
                if self._is_radiator_row_loose(full_text):
                    filtered_rows.append(row)
                    
            if not filtered_rows:
                messagebox.showwarning("Предупреждение", "В файле не найдено строк, похожих на радиаторы.")
                return

            df_filtered = pd.DataFrame(filtered_rows, columns=df.columns)
            print(f"[PROCESS] После фильтрации радиаторов: {df_filtered.shape}")

            if original_headers is not None:
                df_filtered.columns = original_headers

            self.last_loaded_foreign_spec_path = file_path
            name_col_idx, qty_col_idx = self.select_columns_interactive(df_filtered, file_path)
            if name_col_idx is None or qty_col_idx is None:
                return

            # 🔥 Проверяем флаг is_article_column из результата выбора столбцов
            is_article_column = False
            if hasattr(self, '_last_column_selection_result') and self._last_column_selection_result:
                is_article_column = self._last_column_selection_result.get('is_article_column', False)
                print(f"[PROCESS] is_article_column = {is_article_column}")
            
            # 🔥 Если это артикулы LaggarTT — сразу в матрицу
            if is_article_column:
                print("[PROCESS] Режим прямого импорта артикулов LaggarTT в матрицу")
                self._process_article_import_to_matrix(df_filtered, name_col_idx, qty_col_idx)
                return  # 🔥 ВАЖНО: выходим, чтобы не было двойной загрузки

            # ========== ОБЫЧНЫЙ РЕЖИМ: парсинг названий ==========
            # Создаём нормализатор
            normalizer = SpecNormalizer(debug=False)

            # ========== ПЕРВЫЙ ПРОХОД: сбор всех данных с суммированием дубликатов ==========
            # Используем словарь для суммирования количеств одинаковых названий
            name_to_qty = {}
            name_to_full_text = {}
            skipped_empty = 0
            skipped_zero_qty = 0
            
            print(f"\n[PROCESS] Первый проход: сбор и суммирование {len(df_filtered)} строк...")
            print("-" * 80)
            
            for i, (index, row) in enumerate(df_filtered.iterrows()):
                if name_col_idx < len(row) and qty_col_idx < len(row):
                    original_name = row.iloc[name_col_idx]
                    qty_str = row.iloc[qty_col_idx]
                else:
                    continue
                
                # Приводим название к строке и очищаем
                original_name_str = str(original_name).strip() if original_name is not None else ""
                qty_str_safe = str(qty_str).strip() if qty_str is not None else ""
                
                # ========== ПРОПУСКАЕМ ЯВНО ПУСТЫЕ СТРОКИ ==========
                if not original_name_str:
                    skipped_empty += 1
                    continue
                
                # Парсим количество
                try:
                    qty = self.spec_generator.parse_quantity(qty_str_safe)
                except (ValueError, TypeError):
                    qty = 0
                
                if qty <= 0:
                    skipped_zero_qty += 1
                    continue
                
                # ========== СУММИРУЕМ ДУБЛИКАТЫ ==========
                if original_name_str in name_to_qty:
                    old_qty = name_to_qty[original_name_str]
                    new_qty = old_qty + qty
                    name_to_qty[original_name_str] = new_qty
                else:
                    name_to_qty[original_name_str] = qty
                    name_to_full_text[original_name_str] = ' '.join(str(cell) for cell in row if pd.notna(cell)).strip()
            
            print(f"\n[PROCESS] ИТОГИ ПЕРВОГО ПРОХОДА:")
            print(f"[PROCESS]   Уникальных названий: {len(name_to_qty)}")
            print(f"[PROCESS]   Пропущено пустых: {skipped_empty}")
            print(f"[PROCESS]   Пропущено нулевых: {skipped_zero_qty}")
            
            total_qty_before = sum(name_to_qty.values())
            print(f"[PROCESS]   Общее количество (суммированное): {total_qty_before}")
            
            # ========== ВТОРОЙ ПРОХОД: поиск аналогов для каждого уникального названия ==========
            data_for_table = []
            total_processed = 0
            total_found = 0
            total_not_found = 0
            
            print(f"\n[PROCESS] Второй проход: поиск аналогов для {len(name_to_qty)} уникальных названий...")
            print("-" * 80)
            
            for name_key, qty in name_to_qty.items():
                total_processed += 1
                original_name_str = name_key
                full_text_for_parsing = name_to_full_text.get(name_key, original_name_str)
                
                meteor_art = None
                meteor_name = None
                source = "Ожидает ручного подбора"
                match_confidence = 0
                
                # ========== ПРИОРИТЕТ 1: РУЧНЫЕ ПАТТЕРНЫ ==========
                search_text = full_text_for_parsing if full_text_for_parsing and len(full_text_for_parsing) > len(original_name_str) else original_name_str
                
                pattern_match = self.pattern_manager.find_match(search_text)
                if not pattern_match:
                    pattern_match = self.pattern_manager.find_match(original_name_str)
                
                if pattern_match:
                    conn = pattern_match['connection']
                    rt = pattern_match['rad_type']
                    h = pattern_match['height']
                    l = pattern_match['length']
                    meteor_art, meteor_name = self.find_meteor_analog(conn, rt, h, l)
                    if meteor_art:
                        source = "Ручной паттерн (обучено)"
                        match_confidence = 95 if 'K-боковое' in conn else 100
                        total_found += 1
                
                # ========== ПРИОРИТЕТ 2: АВТОМАТИЧЕСКИЙ ПАРСИНГ ==========
                if not meteor_art:
                    parsed = normalizer.normalize_and_extract(full_text_for_parsing if full_text_for_parsing else original_name_str)
                    
                    if parsed.recognized and parsed.confidence >= 0.5:
                        meteor_art, meteor_name = self.find_meteor_analog(
                            parsed.connection, parsed.rad_type, parsed.height, parsed.length
                        )
                        
                        if not meteor_art and parsed.connection == "VK-левое" and parsed.rad_type in ('20', '21', '22'):
                            meteor_art, meteor_name = self.find_meteor_analog(
                                "VK-правое", parsed.rad_type, parsed.height, parsed.length
                            )
                            if meteor_art:
                                parsed.connection = "VK-правое"
                        
                        if meteor_art:
                            total_found += 1
                            base_conf = parsed.confidence * 100
                            match_confidence = min(base_conf, 100)
                            source = f"Авто ({parsed.source}, увер.{int(match_confidence)}%)"
                            if parsed.brand:
                                source += f" [{parsed.brand}]"
                        else:
                            total_not_found += 1
                
                # ========== ПОИСК ПО АРТИКУЛУ (если не нашли) ==========
                if not meteor_art:
                    art_match = re.search(r'\b(77246\d{5})\b', original_name_str)
                    if art_match:
                        extracted_art = art_match.group(1)
                        meteor_art, meteor_name = self.find_laggar_by_meteor_art(extracted_art)
                        if meteor_art:
                            total_found += 1
                            source = "Авто (по артикулу METEOR)"
                            match_confidence = 100
                
                data_for_table.append({
                    "Наименование": original_name_str,
                    "Кол-во": qty,
                    "Наименование LaggarTT": meteor_name if meteor_name else "",
                    "Артикул LaggarTT": meteor_art if meteor_art else "",
                    "Источник": source,
                    "Уверенность": f"{match_confidence}%" if match_confidence > 0 else ""
                })
            
            print(f"\n[PROCESS] ========== ФИНАЛЬНАЯ СТАТИСТИКА ==========")
            print(f"[PROCESS] Всего уникальных названий: {len(name_to_qty)}")
            print(f"[PROCESS] Найдено аналогов: {total_found}")
            print(f"[PROCESS] Не найдено аналогов: {total_not_found}")
            print(f"[PROCESS] Общее количество радиаторов: {total_qty_before}")
            print(f"[PROCESS] ===============================================")

            correspondence_df = pd.DataFrame(data_for_table)
            if correspondence_df.empty:
                messagebox.showwarning("Предупреждение", "Не удалось извлечь ни одного радиатора.")
                return

            # Показываем таблицу соответствия
            self.show_correspondence_table(correspondence_df)

        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось обработать файл:\n{str(e)}")
            print(f"Ошибка обработки: {traceback.format_exc()}")

    # ========== 🔥 НОВЫЙ МЕТОД: прямой импорт артикулов LaggarTT ==========
    def _process_article_import_to_matrix(self, df: pd.DataFrame, art_col_idx: int, qty_col_idx: int):
        """
        Прямой импорт артикулов LaggarTT/METEOR сразу в матрицу.
        Используется когда пользователь в ColumnSelector указал столбец с артикулами.
        Работает аналогично _process_laggar_specification, но для PDF и Excel/CSV.
        """
        print("[ARTICLE_IMPORT] ========== НАЧАЛО ПРЯМОГО ИМПОРТА АРТИКУЛОВ ==========")
        print(f"[ARTICLE_IMPORT] Размер DataFrame: {df.shape}")
        print(f"[ARTICLE_IMPORT] Столбец артикулов: {art_col_idx}, столбец количества: {qty_col_idx}")
        
        try:
            # Используем словарь для суммирования количеств одинаковых артикулов
            art_to_qty = {}
            skipped_empty = 0
            skipped_zero_qty = 0
            
            for i, (index, row) in enumerate(df.iterrows()):
                if art_col_idx < len(row) and qty_col_idx < len(row):
                    art_value = row.iloc[art_col_idx]
                    qty_value = row.iloc[qty_col_idx]
                else:
                    continue
                
                art_str = str(art_value).strip() if art_value is not None else ""
                qty_str = str(qty_value).strip() if qty_value is not None else ""
                
                if not art_str:
                    skipped_empty += 1
                    continue
                
                # Парсим количество
                try:
                    qty = self.spec_generator.parse_quantity(qty_str)
                except (ValueError, TypeError):
                    qty = 0
                
                if qty <= 0:
                    skipped_zero_qty += 1
                    continue
                
                # Очищаем артикул — оставляем только цифры
                art_clean = re.sub(r'\D', '', art_str)
                
                if len(art_clean) >= 10:
                    # Берём последние 10 цифр (на случай если есть префикс)
                    art_clean = art_clean[-10:]
                
                # Суммируем дубликаты
                if art_clean in art_to_qty:
                    art_to_qty[art_clean] += qty
                    print(f"[ARTICLE_IMPORT] ДУБЛИКАТ: {art_clean}, +{qty} = {art_to_qty[art_clean]}")
                else:
                    art_to_qty[art_clean] = qty
                    print(f"[ARTICLE_IMPORT] НОВЫЙ: {art_clean}, qty={qty}")
            
            print(f"\n[ARTICLE_IMPORT] ИТОГИ СБОРА:")
            print(f"[ARTICLE_IMPORT]   Уникальных артикулов: {len(art_to_qty)}")
            print(f"[ARTICLE_IMPORT]   Пропущено пустых: {skipped_empty}")
            print(f"[ARTICLE_IMPORT]   Пропущено нулевых: {skipped_zero_qty}")
            
            # Очищаем текущие значения в матрице
            self.entry_values.clear()
            
            total_loaded = 0
            total_qty = 0
            not_found = 0
            
            for art_clean, qty in art_to_qty.items():
                # Конвертируем артикул METEOR в LaggarTT если нужно
                meteor_art, meteor_name = self.find_laggar_art_from_input(art_clean)
                
                if meteor_art:
                    # Находим радиатор в едином DataFrame
                    mask = self.radiators_df['Артикул'].astype(str).str.strip() == meteor_art
                    product = self.radiators_df[mask]
                    
                    if not product.empty:
                        conn = product.iloc[0].get('Connection', '')
                        rad_type = product.iloc[0].get('RadiatorType', '')
                        
                        if conn and rad_type:
                            key = (f"{conn} {rad_type}", meteor_art)
                            self.entry_values[key] = str(qty)
                            total_loaded += 1
                            total_qty += qty
                            print(f"[ARTICLE_IMPORT] ✅ {art_clean} → {meteor_art} ({conn} {rad_type}) — {qty} шт.")
                        else:
                            not_found += 1
                            print(f"[ARTICLE_IMPORT] ⚠️ {art_clean} → {meteor_art} (не удалось определить параметры)")
                    else:
                        not_found += 1
                        print(f"[ARTICLE_IMPORT] ⚠️ {art_clean} → {meteor_art} (НЕ НАЙДЕН в матрице)")
                else:
                    not_found += 1
                    print(f"[ARTICLE_IMPORT] ❌ {art_clean} — аналог не найден")
            
            print(f"\n[ARTICLE_IMPORT] ========== ФИНАЛЬНАЯ СТАТИСТИКА ==========")
            print(f"[ARTICLE_IMPORT] Всего артикулов: {len(art_to_qty)}")
            print(f"[ARTICLE_IMPORT] Загружено: {total_loaded}")
            print(f"[ARTICLE_IMPORT] Не найдено: {not_found}")
            print(f"[ARTICLE_IMPORT] Общее количество: {total_qty}")
            
            # Обновляем матрицу
            self.interface_builder.show_selected_matrix()
            self.global_highlight()
            
            # Показываем сообщение об успехе
            messagebox.showinfo(
                "Успех", 
                f"Загружено артикулов: {total_loaded}\n"
                f"Общее количество: {total_qty}"
            )
            
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось обработать артикулы:\n{str(e)}")
            print(f"Ошибка импорта артикулов: {traceback.format_exc()}")

    def detect_columns(self, df):
        """Определяет столбцы с наименованием и количеством"""
        name_col = None
        qty_col = None
        # Ищем столбцы по возможным названиям
        for col in df.columns:
            col_lower = str(col).lower()
            if 'наименование' in col_lower or 'art' in col_lower or 'код' in col_lower:
                name_col = col
            elif 'кол-во' in col_lower or 'количество' in col_lower or 'qty' in col_lower:
                qty_col = col
        # Если не нашли стандартные названия - анализируем содержимое
        if name_col is None or qty_col is None:
            for col in df.columns:
                # Проверяем, есть ли в столбце данные, похожие на радиаторы
                sample_values = df[col].dropna().head(5).astype(str)
                if any('радиатор' in v.lower() or 'radiator' in v.lower() for v in sample_values):
                    name_col = col
                # Проверяем на числовые значения для количества
                elif all(v.replace('.', '').isdigit() for v in sample_values):
                    qty_col = col
        # Если после анализа все равно не определили - берем первые два столбца
        if name_col is None:
            name_col = df.columns[0]
        if qty_col is None and len(df.columns) > 1:
            qty_col = df.columns[1]
        return name_col, qty_col

    def is_radiator(self, name):
        """Проверяет, является ли строка описанием радиатора"""
        name_lower = name.lower()
        return any(x in name_lower for x in ['радиатор', 'radiator', 'k-profil', 'vk-profil']) or \
            re.match(r'^[cv]\s*\d+', name, re.IGNORECASE)

    def log_message(self, message):
        """Логирует сообщение в окно лога или консоль"""
        try:
            if hasattr(self, 'log_window') and self.log_window and self.log_window.winfo_exists():
                if hasattr(self.log_window, 'log_text'):
                    self.log_window.log_text.config(state='normal')
                    self.log_window.log_text.insert(tk.END, message + "\n")
                    self.log_window.log_text.config(state='disabled')
                    self.log_window.log_text.see(tk.END)
                    self.log_window.update()
        except Exception as e:
            print(f"[Лог не записан в окно]: {e}")
        print(message)

    def transfer_to_matrix(self, tree, correspondence_df):
        """Алиас для transfer_all_to_matrix для обратной совместимости"""
        self.transfer_all_to_matrix(tree, correspondence_df)

    def _set_meteor_analog(self, tree, item, connection, rad_type, length, height, dialog):
        """Устанавливает выбранный аналог в таблицу соответствия"""
        # Фильтруем единый DataFrame
        mask = (
            (self.radiators_df['Connection'] == connection) &
            (self.radiators_df['RadiatorType'] == int(rad_type)) &
            (self.radiators_df['Наименование'].str.contains(f"/{height}/{length}", na=False, regex=False))
        )
        match = self.radiators_df[mask]
        
        if not match.empty:
            product = match.iloc[0]
            meteor_art = str(product['Артикул']).strip()
            meteor_name = str(product['Наименование']).strip()
            # Обновляем строку в таблице
            values = list(tree.item(item, "values"))
            values[2] = meteor_name  # Аналог Meteor
            values[3] = meteor_art   # Артикул Meteor
            values[4] = "Выбрано вручную"  # Комментарий
            tree.item(item, values=values)
            # Сохраняем соответствие в файле mappings.json
            mappings_file = self.resource_path("mappings.json")
            mappings = {}
            if os.path.exists(mappings_file):
                try:
                    with open(mappings_file, 'r', encoding='utf-8') as f:
                        mappings = json.load(f)
                except:
                    mappings = {}
            # Сохраняем ключевые параметры для последующего сопоставления
            mappings[values[0]] = {
                'meteor_art': meteor_art,
                'meteor_name': meteor_name,
                'connection': connection,
                'rad_type': rad_type,
                'height': height,
                'length': length,
                'comment': "Выбрано вручную"
            }
            with open(mappings_file, 'w', encoding='utf-8') as f:
                json.dump(mappings, f, ensure_ascii=False, indent=2)
            dialog.destroy()
        else:
            messagebox.showerror("Ошибка", f"Радиатор {length}x{height} мм не найден в матрице")

    def get_meteor_name_by_art(self, art: str) -> str:
        """Возвращает наименование LaggarTT по артикулу."""
        mask = self.radiators_df['Артикул'].astype(str).str.strip() == str(art).strip()
        match = self.radiators_df[mask]
        if not match.empty:
            return str(match.iloc[0]['Наименование'])
        return ""

    def _apply_pattern_to_similar_names(self, tree, original_name, rad_type, height, length, connection):
        """Автоматически применяет сохраненный шаблон к похожим названиям"""
        # Получаем все элементы в Treeview
        all_items = tree.get_children()
        # Анализируем оригинальное название для создания шаблона поиска
        # (например, ищем все названия с тем же форматом "Valve Compact тип VС XX-XXX-XXX")
        base_pattern = re.sub(r'\d+-\d+-\d+', r'\d+-\d+-\d+', original_name)
        base_pattern = re.escape(base_pattern)
        base_pattern = base_pattern.replace(r'\d\+', r'(\d+)')
        for item in all_items:
            item_values = tree.item(item, "values")
            item_name = item_values[0]
            # Пропускаем уже сопоставленные элементы
            if item_values[2]:  # Если уже есть аналог
                continue
            # Проверяем, соответствует ли название шаблону
            match = re.search(base_pattern, item_name)
            if match:
                try:
                    # Извлекаем параметры из названия
                    item_rad_type = match.group(1)
                    item_height = int(match.group(2))
                    item_length = int(match.group(3))
                    # Ищем аналог с теми же параметрами, но возможно другой длиной/высотой
                    sheet_name = f"{connection} {rad_type}"
                    if sheet_name in self.sheets:
                        data = self.sheets[sheet_name]
                        item_pattern = f"/{item_height}/{item_length}"
                        item_match = data[data['Наименование'].str.contains(item_pattern, na=False)]
                        if not item_match.empty:
                            product = item_match.iloc[0]
                            meteor_art = str(product['Артикул']).strip()
                            meteor_name = str(product['Наименование']).strip()
                            # Обновляем строку в таблице соответствий
                            new_values = list(item_values)
                            new_values[2] = meteor_name
                            new_values[3] = meteor_art
                            new_values[4] = "Автоматическое сопоставление"
                            tree.item(item, values=new_values)
                except (IndexError, ValueError):
                    continue

    def _apply_meteor_analog(self, tree, item, values, connection_type, rad_type, height, length, original_name, dialog):
        """
        Применяет выбранный аналог METEOR и обновляет шаблон.
        Анализирует ключевые признаки в названии радиатора конкурента.
        """
        # Анализируем название радиатора для выделения ключевых признаков
        connection_type = connection_type.strip().lower()
        connection_side = ""
        if "нижнее подключение" in original_name.lower() or "universal" in original_name.lower():
            connection_type = "VK"
            connection_side = "правое"  # по умолчанию считаем, что справа
        if "боковое подключение" in original_name.lower():
            connection_type = "K"
            connection_side = "боковое"
        if "справа" in original_name.lower():
            connection_side = "правое"
        elif "слева" in original_name.lower():
            connection_side = "левое"
        # Обновляем шаблон с учётом найденных признаков
        if connection_type and connection_side:
            self.pattern_db.add_pattern(
                original_name=original_name,
                connection_type=connection_type,
                connection_side=connection_side,
                rad_type=rad_type,
                height=height,
                length=length,
                meteor_article=values[3],  # допустим, артикул или другое
                meteor_name=values[2]      # наименование из столбца
            )
        # Обновление значений в таблице
        tree.item(item, values=values)
        # Закрываем диалоговое окно
        dialog.destroy()

      
    def build_radiator_data(self):
        """
        Заглушка для обратной совместимости. 
        Раньше строила структуру для быстрого поиска по параметрам.
        """
        # Можно ничего не делать или построить упрощенную версию
        self.radiator_data = {}
        print("[INFO] build_radiator_data: используется единый DataFrame")
        # При необходимости здесь можно построить индекс для быстрого поиска

    def show_diagnostics_window(self, decision_log, parsed_rows, proceed_callback):
        """Окно диагностики подбора: лог рассуждений + таблица распознанных признаков"""
        window = tk.Toplevel(self.root)
        window.title("Диагностика подбора")
        window.geometry("1300x800")
        main_frame = ttk.Frame(window)
        main_frame.pack(fill="both", expand=True, padx=10, pady=10)
        log_label = ttk.Label(main_frame, text="Ход рассуждений:", font=("Segoe UI", 10, "bold"))
        log_label.pack(anchor="w")
        log_text = tk.Text(main_frame, height=12, wrap="word", font=("Consolas", 9))
        log_text.pack(fill="x", expand=False, pady=(0, 10))
        log_text.insert("1.0", "\n".join(decision_log))
        log_text.config(state="disabled")
        table_label = ttk.Label(main_frame, text="Распознанные строки:", font=("Segoe UI", 10, "bold"))
        table_label.pack(anchor="w")
        tree_frame = ttk.Frame(main_frame)
        tree_frame.pack(fill="both", expand=True)
        columns = ["Оригинальное наименование", "Тип", "Высота", "Длина", "Подключение",
                "Аналог METEOR", "Комментарий"]
        tree = ttk.Treeview(tree_frame, columns=columns, show="headings", height=20)
        for col in columns:
            tree.heading(col, text=col)
            tree.column(col, width=140, anchor="w")
        for row in parsed_rows:
            tree.insert("", "end", values=[
                row['Оригинальное наименование'],
                row['Тип'],
                row['Высота'],
                row['Длина'],
                row['Подключение'],
                row['Аналог METEOR'],
                row['Комментарий']
            ])
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)
        button_frame = ttk.Frame(main_frame)
        button_frame.pack(fill="x", pady=10)
        def on_continue():
            window.destroy()
            proceed_callback(parsed_rows)
        ttk.Button(button_frame, text="Продолжить к таблице соответствия", command=on_continue).pack(side="right")


    def _set_meteor_analog_and_save_pattern(self, tree, item, original_name, connection_type, rad_type, length, height, dialog):
        """
        Устанавливает аналог LaggarTT, сохраняет паттерн и 
        автоматически переподбирает все остальные строки таблицы.
        
        Важно: для типов 20/21/22 с VK-левым подключением —
        сохраняет паттерн как VK-правое, т.к. эти радиаторы 
        универсальные симметричные.
        """
        print(f"\n[SET_ANALOG] ========================================")
        print(f"[SET_ANALOG] Название: '{original_name}'")
        print(f"[SET_ANALOG] Параметры: connection={connection_type}, type={rad_type}, h={height}, l={length}")
        
        # ========== ПРАВИЛО ДЛЯ УНИВЕРСАЛЬНЫХ СИММЕТРИЧНЫХ ТИПОВ ==========
        # Если пользователь выбрал VK-левое для типа 20/21/22 —
        # ищем и сохраняем паттерн как VK-правое, потому что в матрице LaggarTT
        # эти типы только универсальные (правые).
        search_connection = connection_type
        saved_connection = connection_type
        
        if connection_type == "VK-левое" and rad_type in ('20', '21', '22'):
            search_connection = "VK-правое"
            saved_connection = "VK-правое"
            print(f"[SET_ANALOG] Тип {rad_type} универсальный → ищу и сохраняю как VK-правое")
        
        # Шаг 1: Ищем аналог в едином DataFrame
        try:
            mask = (
                (self.radiators_df['Connection'] == search_connection) &
                (self.radiators_df['RadiatorType'] == int(rad_type)) &
                (self.radiators_df['Наименование'].str.contains(f"/{height}/{length}", na=False, regex=False))
            )
            matching_rows = self.radiators_df[mask]
        except Exception as e:
            print(f"[SET_ANALOG] Ошибка поиска в DataFrame: {e}")
            matching_rows = pd.DataFrame()
        
        if not matching_rows.empty:
            found_row = matching_rows.iloc[0]
            meteor_art = str(found_row['Артикул'])
            meteor_name = str(found_row['Наименование'])
            
            # Обновляем строку в таблице
            values = list(tree.item(item, "values"))
            values[2] = meteor_name
            values[3] = meteor_art
            values[4] = "Выбрано вручную (обучено)"
            tree.item(item, values=values)
            
            # Сохраняем паттерн с исправленным подключением
            print(f"[SET_ANALOG] Сохраняю паттерн с connection={saved_connection}...")
            meteor_params = {
                'connection': saved_connection,
                'rad_type': rad_type,
                'height': height,
                'length': length
            }
            self.pattern_manager.learn_pattern(original_name, meteor_params, meteor_art, meteor_name)
            
            # ПРИМЕНЯЕМ ВСЕ ПАТТЕРНЫ КО ВСЕЙ ТАБЛИЦЕ
            print(f"[SET_ANALOG] Применяю все паттерны к таблице...")
            updated_count = self.apply_saved_patterns_to_table(tree)
            
            dialog.destroy()
            
            if updated_count > 0:
                messagebox.showinfo(
                    "Аналог выбран и применён",
                    f"Для '{original_name}' выбран аналог LaggarTT.\n"
                    f"Подключение: {search_connection}\n"
                    f"Размер: {height}×{length}, тип {rad_type}\n"
                    f"✅ Автоматически обновлено ещё {updated_count} строк в таблице."
                )
            else:
                messagebox.showinfo(
                    "Аналог выбран",
                    f"Для '{original_name}' выбран аналог LaggarTT.\n"
                    f"Подключение: {search_connection}\n"
                    f"Размер: {height}×{length}, тип {rad_type}\n"
                    f"Других похожих радиаторов в таблице не найдено."
                )
        else:
            # Если не найден — пробуем с другими подключениями
            print(f"[SET_ANALOG] Не найден с подключением {search_connection}, пробую другие...")
            self._find_and_apply_any_analog(tree, item, original_name, saved_connection, rad_type, length, height, dialog)
    
    def _find_and_apply_any_analog(self, tree, item, original_name, desired_connection, rad_type, length, height, dialog):
        """
        Если аналог не найден с желаемым подключением — пробует другие.
        
        Важно: для типов 20/21/22 VK-левое бессмысленно искать,
        т.к. эти радиаторы универсальные симметричные.
        """
        # Порядок перебора: сначала VK-правое, потом VK-левое, потом K-боковое
        
        # Если искомый тип — универсальный симметричный (20/21/22),
        # то VK-левое искать бессмысленно
        if rad_type in ('20', '21', '22'):
            possible_connections = ["VK-правое", "K-боковое"]
        else:
            possible_connections = ["VK-правое", "VK-левое", "K-боковое"]
        
        # Убираем desired_connection из списка, если оно там есть
        # (его уже пробовали в вызывающем методе)
        if desired_connection in possible_connections:
            possible_connections.remove(desired_connection)
        
        for connection in possible_connections:
            try:
                mask = (
                    (self.radiators_df['Connection'] == connection) &
                    (self.radiators_df['RadiatorType'] == int(rad_type)) &
                    (self.radiators_df['Наименование'].str.contains(f"/{height}/{length}", na=False, regex=False))
                )
                matching_rows = self.radiators_df[mask]
            except:
                continue
            
            if not matching_rows.empty:
                found_row = matching_rows.iloc[0]
                meteor_art = str(found_row['Артикул'])
                meteor_name = str(found_row['Наименование'])
                
                values = list(tree.item(item, "values"))
                values[2] = meteor_name
                values[3] = meteor_art
                values[4] = f"Выбрано вручную (обучено, исп. {connection})"
                tree.item(item, values=values)
                
                # ========== ПРАВИЛО ДЛЯ УНИВЕРСАЛЬНЫХ ТИПОВ ==========
                # Сохраняем паттерн с ЖЕЛАЕМЫМ подключением,
                # но для типов 20/21/22 — всегда VK-правое
                saved_connection = desired_connection
                if rad_type in ('20', '21', '22') and desired_connection == "VK-левое":
                    saved_connection = "VK-правое"
                    print(f"[SET_ANALOG] Тип {rad_type} универсальный → сохраняю паттерн как VK-правое")
                
                meteor_params = {
                    'connection': saved_connection,
                    'rad_type': rad_type,
                    'height': height,
                    'length': length
                }
                self.pattern_manager.learn_pattern(original_name, meteor_params, meteor_art, meteor_name)
                
                updated_count = self.apply_saved_patterns_to_table(tree)
                
                dialog.destroy()
                
                messagebox.showwarning(
                    "Аналог выбран (внимание)",
                    f"Для '{original_name}' выбран аналог LaggarTT.\n"
                    f"Желаемое подключение: {desired_connection}\n"
                    f"Фактически использовано: {connection}\n"
                    f"Паттерн сохранён с подключением: {saved_connection}\n"
                    f"Автоматически подобрано ещё {updated_count} строк."
                )
                return
        
        # Если совсем не найден
        dialog.destroy()
        messagebox.showerror(
            "Ошибка",
            f"Не найден аналог LaggarTT для параметров:\n"
            f"Тип: {rad_type}, Высота: {height}, Длина: {length}\n"
            f"Подключение: {desired_connection}"
        )
            
    def _find_any_meteor_analog(self, tree, item, original_name, desired_connection, rad_type, length, height, dialog):
        """Ищет аналог METEOR с любым подключением, если с желаемым не найден"""
        # Пробуем все возможные подключения
        possible_connections = ["VK-правое", "VK-левое", "K-боковое"]
        
        for connection in possible_connections:
            sheet_name = f"{connection} {rad_type}"
            if sheet_name in self.sheets:
                df = self.sheets[sheet_name]
                height_pattern = f"/{height}/"
                length_str = str(length)
                matching_rows = df[df['Наименование'].str.contains(height_pattern, na=False, regex=False) & \
                                df['Наименование'].str.contains(length_str, na=False, regex=False)]

                if not matching_rows.empty:
                    found_row = matching_rows.iloc[0]
                    meteor_art = str(found_row['Артикул'])
                    meteor_name = str(found_row['Наименование'])
                    
                    # Обновляем строку в таблице
                    values = list(tree.item(item, "values"))
                    values[2] = meteor_name
                    values[3] = meteor_art
                    values[4] = f"Выбрано вручную (использовано {connection})"
                    tree.item(item, values=values)

                    # Сохраняем паттерн с желаемым подключением пользователя (ПРИОРИТЕТ)
                    meteor_params = {
                        'connection': desired_connection,  # Сохраняем желаемое подключение пользователя
                        'rad_type': rad_type,
                        'height': height,
                        'length': length
                    }
                    
                    print(f"[LEARNING] Сохранение паттерна с желаемым подключением пользователя: {desired_connection}")
                    print(f"[LEARNING] Фактически использован аналог с подключением: {connection}")
                    self.pattern_manager.learn_pattern(original_name, meteor_params, meteor_art, meteor_name)
                    
                    # НЕМЕДЛЕННО применяем ВСЕ шаблоны ко всей таблице соответствия
                    print(f"[LEARNING] Немедленное применение шаблонов ко всей таблице соответствия...")
                    updated_count = self.apply_saved_patterns_to_table(tree)
                    
                    dialog.destroy()
                    
                    messagebox.showwarning(
                        "Аналог выбран (внимание)",
                        f"Для '{original_name}' выбран аналог LaggarTT.\n"
                        f"Желаемое подключение: {desired_connection}\n"
                        f"Фактическое подключение: {connection}\n"
                        f"Программа запомнила желаемое подключение для будущих подборов.\n"
                        f"Автоматически подобрано ещё {updated_count} аналогичных радиаторов."
                    )
                    return
        
        # Если не найден ни один аналог
        dialog.destroy()
        messagebox.showerror(
            "Ошибка",
            f"Не найден аналог METEOR для параметров:\n"
            f"Тип: {rad_type}, Высота: {height}, Длина: {length}\n"
            f"Подключение: {desired_connection}"
        )

    def save_mappings_to_db(self, tree):
        """
        Применяет ВСЕ существующие шаблоны из базы к строкам таблицы, где еще не подобран аналог.
        Используется как кнопка для принудительного переподбора.
        """
        # Применяем ВСЕ шаблоны к таблице
        updated_count = self.apply_saved_patterns_to_table(tree)
        
        # Показываем сообщение об успехе
        if updated_count > 0:
            messagebox.showinfo("Успех", f"Шаблоны применены. Обновлено строк: {updated_count}")
        else:
            messagebox.showinfo("Информация", "Нет новых соответствий для применения")

    def load_correspondence_dict(self):
        """
        Загружает словарь соответствий.
        Вместо файла используем пустой список по умолчанию.
        """
        self.correspondence_dict = []
    
    def save_correspondence_dict(self):
        """
        Сохраняет текущий словарь соответствий.
        Теперь ничего не делает, так как файл не используется.
        """
        print("[INFO] Словарь соответствий не сохраняется в файл")      
                
    def apply_saved_patterns_to_table(self, tree):
        """
        Применяет ВСЕ сохранённые паттерны к таблице соответствия.
        Обновляет строки, если найден подходящий паттерн.
        
        Важно: строки с ручным выбором ("Выбрано вручную") НЕ перезаписываются.
        
        Возвращает количество обновлённых строк.
        """
        if tree is None:
            return 0
            
        all_items = tree.get_children()
        if not all_items:
            return 0
        
        all_patterns = self.pattern_manager.get_all_patterns()
        if not all_patterns:
            return 0
        
        print(f"[APPLY_PATTERNS] Применяю {len(all_patterns)} паттернов к {len(all_items)} строкам...")
        
        # Приоритеты источников
        source_priority = {
            "learned": 3,
            "converted": 2,
            "default": 1
        }
        
        updated_count = 0
        
        for item in all_items:
            try:
                values = list(tree.item(item, "values"))
            except Exception:
                continue
                
            if len(values) < 5:
                continue
            
            original_name = values[0]
            current_meteor_art = values[3] if len(values) > 3 else ""
            current_source = values[4] if len(values) > 4 else ""
            
            # ========== ЗАЩИТА РУЧНОГО ВЫБОРА ==========
            manual_keywords = ["выбрано вручную", "вручную (обучено)", "выбрано вручную (обучено)"]
            if any(kw in current_source.lower() for kw in manual_keywords):
                continue
            
            # Определяем приоритет текущего источника
            current_priority = 0
            if "обучено" in current_source.lower():
                current_priority = 2
            elif "авто" in current_source.lower() or current_meteor_art.strip():
                current_priority = 1
            
            # Ищем лучший подходящий паттерн
            best_match = None
            best_priority = 0
            
            for pattern_data in all_patterns:
                try:
                    regex_pattern = pattern_data.get("pattern", "")
                    if not regex_pattern:
                        continue
                    
                    compiled = re.compile(regex_pattern, re.IGNORECASE)
                    match = compiled.search(original_name)
                    
                    if not match:
                        continue
                    
                    # Определяем приоритет паттерна
                    source = pattern_data.get("source", "default")
                    pattern_priority = source_priority.get(source, 1)
                    
                    if pattern_priority <= best_priority:
                        continue
                    
                    # Извлекаем параметры
                    extracted_type = pattern_data.get("rad_type", "10")
                    extracted_height = pattern_data.get("height", 500)
                    extracted_length = pattern_data.get("length", 1000)
                    extracted_connection = pattern_data.get("connection", "VK-правое")
                    
                    # Если есть именованные группы — используем их
                    groupdict = match.groupdict() if hasattr(match, 'groupdict') else {}
                    
                    if groupdict:
                        if "type" in groupdict and groupdict["type"]:
                            extracted_type = groupdict["type"]
                        if "height" in groupdict and groupdict["height"]:
                            try:
                                extracted_height = int(groupdict["height"])
                            except ValueError:
                                pass
                        if "length" in groupdict and groupdict["length"]:
                            try:
                                extracted_length = int(groupdict["length"])
                            except ValueError:
                                pass
                        
                        # Спецобработка Лидеи
                        if "code" in groupdict and groupdict["code"]:
                            code = groupdict["code"]
                            try:
                                digits = re.sub(r'\D', '', code)
                                if len(digits) >= 2:
                                    first_digit = int(digits[0])
                                    height_map = {3: 300, 4: 400, 5: 500, 6: 600, 9: 900}
                                    extracted_height = height_map.get(first_digit, extracted_height)
                                    if len(digits) >= 2:
                                        extracted_length = int(digits[1:]) * 100
                            except:
                                pass
                            
                            if "brand" in groupdict:
                                brand = groupdict["brand"].lower()
                                extracted_connection = 'K-боковое' if brand in ['лк', 'lk'] else 'VK-правое'
                    
                    elif len(match.groups()) >= 3:
                        try:
                            extracted_type = match.group(1)
                            extracted_height = int(match.group(2))
                            extracted_length = int(match.group(3))
                        except:
                            pass
                    
                    # Проверяем валидность
                    try:
                        extracted_height = int(extracted_height)
                        extracted_length = int(extracted_length)
                    except (ValueError, TypeError):
                        continue
                    
                    if not (300 <= extracted_height <= 900 and 400 <= extracted_length <= 3000):
                        continue
                    
                    best_priority = pattern_priority
                    best_match = {
                        "connection": extracted_connection,
                        "rad_type": extracted_type,
                        "height": extracted_height,
                        "length": extracted_length,
                        "source": source
                    }
                    
                except re.error:
                    continue
                except Exception:
                    continue
            
            # Применяем лучший паттерн, если он лучше текущего
            if best_match and best_priority > current_priority:
                meteor_art, meteor_name = self.find_meteor_analog(
                    best_match["connection"],
                    best_match["rad_type"],
                    best_match["height"],
                    best_match["length"]
                )
                
                if meteor_art:
                    values[2] = meteor_name
                    values[3] = meteor_art
                    
                    if best_match.get("source") == "learned":
                        values[4] = "Авто (обучено)"
                    elif best_match.get("source") == "converted":
                        values[4] = "Авто (конвертированный)"
                    else:
                        values[4] = "Авто (шаблон)"
                    
                    tree.item(item, values=values)
                    updated_count += 1
                    
                    print(f"[APPLY_PATTERNS] ✅ '{original_name[:50]}...' → {best_match['rad_type']}/{best_match['height']}/{best_match['length']}")
        
        print(f"[APPLY_PATTERNS] Обновлено строк: {updated_count}")
        return updated_count

    def get_expected_meteor_art(self, original_name):
        """Возвращает ожидаемый артикул METEOR для данного названия"""
        match = self.pattern_manager.find_match(original_name)
        if match:
            meteor_art, _ = self.find_meteor_analog(
                match['connection'],
                match['rad_type'],
                match['height'], 
                match['length']
            )
            return meteor_art
        return None

    def show_pattern_debug_window(self):
        """Окно отладки работы шаблонов"""
        debug_window = tk.Toplevel(self.root)
        debug_window.title("Отладка шаблонов")
        debug_window.geometry("1200x700")
        
        # Главный фрейм
        main_frame = ttk.Frame(debug_window)
        main_frame.pack(fill="both", expand=True, padx=10, pady=10)
        
        # Верхняя панель с кнопками
        control_frame = ttk.Frame(main_frame)
        control_frame.pack(fill="x", pady=(0, 10))
        
        ttk.Button(control_frame, text="Обновить данные", 
                command=lambda: self.update_debug_info(debug_text)).pack(side="left", padx=5)
        ttk.Button(control_frame, text="Проверить все шаблоны", 
                command=lambda: self.test_all_patterns(debug_text)).pack(side="left", padx=5)
        ttk.Button(control_frame, text="Экспорт в файл", 
                command=lambda: self.export_debug_info(debug_text)).pack(side="left", padx=5)
        
        # Область вывода информации
        debug_text = tk.Text(main_frame, wrap="word", font=("Consolas", 9))
        debug_text.pack(fill="both", expand=True)
        
        # Добавляем прокрутку
        scrollbar = ttk.Scrollbar(debug_text)
        scrollbar.pack(side="right", fill="y")
        debug_text.config(yscrollcommand=scrollbar.set)
        scrollbar.config(command=debug_text.yview)
        
        # Первоначальная загрузка информации
        self.update_debug_info(debug_text)

    def select_meteor_analog_improved(self, tree, correspondence_df, parent_window=None):
        selected_items = tree.selection()
        if not selected_items:
            messagebox.showwarning("Ошибка", "Выберите строку для сопоставления")
            return
        # 🔥 НЕ устанавливаем _modal_window_open = True здесь!
        # Потому что главное окно уже скрыто, и мы находимся внутри таблицы соответствия
        item = selected_items[0]
        original_name = tree.item(item, "values")[0]
        # 🔥 Родитель — окно таблицы соответствия
        parent_window = self.correspondence_manager._correspondence_window
        # 🔥 НЕ вызываем self.root.withdraw() — оно уже скрыто
        self.meteor_selector = MeteorSelector(
            parent=parent_window,
            main_app=self,
            close_callback=self._on_meteor_selector_closed
        )
        self.meteor_selector.show_analog_selector(tree, item, original_name)
        # 🔥 Делаем окно модальным (захват фокуса)
        if hasattr(self.meteor_selector, 'selector_window'):
            selector_win = self.meteor_selector.selector_window
            if selector_win and selector_win.winfo_exists():
                selector_win.grab_set()
                selector_win.focus_force()

    def _on_meteor_selector_closed(self):
        """Вызывается при закрытии окна подбора аналога"""
        # 🔥 Ничего не делаем с self.root — оно и так скрыто
        # Фокус автоматически возвращается в родительское окно (таблицу соответствия)
        pass

    def get_all_meteor_analogs(self):
        """
        Возвращает список всех возможных аналогов METEOR.
        Здесь можно подключить реальную базу или Excel.
        """
        return [
            {"name": "METEOR Classic VK-Profil 22/500/900 ra", "article": "MT-22-500-900"},
            {"name": "METEOR Classic K-Profil 11/500/600 ra", "article": "MT-11-500-600"},
            {"name": "METEOR Universal VK 20/300/1000", "article": "MT-20-300-1000"},
            # и т.д.
        ]

    def get_meteor_type_mapping(self, original_type, brand_keywords=""):
        """
        Преобразует тип радиатора конкурента в тип METEOR
        Kermi 12 -> METEOR 21, остальные без изменений
        """
        original_type_str = str(original_type).strip()
        
        # Проверяем наличие Kermi в названии или ключевых словах
        is_kermi = 'kermi' in str(brand_keywords).lower()
        
        # ТОЛЬКО для Kermi: тип 12 -> METEOR 21
        if is_kermi and original_type_str == '12':
            print(f"[TYPE MAPPING] Kermi 12 -> METEOR 21")
            return '21'
        
        # Все остальные типы остаются без изменений
        return original_type_str

    def show_correspondence_table(self, correspondence_df):
        self._modal_window_open = True
        if self.root.winfo_viewable():
            self.root.withdraw()
        
        def on_table_created(correspondence_manager):
            if correspondence_manager and correspondence_manager._correspondence_tree:
                updated = self.apply_saved_patterns_to_table(correspondence_manager._correspondence_tree)
                if updated > 0:
                    print(f"[INFO] Применено паттернов: {updated}")
        
        self.correspondence_manager = CorrespondenceManager(
            parent=self.root,
            matrix_callback=self.transfer_all_to_matrix,
            select_analog_callback=self.select_meteor_analog_improved,
            on_table_created_callback=on_table_created
        )
        self.correspondence_manager.show_correspondence_table(correspondence_df)

    def transfer_all_to_matrix(self, transfer_data=None):
        closed_by_user = transfer_data.get('closed_by_user', False) if transfer_data else False

        if closed_by_user:
            # Пользователь закрыл таблицу — показываем главное окно
            if not self.root.winfo_viewable():
                self.root.deiconify()
            self.root.focus_force()
            self.root.lift()
            self.restore_window_position()
            return

        if transfer_data:
            correspondence_data = transfer_data['correspondence_data']
            transferred_count = transfer_data['transferred_count']
            saved_correspondence_data = transfer_data.get('saved_correspondence_data')
            if saved_correspondence_data is not None:
                self.correspondence_manager._saved_correspondence_data = saved_correspondence_data
        else:
            return

        actual_transferred = 0
        for item_data in correspondence_data:
            original_name = item_data['Оригинальное наименование']
            qty = item_data['Количество']
            meteor_art = item_data['Артикул LaggarTT']
            if not meteor_art or not str(meteor_art).strip() or qty <= 0:
                continue
            try:
                # Ищем радиатор по артикулу в едином DataFrame
                meteor_art_clean = str(meteor_art).strip()
                mask = self.radiators_df['Артикул'].astype(str).str.strip() == meteor_art_clean
                product = self.radiators_df[mask]
                
                if product.empty:
                    continue
                    
                # Получаем подключение и тип из найденного продукта
                conn = product.iloc[0].get('Connection', '')
                rad_type = product.iloc[0].get('RadiatorType', '')
                
                if not conn or not rad_type:
                    continue
                    
                key = (f"{conn} {rad_type}", meteor_art_clean)
                current_value = self.entry_values.get(key, "")
                if current_value and current_value.strip():
                    try:
                        current_qty = int(current_value)
                        new_value = str(current_qty + qty)
                    except ValueError:
                        new_value = f"{current_value}+{qty}"
                else:
                    new_value = str(qty)
                self.entry_values[key] = new_value
                actual_transferred += 1
            except Exception as e:
                print(f"[ERROR] Ошибка переноса '{original_name}': {e}")
                continue

        self.interface_builder.show_selected_matrix()
        self.global_highlight()

        if actual_transferred > 0:
            messagebox.showinfo("Успех", f"Перенесено {actual_transferred} позиций в матрицу\nДанные сохранены для таблицы соответствия")
        else:
            messagebox.showinfo("Информация", "Нет данных для переноса\nДанные сохранены для таблицы соответствия")

        if actual_transferred > 0:
            self.root.after(100, self.preview_spec)

    def save_correspondence_table(self, tree):
        """
        Сохраняет текущее состояние таблицы соответствия в Excel или CSV файл.
        Имя файла по умолчанию формируется на основе имени исходного загруженного файла.
        """
        # Проверяем, есть ли данные в таблице
        items = tree.get_children()
        if not items:
            messagebox.showinfo("Информация", "Таблица соответствия пуста.")
            return

        try:
            # --- Формируем имя файла по умолчанию ---
            default_filename = "Таблица соответствия переподбора на радиаторы METEOR"
            
            # Если есть путь к последнему загруженному файлу, формируем имя на его основе
            if self.last_loaded_foreign_spec_path:
                try:
                    # Получаем имя файла без пути и расширения
                    original_filename = os.path.splitext(os.path.basename(self.last_loaded_foreign_spec_path))[0]
                    # Формируем новое имя
                    default_filename = f"{original_filename} - переподбора на радиаторы METEOR"
                except Exception as e:
                    print(f"[WARNING] Ошибка формирования имени файла: {e}")
                    # Если ошибка, используем имя по умолчанию
            
            # Открываем диалог сохранения файла
            file_path = filedialog.asksaveasfilename(
                defaultextension=".xlsx",
                initialfile=default_filename, # <-- Используем сформированное имя
                filetypes=[
                    ("Excel Files", "*.xlsx"),
                    ("CSV Files", "*.csv"),
                    ("All Files", "*.*")
                ],
                title="Сохранить таблицу соответствия"
            )

            if not file_path:
                return  # Пользователь отменил сохранение

            # Получаем заголовки столбцов
            columns = tree["columns"]
            headers = [tree.heading(col)["text"] for col in columns]

            # Собираем данные из строк
            data = []
            for item in items:
                values = tree.item(item, "values")
                # Убедимся, что у нас есть все значения для столбцов
                row = list(values[:len(columns)])
                # Если значений меньше, чем столбцов, добавляем пустые строки
                while len(row) < len(columns):
                    row.append("")
                data.append(row)

            # Создаем DataFrame
            # ИСПРАВЛЕНО: Проверяем, что список data не пуст, прежде чем создавать DataFrame
            if data:
                df = pd.DataFrame(data, columns=headers)

                # Определяем тип файла по расширению и сохраняем
                if file_path.lower().endswith('.csv'):
                    df.to_csv(file_path, index=False, sep=';', encoding='utf-8-sig')
                    messagebox.showinfo("Успех", f"Таблица соответствия сохранена в CSV:\n{file_path}")
                else:
                    df.to_excel(file_path, index=False)
                    messagebox.showinfo("Успех", f"Таблица соответствия сохранена в Excel:\n{file_path}")
            else:
                 messagebox.showinfo("Информация", "Нет данных для сохранения.")

        except Exception as e:
            error_msg = f"Ошибка при сохранении таблицы соответствия: {str(e)}"
            messagebox.showerror("Ошибка", error_msg)
            print(error_msg)
            import traceback
            traceback.print_exc()

    def get_correspondence_data_from_tree(self, tree):
        """Получает данные из Treeview и возвращает DataFrame"""
        if not tree or not tree.winfo_exists():
            return None
            
        items = tree.get_children()
        if not items:
            return None
            
        try:
            # Получаем заголовки столбцов
            columns = tree["columns"]
            headers = [tree.heading(col)["text"] for col in columns]
            
            # Собираем данные из строк
            rows_data = []
            for item in items:
                values = tree.item(item, "values")
                row = list(values[:len(columns)])
                while len(row) < len(columns):
                    row.append("")
                rows_data.append(row)
            
            if rows_data:
                return pd.DataFrame(rows_data, columns=headers)
            return None
            
        except Exception as e:
            print(f"Ошибка получения данных из Treeview: {e}")
            return None


    def get_correspondence_data_as_df(self):
        if self.correspondence_manager:
            return self.correspondence_manager.get_correspondence_data()
        return None

    def toggle_tooltips(self):
        """Включает/выключает подсказки при наведении"""
        if self.show_tooltips_var.get():
            # Включаем подсказки - обработчики уже привязаны
            pass
        else:
            # Выключаем подсказки - скрываем текущую, если есть
            self.hide_tooltip_on_leave()

    def open_price_list(self):
        try:
            price_list_path = self.resource_path("Прайс-лист.xlsx")
            if os.path.exists(price_list_path):
                os.startfile(price_list_path)
            else:
                messagebox.showerror("Ошибка", f"Файл не найден по пути: {price_list_path}")
        except Exception as e:
            messagebox.showerror("Ошибка", f"Ошибка открытия файла: {str(e)}")


    def open_project_form(self):
        try:
            project_form_path = self.resource_path("Формуляр для регистрации проектов.xlsm")
            if os.path.exists(project_form_path):
                os.startfile(project_form_path)
            else:
                messagebox.showerror("Ошибка", "Файл 'Формуляр для регистрации проектов.xlsm' не найден.")
        except Exception as e:
            messagebox.showerror("Ошибка", f"Ошибка открытия файла: {str(e)}")

    def show_info(self, info_type):
        if info_type == "help":
            help_text = """
            ИНСТРУКЦИЯ ПО ИСПОЛЬЗОВАНИЮ ПРОГРАММЫ "ПОДБОР РАДИАТОРОВ LaggarTT"
            1. ОСНОВНЫЕ ВОЗМОЖНОСТИ:
            - Подбор радиаторов по типу, размерам и подключению
            - Автоматический расчет кронштейнов
            - Формирование спецификаций 
            - Импорт данных из существующих спецификаций (xlsx/pdf), при импорте программа автоматически суммирует одинаковые 
              артикулы. Поддерживается загрузка спецификаций других производителей (в разработке)
            2. ПОРЯДОК РАБОТЫ:
            2.1. Выбор параметров:
            - В левой части окна выберите:
            * Вид подключения (VK-правое, VK-левое, K-боковое)
            * Тип радиатора (10, 11, 20, 21, 22, 30, 33)
            * Тип крепления (настенные/напольные кронштейны или без крепления)
            * Скидки (при необходимости)
            2.2. Заполнение матрицы:
            - В центральной таблице укажите количество радиаторов для нужных размеров
            - Можно вводить значения вида "1+2" для сложения количеств
            - Для просмотра характеристик радиатора наведите курсор на ячейку, используйте чекбокс "Показывать параметры"
            2.3. Формирование спецификации:
            - Нажмите "Предпросмотр" для проверки данных
            - В окне предпросмотра можно:
            * Удалить ненужные позиции (правой кнопкой мыши)
            * Добавить дополнительные кронштейны
            * Скопировать артикулы или количества (клик по заголовку столбца)
            - Сохраните спецификацию
            3. ДОПОЛНИТЕЛЬНЫЕ ФУНКЦИИ:
            3.1. Информационные материалы:
            - В меню "Информация" доступны:
            * Прайс-лист
            * Формуляр для регистрации проектов
            * Техническая документация
            * Сертификаты
            4. ТЕХНИЧЕСКАЯ ПОДДЕРЖКА:
            При возникновении вопросов обращайтесь:
            - Электронная почта: mt@laggartt.ru
            """
            messagebox.showinfo("Инструкция", help_text)
        elif info_type == "agreement":
            agreement_text = """
            ЛИЦЕНЗИОННОЕ СОГЛАШЕНИЕ
            НА ИСПОЛЬЗОВАНИЕ ПРОГРАММНОГО ОБЕСПЕЧЕНИЯ "NexTT"
            Настоящее Лицензионное соглашение (далее – «Соглашение») регулирует условия использования программного обеспечения «NexTT» (далее – «ПО»), распространяемого на безвозмездной основе.
            1. Права на интеллектуальную собственность
            1.1. Программное обеспечение, включая его исходный код, является интеллектуальной собственностью ООО «Термотехника Энгельс» (далее – «Правообладатель»).
            1.2. Любое несанкционированное копирование, модификация или распространение ПО запрещено.
            Реквизиты Правообладателя:
            ООО «Термотехника Энгельс»
            Россия, Саратовская область, г. Энгельс,
            Проспект Ф. Энгельса, 139
            Официальный сайт: https://laggartt.ru
            2. Назначение ПО
            2.1. Программное обеспечение предназначено для формирования спецификаций на радиаторы LaggarTT в соответствии с программой поставки ООО «Термотехника Энгельс».
            3. Условия использования результатов работы ПО
            3.1. Результаты, полученные с использованием ПО, носят оценочный характер и не могут рассматриваться как точные данные.
            3.2. ПО предназначено исключительно для предварительной оценки оборудования и не может служить основанием для проектных решений без дополнительной проверки.
            3.3. Использование ПО не освобождает Пользователя от соблюдения действующих отраслевых стандартов (DIN, ГОСТ), а также территориальных норм и правил.
            3.4. Пользователь самостоятельно несет ответственность за:
            корректность подбора оборудования;
            соответствие материалов и компонентов требованиям проекта;
            последствия, вызванные некорректным использованием ПО.
            3.5. ООО «Термотехника Энгельс» не несет ответственности за ущерб, возникший в результате применения данных, полученных с использованием ПО.
            4. Условия распространения и использования ПО
            4.1. Пользователь вправе устанавливать и использовать ПО на любом количестве компьютеров, в том числе в локальной сети организации.
            4.2. Использование ПО разрешено несколькими сотрудниками при условии соблюдения настоящего Соглашения.
            5. Срок действия и изменения
            5.1. Действие настоящего Соглашения распространяется на версию ПО, актуальную на дату его выпуска.
            5.2. ООО «Термотехника Энгельс» оставляет за собой право вносить изменения в номенклатуру оборудования без дополнительного уведомления Пользователей.
            ООО «Термотехника Энгельс»
            (01.2026)
            """
            messagebox.showinfo("Лицензионное соглашение", agreement_text)        

    def update_radiator_types(self):
        """
        Обновляет список доступных типов радиаторов в зависимости от выбранного вида подключения.
        Восстанавливает последний выбранный тип для текущего подключения или ищет запасной вариант.
        """
        # Очищаем фрейм с типами
        for widget in self.radiator_frame.winfo_children():
            widget.destroy()

        # Определяем доступные типы в зависимости от подключения
        connection = self.connection_var.get()
        if connection == "VK-левое":
            available_types = ["10", "11", "30", "33"]
        else: # VK-правое, K-боковое
            available_types = ["10", "11", "20", "21", "22", "30", "33"]

        # --- НАЧАЛО ИЗМЕНЕНИЙ ---
        # Определяем, какой тип установить, основываясь на последнем выборе для этого подключения
        new_conn = connection
        last_type_for_this_conn = self.last_type_per_connection.get(new_conn, "10")

        if last_type_for_this_conn in available_types:
            # Тип уже был выбран ранее для этого подключения и доступен — восстанавливаем его
            self.radiator_type_var.set(last_type_for_this_conn)
        else:
            # Тип ещё не выбирался для этого подключения или недоступен — ищем запасной вариант
            fallback = "10"
            # Ищем последний выбранный тип из других подключений, отличный от "10"
            for conn in ["VK-правое", "K-боковое", "VK-левое"]:
                t = self.last_type_per_connection.get(conn, "10")
                if t != "10":
                    fallback = t
                    break

            # Применяем правило подстановки аналога к запасному варианту (как в 195-й)
            if fallback == "20":
                fallback = "30"
            elif fallback in ("21", "22"):
                fallback = "33"

            # Устанавливаем запасной вариант, если он доступен, иначе "10"
            if fallback in available_types:
                self.radiator_type_var.set(fallback)
            else:
                self.radiator_type_var.set("10")
        # --- КОНЕЦ ИЗМЕНЕНИЙ ---

        # Создаем контейнер и радиокнопки для доступных типов
        container = ttk.Frame(self.radiator_frame)
        container.pack(fill="x")

        # --- НОВОЕ: Создаем словарь для хранения кнопок типов ---
        self.radiator_type_buttons = {}
        # --- КОНЕЦ НОВОГО ---

        for r_type in available_types:
            # --- ИЗМЕНЕНИЕ: Создаем lambda функцию с замыканием для текущего значения r_type ---
            rb_command = lambda t=r_type: self.on_radiator_type_selected_from_radio(t)
            rb = ttk.Radiobutton(
                container,
                text=r_type,
                variable=self.radiator_type_var,
                value=r_type,
                command=rb_command
            )
            rb.pack(side="left", padx=5, pady=2)
            # --- НОВОЕ: Сохраняем ссылку на кнопку ---
            self.radiator_type_buttons[r_type] = rb
            # --- КОНЕЦ НОВОГО ---

        # Обновляем матрицу и подсвечиваем выбранное подключение и тип
        self.interface_builder.show_selected_matrix()
        # Вызов подсветки подключения теперь здесь, как в 195-й версии
        self.highlight_current_connection_radio()
        # Вызов подсветки типа при переключении подключения
        self.highlight_current_radiator_type()

    def get_available_screen_height(self):
        """
        Получает доступную высоту экрана БЕЗ панели задач
        Возвращает: (screen_height, available_height, taskbar_height)
        """
        screen_height = self.root.winfo_screenheight()
        
        # Метод 1: Получаем высоту рабочей области через root
        self.root.update_idletasks()
        
        # Метод 2: Используем временное максимализированное окно
        temp_window = tk.Toplevel(self.root)
        temp_window.withdraw()  # Скрываем
        temp_window.attributes('-fullscreen', True)
        temp_window.update_idletasks()
        available_height = temp_window.winfo_height()
        temp_window.destroy()
        
        # Вычисляем высоту панели задач
        taskbar_height = screen_height - available_height
        
        # Если кажется, что панели задач нет (маленькая разница), используем значение по умолчанию
        if taskbar_height < 10:
            taskbar_height = 40  # Стандартная высота панели задач Windows
        
        print(f"[DEBUG] Screen: {screen_height}, Available: {available_height}, Taskbar: {taskbar_height}")
        
        return screen_height, available_height, taskbar_height

    def toggle_window_position(self):
        """
        Переключает положение окна между верхом и низом.
        Если есть сохранённые manual_x/manual_y — использует их при переходе вниз.
        При переходе вверх — всегда x=0, y=0.
        """
        current = self.window_position_var.get()
        new_mode_is_top = not current
        self.window_position_var.set(new_mode_is_top)

        # Обновляем текст кнопки
        if new_mode_is_top:
            self.interface_builder.window_toggle_btn.config(text="▼ Вниз")
        else:
            self.interface_builder.window_toggle_btn.config(text="▲ Вверх")

        self.root.update_idletasks()
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        window_width = self.root.winfo_width()
        window_height = self.root.winfo_height()

        if new_mode_is_top:
            # Вверх: всегда x=0, y=0
            x = 0
            y = 0
            self.root.geometry(f"+{x}+{y}")
            
            # Сохраняем настройки в файл
            self.save_window_settings("top", None, None)
            
        else:
            # Вниз: загружаем сохраненные координаты из settings.json
            base_path = str(app_base_dir())
            settings_path = os.path.join(base_path, "settings.json")
            saved_x = None
            saved_y = None
            
            if os.path.exists(settings_path):
                try:
                    with open(settings_path, "r", encoding="utf-8") as f:
                        settings = json.load(f)
                        if "window_position" in settings:
                            window_settings = settings["window_position"]
                            if window_settings.get("mode") == "bottom":
                                x_val = window_settings.get("manual_x")
                                y_val = window_settings.get("manual_y")
                                if isinstance(x_val, int):
                                    saved_x = x_val
                                if isinstance(y_val, int) and y_val >= 0:
                                    saved_y = y_val
                except Exception as e:
                    print(f"Не удалось загрузить настройки окна: {e}")
            
            # Используем сохраненные координаты, если они есть
            if saved_x is not None and saved_y is not None:
                x = saved_x
                y = saved_y
                # Сохраняем координаты в атрибуты
                self.manual_window_x = x
                self.manual_window_y = y
            elif self.manual_window_x is not None and self.manual_window_y is not None:
                # Или используем уже загруженные ранее координаты
                x = self.manual_window_x
                y = self.manual_window_y
            else:
                # Стандартное положение (если нет сохраненных координат)
                x = 0
                y = screen_height - window_height - 80
                if y < 0:
                    y = 0
            
            self.root.geometry(f"+{x}+{y}")
            
            # Сохраняем настройки в файл
            self.save_window_settings("bottom", x, y)

        # Обновляем геометрию
        self.root.update_idletasks()

    def save_window_settings(self, mode, x=None, y=None):
        """
        Сохраняет настройки окна в файл settings.json
        mode: "top" или "bottom"
        x, y: координаты окна (только для режима "bottom")
        """
        try:
            base_path = str(app_base_dir())
            settings_path = os.path.join(base_path, "settings.json")
            
            # Загружаем существующие настройки или создаем новые
            settings = {}
            if os.path.exists(settings_path):
                try:
                    with open(settings_path, "r", encoding="utf-8") as f:
                        settings = json.load(f)
                except:
                    settings = {}
            
            # Обновляем настройки окна
            window_settings = {
                "mode": mode
            }
            
            if mode == "bottom" and x is not None and y is not None:
                window_settings["manual_x"] = x
                window_settings["manual_y"] = y
            
            settings["window_position"] = window_settings
            
            # Сохраняем в файл
            with open(settings_path, "w", encoding="utf-8") as f:
                json.dump(settings, f, ensure_ascii=False, indent=2)
                
        except Exception as e:
            print(f"Не удалось сохранить настройки окна: {e}")
        
    def highlight_current_radiator_type(self):
        """
        Подсвечивает активную радиокнопку типа радиатора мигающим бордовым цветом.
        """
        # Находим все Radiobutton'ы в radiator_frame
        buttons_to_highlight = []
        for widget in self.radiator_frame.winfo_children():
            if isinstance(widget, ttk.Frame): # Радиокнопки типов находятся внутри Frame
                for child in widget.winfo_children():
                    if isinstance(child, ttk.Radiobutton):
                        if child.cget("value") == self.radiator_type_var.get():
                            buttons_to_highlight.append(child)

        if not buttons_to_highlight:
            return # Нечего подсвечивать

        # Начинаем мигание
        self._start_blinking(buttons_to_highlight, 'Highlighted.TRadiobutton', 'TRadiobutton', 1200)

    def highlight_current_connection_radio(self):
        """
        Подсвечивает активную радиокнопку вида подключения мигающим бордовым цветом.
        """
        # Находим все Radiobutton'ы в connection_frame
        buttons_to_highlight = []
        for widget in self.connection_frame.winfo_children():
            if isinstance(widget, ttk.Radiobutton):
                if widget.cget("value") == self.connection_var.get():
                    buttons_to_highlight.append(widget)

        if not buttons_to_highlight:
            return # Нечего подсвечивать

        # Начинаем мигание
        self._start_blinking(buttons_to_highlight, 'Highlighted.TRadiobutton', 'TRadiobutton', 1200)

    def on_radiator_type_selected_from_radio(self, selected_type):
        """
        Новый вспомогательный метод, вызываемый при выборе типа через радиокнопку.
        Сохраняет выбранный тип для текущего подключения и обновляет интерфейс.
        """
        current_conn = self.connection_var.get()
        # Сохраняем выбранный тип для текущего вида подключения
        self.last_type_per_connection[current_conn] = selected_type
        # Обновляем отображение матрицы
        self.interface_builder.show_selected_matrix()
        # --- НАЧАЛО ИЗМЕНЕНИЯ ---
        # Подсвечиваем выбранную радиокнопку типа
        self.highlight_current_radiator_type()
        # Подсвечиваем ТЕКУЩУЮ радиокнопку подключения (как в 195-й версии)
        self.highlight_current_connection_radio()
  

    def _start_blinking(self, widgets, on_style, off_style, duration_ms):
        """Внутренний метод для мигания списка виджетов с проверкой на существование."""
        blink_interval_ms = 200  # Интервал мигания (200мс = 0.2 секунды)
        num_cycles = (duration_ms // blink_interval_ms) // 2  # Количество "вкл-выкл" циклов
        cycle_count = 0

        def blink_cycle():
            nonlocal cycle_count
            if cycle_count < num_cycles:
                # Переключаем стиль на "включённый", если виджет существует
                for w in widgets:
                    try:
                        # Проверяем, существует ли виджет в Tkinter
                        # w.winfo_exists() возвращает 1 если существует, 0 если нет
                        if w.winfo_exists():
                            w.config(style=on_style)
                    except tk.TclError:
                        # Виджет удален, игнорируем ошибку
                        continue
                self.root.after(blink_interval_ms, lambda: turn_off())
            else:
                # Заканчиваем, возвращаем стиль "выключен", если виджет существует
                for w in widgets:
                    try:
                        if w.winfo_exists():
                            w.config(style=off_style)
                    except tk.TclError:
                        # Виджет удален, игнорируем ошибку
                        continue

        def turn_off():
            nonlocal cycle_count
            # Переключаем стиль на "выключенный", если виджет существует
            for w in widgets:
                try:
                    if w.winfo_exists():
                        w.config(style=off_style)
                except tk.TclError:
                    # Виджет удален, игнорируем ошибку
                    continue
            cycle_count += 1
            self.root.after(blink_interval_ms, blink_cycle)

        blink_cycle() # Запускаем цикл мигания *внутри* основной функции

    def on_entry_focus_in(self, event):
        """Обработчик получения фокуса Entry"""
        entry = event.widget
        text = entry.get()
        # Если текст содержит '+' (длинная формула) или если текст длиннее 3 символов
        if '+' in text or len(text) > 3:
            # Выравниваем текст по правому краю
            entry.config(justify="right")
            # Устанавливаем курсор в конец текста
            entry.icursor(len(text))
            # Прокручиваем так, чтобы текст был виден полностью
            entry.xview_moveto(1.0)
        else:
            # Для коротких значений или пустых ячеек - центрируем
            entry.config(justify="center")
            if text:  # Если есть текст, курсор в конце
                entry.icursor(len(text))

    def set_cursor_and_scroll(self, entry, text):
        # Устанавливаем курсор в конец текста
        entry.icursor(len(text))
        # Прокручиваем так, чтобы последний символ был виден
        entry.xview_moveto(1.0)
        # Делаем курсор видимым
        entry.focus_set()

    def on_entry_focus_out(self, event, sheet_name, art):
        """Обработчик потери фокуса Entry"""
        entry = event.widget
        text = entry.get()
        # Всегда возвращаем центрирование текста при потере фокуса
        entry.config(justify="center")
        # Прокручиваем текст так, чтобы были видны последние символы
        if text:
            entry.xview_moveto(1.0)
        # Сохраняем значение
        if text:
            self.entry_values[(sheet_name, art)] = text
        else:
            self.entry_values.pop((sheet_name, art), None)
        # Обновляем цвета всех ячеек
        color = '#e6f3ff' if self.has_any_value() else 'white'
        for e in list(self.entries.values()):  # Создаем копию списка
            try:
                if e.winfo_exists():  # Проверяем, существует ли виджет
                    e.config(bg=color)
            except tk.TclError:
                continue

    def hide_tooltip_on_leave(self):
        """Скрывает подсказку при уходе курсора"""
        if hasattr(self, '_hover_tooltip') and self._hover_tooltip:
            try:
                # Проверяем, что окно еще существует
                if self._hover_tooltip.winfo_exists():
                    self._hover_tooltip.withdraw()
            except tk.TclError:
                # Окно уже уничтожено - игнорируем ошибку
                pass          

    def save_value(self, sheet_name, art):
        """Сохраняет значение из поля ввода"""
        entry = self.entries.get((sheet_name, art))
        if entry:
            value = entry.get()
            if value:
                self.entry_values[(sheet_name, art)] = value
            else:
                self.entry_values.pop((sheet_name, art), None)

    def create_tooltip(self, widget, product):
        # Создаем подсказку и сохраняем ссылку на виджете
        tooltip = tk.Toplevel(self.root)
        tooltip.wm_overrideredirect(True)
        tooltip.withdraw()
        widget._tooltip = tooltip  # Сохраняем ссылку на подсказку
        power = product.get('Мощность, Вт', '')
        power_text = f"Мощность: {power} Вт" if power else "Мощность: не указана"
        text = (f"Артикул: {product['Артикул']}\n"
                f"{power_text}\n"
                f"Вес: {product['Вес, кг']} кг\n"
                f"Объем: {product['Объем, м3']} м³")
        label = ttk.Label(tooltip, text=text, background="#ffffe0", relief="solid", padding=5)
        label.pack()
        widget.bind("<Enter>", lambda e: self.show_tooltip(tooltip, widget))
        widget.bind("<Leave>", lambda e: tooltip.withdraw())

    def show_tooltip(self, tooltip, widget):
        x = widget.winfo_rootx() + 25
        y = widget.winfo_rooty() + 25
        tooltip.wm_geometry(f"+{x}+{y}")
        tooltip.deiconify()

    def update_treeview(self, tree, spec_data):
        """Обновляет данные в Treeview"""
        tree.delete(*tree.get_children())
        for _, row in spec_data.iterrows():
            # Форматирование мощности с одним знаком после запятой
            if "Кронштейн" in str(row["Наименование"]):
                power_value = ""
            else:
                try:
                    power_float = float(row["Мощность, Вт"])
                    power_value = f"{power_float:.1f}".replace('.', ',')
                except (ValueError, TypeError):
                    power_value = ""
            
            formatted_row = [
                row["№"],
                row["Артикул"],
                row["Наименование"],
                power_value,  # Исправленное значение мощности
                f"{float(row['Цена, руб (с НДС)']):.2f}",
                f"{float(row['Скидка, %']):.2f}",
                f"{float(row['Цена со скидкой, руб (с НДС)']):.2f}",
                row["Кол-во"],
                f"{float(row['Сумма, руб (с НДС)']):.2f}"
            ]
            tree.insert("", "end", values=formatted_row)
        # Добавляем обновленную итоговую строку
        total_sum = spec_data["Сумма, руб (с НДС)"].sum()
        total_qty_radiators = sum(spec_data.query("Наименование.str.contains('Радиатор')")["Кол-во"].apply(self.spec_generator.parse_quantity))
        total_qty_brackets = sum(spec_data.query("Наименование.str.contains('Кронштейн')")["Кол-во"].apply(self.spec_generator.parse_quantity))
        tree.insert("", "end", values=[
            "Итого", "", "", "", "", "", "",
            f"{total_qty_radiators} / {total_qty_brackets}",
            f"{total_sum:.2f}"
        ], tags=("total",))
        tree.tag_configure("total", background="#e0e0e0", font=("Segoe UI", 9, "bold"))


    def _add_to_matrix_from_list(self, data_list):
        """Добавляет список данных в матрицу"""
        for item in data_list:
            key = (item['sheet_name'], item['art'])
            current_value = self.entry_values.get(key, "")
            
            if current_value and current_value.strip():
                try:
                    current_qty = int(current_value)
                    new_value = str(current_qty + item['qty'])
                except ValueError:
                    new_value = f"{current_value}+{item['qty']}"
            else:
                new_value = str(item['qty'])
                
            self.entry_values[key] = new_value
        
        # Обновляем матрицу
        self.interface_builder.show_selected_matrix()
        self.global_highlight()
    
    def restore_window_position(self):
        """Восстанавливает позицию окна в соответствии с текущим режимом и сохранёнными координатами"""
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        window_width = self.root.winfo_width()
        window_height = self.root.winfo_height()

        if self.window_position_var.get():  # Сверху
            x = 0
            y = 0
        else:  # Снизу
            if self.manual_window_x is not None and self.manual_window_y is not None:
                x = self.manual_window_x
                y = self.manual_window_y
            else:
                x = 0
                y = screen_height - window_height - 80
                if y < 0:
                    y = 0

        self.root.geometry(f"+{x}+{y}")

    def show_correspondence_table(self, correspondence_df):
        self._modal_window_open = True
        if self.root.winfo_viewable():
            self.root.withdraw()
        
        def on_table_created(correspondence_manager):
            if correspondence_manager and correspondence_manager._correspondence_tree:
                updated = self.apply_saved_patterns_to_table(correspondence_manager._correspondence_tree)
                if updated > 0:
                    print(f"[INFO] Применено паттернов: {updated}")
        
        self.correspondence_manager = CorrespondenceManager(
            parent=self.root,
            matrix_callback=self.transfer_all_to_matrix,
            select_analog_callback=self.select_meteor_analog_improved,
            on_table_created_callback=on_table_created
        )
        self.correspondence_manager.show_correspondence_table(correspondence_df)

    def _is_laggar_specification(self, df: pd.DataFrame) -> bool:
        """
        Определяет, является ли файл спецификацией LaggarTT (содержит артикулы 77246xxxxx или 77247xxxxx)
        Проверяет ВСЕ ячейки ВСЕГО DataFrame
        """
        # Паттерны для поиска артикулов
        meteor_pattern = re.compile(r'77246\d{5}')   # 77246xxxxx
        laggar_pattern = re.compile(r'77247\d{5}')   # 77247xxxxx
        
        found_articles = 0
        total_cells_checked = 0
        
        # Проходим по ВСЕМ строкам и ВСЕМ столбцам
        for row_idx in range(len(df)):
            row = df.iloc[row_idx]
            for col_idx in range(len(row)):
                cell = row.iloc[col_idx]
                if pd.isna(cell):
                    continue
                
                cell_str = str(cell)
                total_cells_checked += 1
                
                # Проверяем только если длина строки подходит (артикул 10 цифр + возможные символы)
                if len(cell_str) >= 10:
                    if meteor_pattern.search(cell_str) or laggar_pattern.search(cell_str):
                        found_articles += 1
                        print(f"[DETECT] Найден артикул в строке {row_idx}, столбце {col_idx}: {cell_str}")
                        if found_articles >= 3:
                            print(f"[DETECT] ✅ Обнаружена спецификация LaggarTT (найдено {found_articles} артикулов)")
                            return True
        
        print(f"[DETECT] ❌ Спецификация LaggarTT НЕ обнаружена (найдено {found_articles} артикулов, проверено {total_cells_checked} ячеек)")
        return False

    def highlight_filled_cells(self):
        """Подсвечивает заполненные ячейки"""
        has_values = False
        # Проверяем, есть ли хотя бы одно заполненное поле
        for (sheet_name, art), entry in self.entries.items():
            value = self.entry_values.get((sheet_name, art), "")
            if value:
                has_values = True
                break
        # Окрашиваем все ячейки
        for (sheet_name, art), entry in self.entries.items():
            value = self.entry_values.get((sheet_name, art), "")
            if value:
                # Заполненные ячейки - желтый цвет
                entry.config(background='#e6f3ff')  # Желтый цвет для заполненных ячеек
            else:
                if has_values:
                    # Незаполненные ячейки при наличии заполненных - голубой цвет
                    entry.config(background='#e6f3ff')
                else:
                    # Если нет заполненных ячеек - белый фон
                    entry.config(background='white')

    def _is_radiator_row_loose(self, row_text: str) -> bool:
        """
        УНИВЕРСАЛЬНАЯ ПРОВЕРКА: является ли строка описанием панельного радиатора.
        Версия 2.1 — добавлен отсев кронштейнов LaggarTT.
        """
        if not row_text or not isinstance(row_text, str):
            return False
        
        text_lower = row_text.lower().strip()
        
        # ========== 1. ЯВНЫЕ ИСКЛЮЧЕНИЯ (НЕ радиаторы) ==========
        exclusion_keywords = [
            # Конвекторы и встраиваемая техника
            'конвектор', 'convector', 'коралл', 'гольфстрим', 'изотерм',
            'встраиваени', 'встраива', 'в пол', 'напольный конвектор',
            'медно-алюминиевый', 'медноалюминиевый', 'внутрипольный',
            
            # Регистры и трубчатые
            'регистр', 'секционный', '2х рядный', '4х рядный', 'из трубы',
            'трубчатый', 'трубчаты', 'полотенцесушитель',
            
            # Арматура, фитинги, клапаны
            'арматура', 'фитинг', 'муфта', 'переходник', 'кран', 'клапан',
            'терморегулятор', 'термостатический', 'вентиль', 'узел нижнего',
            'термостатическая головка', 'головка', 'aqualink',
            
            # Насосы, баки, котлы
            'насос', 'бак', 'котел', 'горелка', 'дымоход',
            'воздухоотводчик', 'расширительный',
            
            # Трубы и фитинги
            'труба', 'трубка', 'сшитый полиэтилен', 'pe-x', 'pex',
            'металлопластик', 'металлополимер', 'евроконус',
            
            # Работы и услуги
            'работы', 'монтаж', 'пусконаладка', 'пусконаладочные',
            'гидравлическое испытание', 'промывка',
            
            # Электрическое
            'электрический', 'электро', 'тэн', 'кабель',
            'водонагреватель', 'бойлер',
            
            # Ридан и специфические не-радиаторы
            'ридан', 'rlv', 'tim (', 'rd222', 'rvd206',
            
            # Заголовки секций и разделов
            'жилая часть', 'секция', 'этаж',
            
            # ========== НОВОЕ: Артикулы и названия кронштейнов LaggarTT ==========
            'кронштейн', 'bracket',
            # Артикулы кронштейнов (начинаются с К)
            'к9.2l', 'к9.2r', 'к9.3-40', 'к9.3',
            'к15.4300', 'к15.4400', 'к15.4500', 'к15.4600', 'к15.4900',
            'к154н3100', 'к154н4100', 'к154н5100', 'к154н6100', 'к154н9100',
            'кнс430', 'кнс450', 'кнс470', 'кнс4100',
            'кнс550', 'кнс570', 'кнс5100',
            'кнс650', 'кнс670', 'кнс6100',
            # Английские версии
            'k9.2l', 'k9.2r', 'k9.3-40', 'k9.3',
            'k15.4300', 'k15.4400', 'k15.4500', 'k15.4600', 'k15.4900',
            'k154n3100', 'k154n4100', 'k154n5100', 'k154n6100', 'k154n9100',
            'kns430', 'kns450', 'kns470', 'kns4100',
            'kns550', 'kns570', 'kns5100',
            'kns650', 'kns670', 'kns6100',
        ]
        
        for keyword in exclusion_keywords:
            if keyword in text_lower:
                # Дополнительная проверка: если это заголовок секции — точно не радиатор
                if any(x in text_lower for x in ['жилая часть', 'секция', 'этаж']):
                    return False
                # Если это вентиль/узел/головка/кронштейн — точно не радиатор
                if any(x in text_lower for x in ['вентиль', 'узел нижнего', 'головка', 'термостатическая', 'кронштейн']):
                    return False
                # В остальных случаях продолжаем проверку
                if keyword in ['вентиль', 'узел нижнего', 'головка', 'кронштейн']:
                    return False
        
        # ========== 2. ЯВНЫЕ ВКЛЮЧЕНИЯ (точно радиаторы или их части) ==========
        inclusion_keywords = [
            # Базовые термины
            'радиатор', 'radiator',
            
            # Бренды панельных радиаторов
            'kermi', 'kermy', 'purmo', 'buderus', 'royal thermo',
            'royalthermo', 'evra', 'oasis', 'prado', 'korado',
            'valfex', 'rommer', 'lemax', 'stelrad', 'ferroli',
            'ruterm', 'forte', 'terma', 'korad', 'hiterm',
            'vogel', 'radson', 'hitachi', 'lidea',
            
            # Типы и серии Kermi
            'fk0', 'ftv', 'fkv', 'fto', 'fko',
            'profil-k', 'profil-v', 'profil- fto',
            
            # Типы и серии общие
            'k-profil', 'vk-profil', 'profil k', 'profil v',
            'compact', 'ventil', 'hygiene', 'planar',
            'classic', 'universal',
            
            # Типы подключения
            'нижнее подключение', 'боковое подключение',
            'нижнее правое', 'нижнее левое', 'нижним подключением',
            
            # Панельный
            'панельный', 'panel',
            
            # Стальной
            'стальной', 'steel',
        ]
        
        for keyword in inclusion_keywords:
            if keyword in text_lower:
                return True
        
        # ========== 3. ПРОВЕРКА ЧИСЛОВЫХ ПАТТЕРНОВ РАДИАТОРОВ ==========
        # Формат FTV 11 500/1200, FK0 22 500/1000
        pattern_kermi = r'(?:ftv|fkv|fk0|fto|fko)\s+\d{2}\s+\d{3,4}\s*/\s*\d{3,4}'
        if re.search(pattern_kermi, text_lower):
            return True
        
        # Формат: 22 500 1200, 33-500-1200, 11/500/1200
        pattern_triplet = r'\b(\d{2})\s*[-/\s]\s*(\d{3,4})\s*[-/\s]\s*(\d{3,4})\b'
        match = re.search(pattern_triplet, text_lower)
        if match:
            rad_type = match.group(1)
            try:
                height = int(match.group(2))
                length = int(match.group(3))
                valid_types = {'10', '11', '12', '20', '21', '22', '30', '33'}
                if rad_type in valid_types and 200 <= height <= 1000 and 400 <= length <= 3000:
                    return True
            except ValueError:
                pass
        
        # Формат: 500x800, 300х1000
        pattern_double = r'(\d{3,4})\s*[xх]\s*(\d{3,4})'
        if re.search(pattern_double, text_lower):
            return True
        
        # Формат PN/PB для Oasis
        pattern_oasis = r'\b(pn|pb)\s+\d{1,2}\s*[\-\s]\s*\d{1,2}\s*[\-\s]\s*\d{1,2}\b'
        if re.search(pattern_oasis, text_lower):
            return True
        
        return False

    def reset_cell_colors(self):
        """Возвращает стандартный цвет всем ячейкам"""
        for entry in self.entries.values():
            if hasattr(entry, 'original_bg'):
                entry.config(background=entry.original_bg)
            else:
                entry.config(background='white')

    def generate_spec(self, file_type="excel", tree=None):
        """Генерирует итоговую спецификацию (обертка для spec_generator)"""
        self.spec_generator.generate_spec(file_type, tree)

    def create_header_tooltip(self, tree, column, text):
        """Создает подсказку для конкретного заголовка столбца"""
        def show_tooltip(event):
            # Получаем координаты заголовка
            x = tree.winfo_rootx() + tree.column(column, 'x') 
            y = tree.winfo_rooty() - 20  # Сдвигаем выше заголовка
            # Создаем подсказку
            tooltip = tk.Toplevel(tree)
            tooltip.wm_overrideredirect(True)
            tooltip.wm_geometry(f"+{x}+{y}")
            label = ttk.Label(
                tooltip, 
                text=text, 
                background="#ffffe0", 
                relief="solid", 
                padding=5,
                font=("Segoe UI", 9)
            )
            label.pack()
            tooltip.after(300, tooltip.destroy)  # Автоматическое закрытие через 0.3 сек
        # Привязываем события
        tree.tag_bind(column, "<Enter>", show_tooltip)

    def on_treeview_motion(self, event, tree):
        """Обработчик движения мыши над Treeview"""
        x = event.x
        y = event.y
        # Получаем названия колонок из tree
        columns = [tree.heading(col)["text"] for col in tree["columns"]]
        # Определяем столбец под курсором
        column_id = tree.identify_column(x)
        if column_id and y < 25:  # 25px - высота заголовка
            column_index = int(column_id.replace('#', '')) - 1
            if 0 <= column_index < len(columns):
                column_name = columns[column_index]
                if column_name in ["Артикул", "Кол-во"]:
                    self.show_header_tooltip(tree, column_name, event.x_root, event.y_root)
                else:
                    self.hide_header_tooltip()
            else:
                self.hide_header_tooltip()
        else:
            self.hide_header_tooltip()

    def hide_header_tooltip(self):
        """Скрывает текущую подсказку"""
        if self.tooltip:
            self.tooltip.destroy()
            self.tooltip = None               

    def preview_spec(self):
        """Предпросмотр спецификации — во весь экран с кнопкой закрытия"""
        if hasattr(self, '_preview_window') and self._preview_window and self._preview_window.winfo_exists():
            self._preview_window.lift()
            self._preview_window.focus_force()
            return
        self.tooltip = None
        # Сохраняем значение из текущей активной ячейки (если есть)
        if self.root.focus_get() in self.entries.values():
            for (sheet_name, art), entry in self.entries.items():
                if entry == self.root.focus_get():
                    value = entry.get()
                    if value:
                        self.entry_values[(sheet_name, art)] = value
                    else:
                        self.entry_values.pop((sheet_name, art), None)
                    break
        spec_data = self.spec_generator.prepare_spec_data()
        if spec_data is None or spec_data.empty:
            messagebox.showwarning("Ошибка", "Нет данных для предпросмотра")
            return

        # Создание полноэкранного окна
        preview = tk.Toplevel(self.root)
        preview.title("Предпросмотр спецификации")
        preview.state('zoomed')

        # Главный контейнер
        main_frame = ttk.Frame(preview)
        main_frame.pack(fill="both", expand=True, padx=15, pady=15)

        # Фрейм таблицы
        tree_frame = ttk.Frame(main_frame)
        tree_frame.pack(fill="both", expand=True)

        columns = list(spec_data.columns)
        tree = ttk.Treeview(
            tree_frame,
            columns=columns,
            show="headings",
            selectmode="extended",
            style='Treeview'
        )
        tree.tag_configure('editable', foreground='blue')
        tree.bind('<Double-1>', lambda e: self.on_cell_double_click(e, tree, spec_data))
        tree.bind('<Return>', lambda e: self.on_cell_edit_finish(e, tree, spec_data))
        tree.bind('<FocusOut>', lambda e: self.on_cell_edit_finish(e, tree, spec_data))
        tree.bind("<Motion>", lambda e: self.on_treeview_motion(e, tree))
        tree.bind("<Leave>", lambda e: self.hide_header_tooltip())

        # Настройка столбцов
        col_widths = {
            "№": 50,
            "Артикул": 100,
            "Наименование": 370,
            "Мощность, Вт": 100,
            "Цена, руб (с НДС)": 150,
            "Скидка, %": 80,
            "Цена со скидкой, руб (с НДС)": 230,
            "Кол-во": 120,
            "Сумма, руб (с НДС)": 150
        }
        for col in columns:
            if col == "Артикул":
                tree.heading(col, text=col, command=lambda s=spec_data: self.spec_generator.copy_articul_column(s))
            elif col == "Кол-во":
                tree.heading(col, text=col, command=lambda s=spec_data: self.spec_generator.copy_quantity_column(s))
            else:
                tree.heading(col, text=col)
            width = col_widths.get(col, 100)
            anchor = "w" if col == "Наименование" else "center"
            tree.column(col, width=width, anchor=anchor)

        # Заполнение данных
        for index, row in spec_data.iterrows():
            power_value = "" if "Кронштейн" in str(row["Наименование"]) else row["Мощность, Вт"]
            formatted_row = [
                row["№"],
                str(row["Артикул"]),
                row["Наименование"],
                power_value,
                f"{float(row['Цена, руб (с НДС)']):.2f}".replace('.', ','),
                f"{float(row['Скидка, %']):.2f}".replace('.', ','),
                f"{float(row['Цена со скидкой, руб (с НДС)']):.2f}".replace('.', ','),
                row["Кол-во"],
                f"{float(row['Сумма, руб (с НДС)']):.2f}".replace('.', ',')
            ]
            tree.insert("", "end", values=formatted_row)

        # Итоговая строка
        total_sum = spec_data["Сумма, руб (с НДС)"].sum()
        total_qty_radiators = sum(spec_data.query("Наименование.str.contains('Радиатор')")["Кол-во"].apply(self.spec_generator.parse_quantity))
        total_qty_brackets = sum(spec_data.query("Наименование.str.contains('Кронштейн')")["Кол-во"].apply(self.spec_generator.parse_quantity))
        tree.insert("", "end", values=[
            "Итого", "", "", "", "", "", "",
            f"{total_qty_radiators} / {total_qty_brackets}",
            f"{total_sum:.2f}"
        ], tags=("total",))
        tree.tag_configure("total", background="#e0e0e0", font=("Segoe UI", 9, "bold"))

        # Прокрутка
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)

        # Фрейм итогов
        totals_frame = ttk.Frame(main_frame)
        totals_frame.pack(fill="x", pady=10)

        total_power = self.spec_generator.calculate_total_power(spec_data)
        total_weight, total_volume = self.spec_generator.calculate_totals(spec_data)
        self.totals_power_label = ttk.Label(totals_frame, text=f"Суммарная мощность: {self.spec_generator.format_power(total_power)}", font=("Segoe UI", 9, "bold"))
        self.totals_power_label.grid(row=0, column=0, padx=15, sticky="w")
        self.totals_weight_label = ttk.Label(totals_frame, text=f"Общий вес: {self.spec_generator.format_weight(total_weight)}", font=("Segoe UI", 9, "bold"))
        self.totals_weight_label.grid(row=0, column=1, padx=15, sticky="w")
        self.totals_volume_label = ttk.Label(totals_frame, text=f"Общий объём: {total_volume:.5f} м³", font=("Segoe UI", 9, "bold"))
        self.totals_volume_label.grid(row=0, column=2, padx=15, sticky="w")

        # === БЛОК СКИДОК В ПРЕДПРОСМОТРЕ (СПРАВА) ===
        discount_frame = ttk.Frame(totals_frame)
        discount_frame.grid(row=0, column=3, padx=(50, 0), sticky="e")
        ttk.Label(discount_frame, text="Скидка на радиаторы, %:").pack(side="left")
        radiator_entry = ttk.Entry(
            discount_frame,
            textvariable=self.radiator_discount_var,
            width=5,
            validate="key",
            validatecommand=(discount_frame.register(self.validate_discount), '%P')
        )
        radiator_entry.pack(side="left", padx=2)
        ttk.Label(discount_frame, text="кронштейны, %:").pack(side="left", padx=(10, 0))
        bracket_entry = ttk.Entry(
            discount_frame,
            textvariable=self.bracket_discount_var,
            width=5,
            validate="key",
            validatecommand=(discount_frame.register(self.validate_discount), '%P')
        )
        bracket_entry.pack(side="left", padx=2)
        # ===================================

        totals_frame.columnconfigure(3, weight=1)

        # Фрейм управления
        control_frame = ttk.Frame(main_frame)
        control_frame.pack(fill="x", pady=10)

        # Левая часть — кронштейны
        brackets_frame = ttk.Frame(control_frame)
        brackets_frame.pack(side="left", fill="x", expand=True)
        brackets_list = self.get_brackets_list()
        if brackets_list:
            ttk.Label(brackets_frame, text="Добавить кронштейн:").pack(side="left", padx=5)
            bracket_combobox = ttk.Combobox(brackets_frame, values=[b['Наименование'] for b in brackets_list], state="readonly", width=40)
            bracket_combobox.pack(side="left", padx=5)
            if brackets_list:
                bracket_combobox.current(0)
            ttk.Label(brackets_frame, text="Количество:").pack(side="left", padx=5)
            quantity_entry = ttk.Entry(brackets_frame, width=5, validate="key", validatecommand=(brackets_frame.register(self.validate_input), '%P'))
            quantity_entry.pack(side="left", padx=5)
            ttk.Button(brackets_frame, text="Добавить", command=lambda: self.add_bracket_to_spec(bracket_combobox, quantity_entry, tree)).pack(side="left", padx=5)

        # Правая часть — экспорт и закрытие
        export_frame = ttk.Frame(control_frame)
        export_frame.pack(side="right", fill="x", padx=10)
        ttk.Button(export_frame, text="Экспорт спецификации", command=lambda: self.generate_spec("excel", tree)).pack(side="left", padx=5)

        # 🔥 КНОПКА «Закрыть»
        def close_preview():
            try:
                self.radiator_discount_var.trace_remove("write", trace_id_r)
                self.bracket_discount_var.trace_remove("write", trace_id_b)
            except:
                pass
            preview.destroy()
            self._preview_window = None
            if not self.root.winfo_viewable():
                self.root.deiconify()
                self.root.focus_force()
                self.root.lift()
                self.restore_window_position()

        ttk.Button(export_frame, text="Закрыть", command=close_preview).pack(side="left", padx=5)

        # Сохраняем ссылки
        self._current_spec_data = spec_data.copy()
        self._preview_window = preview
        self.interface_builder.create_context_menu(tree, spec_data)

        # Обработчики закрытия
        def on_close():
            try:
                self.radiator_discount_var.trace_remove("write", trace_id_r)
                self.bracket_discount_var.trace_remove("write", trace_id_b)
            except:
                pass
            self._preview_window = None
            preview.destroy()
            if not self.root.winfo_viewable():
                self.root.deiconify()
                self.root.focus_force()
                self.root.lift()
                self.restore_window_position()

        preview.protocol("WM_DELETE_WINDOW", on_close)
        preview.bind("<Escape>", lambda e: on_close())

        # Обработчик пересчёта при изменении скидок — БЕЗ prepare_spec_data!
        def on_preview_discount_change(*args):
            if not preview.winfo_exists() or self._current_spec_data is None:
                return
            try:
                rad_disc = float(self.radiator_discount_var.get()) if self.radiator_discount_var.get() else 0.0
                br_disc = float(self.bracket_discount_var.get()) if self.bracket_discount_var.get() else 0.0

                updated_df = self._current_spec_data.copy()

                for idx in updated_df.index:
                    row = updated_df.loc[idx]
                    name = str(row["Наименование"])
                    base_price = float(row["Цена, руб (с НДС)"])
                    qty = int(row["Кол-во"])

                    if "Кронштейн" in name:
                        disc = br_disc
                    else:
                        disc = rad_disc

                    discounted_price = round(base_price * (1 - disc / 100), 2)
                    total = round(discounted_price * qty, 2)

                    updated_df.at[idx, "Скидка, %"] = disc
                    updated_df.at[idx, "Цена со скидкой, руб (с НДС)"] = discounted_price
                    updated_df.at[idx, "Сумма, руб (с НДС)"] = total

                self.update_treeview(tree, updated_df)
                self._current_spec_data = updated_df

                total_power = self.spec_generator.calculate_total_power(updated_df)
                total_weight, total_volume = self.spec_generator.calculate_totals(updated_df)
                self.totals_power_label.config(text=f"Суммарная мощность: {self.spec_generator.format_power(total_power)}")
                self.totals_weight_label.config(text=f"Общий вес: {self.spec_generator.format_weight(total_weight)}")
                self.totals_volume_label.config(text=f"Общий объём: {total_volume:.5f} м³")

            except Exception as e:
                print(f"[ERROR] on_preview_discount_change: {e}")

        # Подписываемся на изменения
        trace_id_r = self.radiator_discount_var.trace_add("write", on_preview_discount_change)
        trace_id_b = self.bracket_discount_var.trace_add("write", on_preview_discount_change)

    def update_preview_totals(self, tree):
        """Обновляет итоговую строку в Treeview предпросмотра"""
        items = tree.get_children()
        
        total_radiators = 0
        total_brackets = 0
        total_sum = 0.0
        
        for item in items:
            values = tree.item(item, "values")
            if values and values[0] != "Итого":
                try:
                    if len(values) > 8 and values[8]:
                        total_sum += float(values[8].replace(',', '.'))
                    
                    if len(values) > 2 and values[2]:
                        if "Радиатор" in str(values[2]) and "Кронштейн" not in str(values[2]):
                            if values[7]:
                                total_radiators += int(values[7])
                        elif "Кронштейн" in str(values[2]):
                            if values[7]:
                                total_brackets += int(values[7])
                except (ValueError, IndexError):
                    continue
        
        # Обновляем итоговую строку
        total_items = tree.get_children()
        if total_items:
            last_item = total_items[-1]
            last_values = tree.item(last_item, "values")
            if last_values and last_values[0] == "Итого":
                tree.item(last_item, values=[
                    "Итого", "", "", "", "", "", "",
                    f"{total_radiators} / {total_brackets}",
                    f"{total_sum:.2f}".replace('.', ',')
                ])

    def update_preview_totals_labels(self, total_power, total_weight, total_volume):
        """Обновляет метки итогов в окне предпросмотра"""
        if not hasattr(self, '_preview_window') or not self._preview_window:
            return
        
        # Ищем метки в окне предпросмотра
        for widget in self._preview_window.winfo_children():
            if isinstance(widget, ttk.Frame):
                for child in widget.winfo_children():
                    if isinstance(child, ttk.Label):
                        text = child.cget("text")
                        if "Суммарная мощность" in text:
                            child.config(text=f"Суммарная мощность: {self.spec_generator.format_power(total_power)}")
                        elif "Общий вес" in text:
                            child.config(text=f"Общий вес: {self.spec_generator.format_weight(total_weight)}")
                        elif "Общий объём" in text:
                            child.config(text=f"Общий объём: {total_volume:.5f} м³")



    def save_current_spec_data_from_tree(self, tree):
        """Сохраняет текущие данные из Treeview в _current_spec_data"""
        items = tree.get_children()
        rows_data = []
        
        # Исключаем итоговую строку
        for item in items:
            values = tree.item(item, "values")
            if values and values[0] != "Итого":
                row_dict = {
                    "№": int(values[0]),
                    "Артикул": values[1],
                    "Наименование": values[2],
                    "Мощность, Вт": float(values[3].replace(',', '.')) if values[3] else 0.0,
                    "Цена, руб (с НДС)": float(values[4].replace(',', '.')) if values[4] else 0.0,
                    "Скидка, %": float(values[5].replace(',', '.')) if values[5] else 0.0,
                    "Цена со скидкой, руб (с НДС)": float(values[6].replace(',', '.')) if values[6] else 0.0,
                    "Кол-во": int(values[7]) if values[7] else 0,
                    "Сумма, руб (с НДС)": float(values[8].replace(',', '.')) if values[8] else 0.0
                }
                rows_data.append(row_dict)
        
        if rows_data:
            self._current_spec_data = pd.DataFrame(rows_data)

    def update_preview_on_discount_change(self, *args):
        """Пересчитывает данные в окне предпросмотра при изменении скидок"""
        if not hasattr(self, '_preview_window') or not self._preview_window or not self._preview_window.winfo_exists():
            return
        
        # Получаем текущие скидки
        radiator_discount = float(self.radiator_discount_var.get()) if self.radiator_discount_var.get() else 0.0
        bracket_discount = float(self.bracket_discount_var.get()) if self.bracket_discount_var.get() else 0.0
        
        # Находим Treeview в окне предпросмотра
        tree = None
        for widget in self._preview_window.winfo_children():
            if isinstance(widget, ttk.Frame):
                for subwidget in widget.winfo_children():
                    if isinstance(subwidget, ttk.Treeview):
                        tree = subwidget
                        break
            if tree:
                break
        
        if not tree:
            return
        
        # Получаем все элементы (исключая итоговую строку)
        items = tree.get_children()
        
        # Обновляем каждую строку
        for item in items:
            values = list(tree.item(item, "values"))
            
            # Пропускаем итоговую строку
            if values and values[0] == "Итого":
                continue
            
            if len(values) >= 9:
                try:
                    # Определяем тип позиции
                    name = values[2] if len(values) > 2 else ""
                    is_radiator = "Радиатор" in str(name)
                    is_bracket = "Кронштейн" in str(name)
                    
                    # Получаем базовую цену
                    base_price = float(values[4].replace(',', '.')) if values[4] else 0.0
                    
                    # Применяем соответствующую скидку
                    if is_radiator:
                        discount = radiator_discount
                    elif is_bracket:
                        discount = bracket_discount
                    else:
                        discount = 0.0
                    
                    # Вычисляем новую цену
                    new_price = round(base_price * (1 - discount / 100), 2)
                    qty = int(values[7]) if values[7] else 0
                    new_total = round(new_price * qty, 2)
                    
                    # Обновляем значения
                    values[5] = f"{discount:.2f}"  # Скидка
                    values[6] = f"{new_price:.2f}"  # Цена со скидкой
                    values[8] = f"{new_total:.2f}"  # Сумма
                    
                    # Обновляем строку в Treeview
                    tree.item(item, values=values)
                    
                except (ValueError, IndexError) as e:
                    print(f"Ошибка обновления строки: {e}")
        
        # Обновляем итоговую строку
        self.update_preview_totals(tree)
        
    def _close_preview_window(self):
        """Закрывает окно предпросмотра и очищает ссылку"""
        if hasattr(self, '_preview_window') and self._preview_window and self._preview_window.winfo_exists():
            self._preview_window.destroy()
        self._preview_window = None    

    def delete_selected_row(self, tree, spec_data):
        """Удаляет выбранную строку из Treeview и обновляет спецификацию"""
        selected_item = tree.selection()
        if not selected_item:
            return
        
        item = selected_item[0]
        values = tree.item(item, "values")
        
        # Проверяем, что это не итоговая строка
        if values and values[0] == "Итого":
            messagebox.showwarning("Ошибка", "Нельзя удалить итоговую строку")
            return
        
        # Получаем индекс удаляемой строки
        all_items = tree.get_children()
        item_index = all_items.index(item)
        
        # Удаляем строку из Treeview
        tree.delete(item)
        
        # Обновляем данные спецификации
        if hasattr(self, '_current_spec_data') and self._current_spec_data is not None:
            # Удаляем строку из DataFrame по индексу
            if item_index < len(self._current_spec_data):
                self._current_spec_data = self._current_spec_data.drop(self._current_spec_data.index[item_index])
                # Сбрасываем индексы
                self._current_spec_data.reset_index(drop=True, inplace=True)
                # Обновляем номера строк
                self._current_spec_data['№'] = range(1, len(self._current_spec_data) + 1)
        
        # Обновляем отображение Treeview
        self.update_treeview(tree, self._current_spec_data)


    def show_header_tooltip(self, tree, column_name, x, y):
        """Показывает подсказку над заголовком"""
        if not hasattr(self, 'tooltip') or not self.tooltip:
            self.tooltip = tk.Toplevel(tree)
            self.tooltip.wm_overrideredirect(True)
            self.tooltip_label = ttk.Label(
                self.tooltip,
                text="Нажми для копирования в буфер",
                background="#ffffe0",
                relief="solid",
                padding=5,
                font=("Segoe UI", 9)
            )
            self.tooltip_label.pack()
        self.tooltip.wm_geometry(f"+{x - 50}+{y - 40}")
        self.tooltip.deiconify()

      
    def _close_preview_window(self):
        """Закрывает окно предпросмотра и очищает ссылку"""
        if hasattr(self, '_preview_window') and self._preview_window and self._preview_window.winfo_exists():
            self._preview_window.destroy()
        self._preview_window = None    

    def delete_selected_row(self, tree, spec_data):
        """Удаляет выбранную строку из Treeview и обновляет спецификацию"""
        selected_item = tree.selection()
        if not selected_item:
            return
        
        item = selected_item[0]
        values = tree.item(item, "values")
        
        # Проверяем, что это не итоговая строка
        if values and values[0] == "Итого":
            messagebox.showwarning("Ошибка", "Нельзя удалить итоговую строку")
            return
        
        # Получаем индекс удаляемой строки
        all_items = tree.get_children()
        item_index = all_items.index(item)
        
        # Удаляем строку из Treeview
        tree.delete(item)
        
        # Обновляем данные спецификации
        if hasattr(self, '_current_spec_data') and self._current_spec_data is not None:
            # Удаляем строку из DataFrame по индексу
            if item_index < len(self._current_spec_data):
                self._current_spec_data = self._current_spec_data.drop(self._current_spec_data.index[item_index])
                # Сбрасываем индексы
                self._current_spec_data.reset_index(drop=True, inplace=True)
                # Обновляем номера строк
                self._current_spec_data['№'] = range(1, len(self._current_spec_data) + 1)
        
        # Обновляем отображение Treeview
        self.update_treeview(tree, self._current_spec_data)

    def add_bracket_to_spec(self, combobox, entry, tree):
        """Добавляет выбранный кронштейн в спецификацию БЕЗ ПОТЕРИ СКИДОК"""
        selected_name = combobox.get()
        qty_str = entry.get()
        if not selected_name:
            messagebox.showwarning("Ошибка", "Выберите кронштейн из списка")
            return
        if not qty_str:
            messagebox.showwarning("Ошибка", "Введите количество")
            return
        try:
            qty = self.spec_generator.parse_quantity(qty_str)
            if qty <= 0:
                raise ValueError("Количество должно быть больше 0")

            brackets_list = self.get_brackets_list()
            selected_bracket = None
            for bracket in brackets_list:
                if bracket['Наименование'] == selected_name:
                    selected_bracket = bracket
                    break
            if not selected_bracket:
                raise ValueError("Кронштейн не найден в базе данных")

            mask = self.brackets_df['Артикул'] == selected_bracket['Артикул']
            bracket_info = self.brackets_df.loc[mask].iloc[0]

            # Получаем АКТУАЛЬНУЮ скидку на кронштейны
            try:
                bracket_discount = float(self.bracket_discount_var.get()) if self.bracket_discount_var.get() else 0.0
            except:
                bracket_discount = 0.0

            price = float(bracket_info['Цена, руб'])
            discounted_price = round(price * (1 - bracket_discount / 100), 2)
            total = round(discounted_price * qty, 2)

            new_row = {
                "№": len(self._current_spec_data) + 1,
                "Артикул": selected_bracket['Артикул'],
                "Наименование": selected_bracket['Наименование'],
                "Мощность, Вт": 0.0,
                "Цена, руб (с НДС)": price,
                "Скидка, %": bracket_discount,
                "Цена со скидкой, руб (с НДС)": discounted_price,
                "Кол-во": qty,
                "Сумма, руб (с НДС)": total
            }

            # Добавляем в _current_spec_data
            self._current_spec_data.loc[len(self._current_spec_data)] = new_row

            # Устанавливаем флаг, чтобы SpecGenerator не добавлял автоматические кронштейны
            self.preview_brackets_added = True

            # Обновляем Treeview
            self.update_treeview(tree, self._current_spec_data)

            # Обновляем итоговые метки
            total_power = self.spec_generator.calculate_total_power(self._current_spec_data)
            total_weight, total_volume = self.spec_generator.calculate_totals(self._current_spec_data)
            self.totals_power_label.config(text=f"Суммарная мощность: {self.spec_generator.format_power(total_power)}")
            self.totals_weight_label.config(text=f"Общий вес: {self.spec_generator.format_weight(total_weight)}")
            self.totals_volume_label.config(text=f"Общий объём: {total_volume:.5f} м³")

            # Очищаем поля ввода
            combobox.set('')
            entry.delete(0, tk.END)

        except ValueError as ve:
            messagebox.showerror("Ошибка", str(ve))
        except Exception as e:
            messagebox.showerror("Ошибка", f"Неизвестная ошибка: {str(e)}")
            print(f"Ошибка при добавлении кронштейна: {traceback.format_exc()}")

    def hide_header_tooltip(self):
        """Скрывает подсказку"""
        if hasattr(self, 'tooltip') and self.tooltip:
            self.tooltip.withdraw()

    def find_quantity_column(self, df: pd.DataFrame) -> Optional[int]:
        """
        Улучшенный поиск столбца с количеством.
        Ищет столбец, где есть хотя бы 3 подряд идущих числовых значения.
        Не ограничивается первыми 5 строками — проверяет ВСЁ.
        Работает даже если данные начинаются со 27-й строки.
        """
        for col_idx in range(len(df.columns)):
            numeric_count = 0
            consecutive_numeric = 0
            max_consecutive = 0
            # Проверяем ВСЕ непустые значения в столбце
            sample_values = df.iloc[:, col_idx].dropna().astype(str)
            for val in sample_values:
                val_clean = val.strip()
                if not val_clean:
                    consecutive_numeric = 0
                    continue
                # Убираем всё, кроме цифр, точек, запятых, слешей
                cleaned = re.sub(r'[^\d.,/]', '', val_clean)
                if not cleaned:
                    consecutive_numeric = 0
                    continue
                try:
                    # Обрабатываем форматы: 24, 24.0, 24/12,07, 24,07
                    if '/' in cleaned:
                        parts = cleaned.split('/')
                        if len(parts) > 0 and all(p.replace('.', '').isdigit() for p in parts):
                            float(parts[0])
                            numeric_count += 1
                            consecutive_numeric += 1
                            if consecutive_numeric > max_consecutive:
                                max_consecutive = consecutive_numeric
                        else:
                            consecutive_numeric = 0
                    else:
                        cleaned_float = cleaned.replace(',', '.')
                        float(cleaned_float)
                        numeric_count += 1
                        consecutive_numeric += 1
                        if consecutive_numeric > max_consecutive:
                            max_consecutive = consecutive_numeric
                except ValueError:
                    consecutive_numeric = 0
                    continue
            # Если найдено хотя бы 3 подряд числа — это нужный столбец
            if max_consecutive >= 3:
                return col_idx
        return None
    
    def reset_fields(self):
        """Сбрасывает все поля и ОЧИЩАЕТ ПАМЯТЬ, включая данные таблицы соответствия"""
        # 1. Закрываем все дочерние окна
        for widget in self.root.winfo_children():
            if isinstance(widget, tk.Toplevel):
                try:
                    widget.destroy()
                except tk.TclError:
                    pass

        # 2. ЯВНО ОБНУЛЯЕМ МЕНЕДЖЕР ТАБЛИЦЫ СООТВЕТСТВИЯ
        self.correspondence_manager = None

        # 3. Удаляем временные данные спецификации
        if hasattr(self, '_current_spec_data'):
            delattr(self, '_current_spec_data')

        # 4. Очищаем значения ячеек
        self.entry_values.clear()

        # 5. Очищаем все поля ввода в матрице
        for entry in list(self.entries.values()):
            try:
                if entry.winfo_exists():
                    entry.delete(0, tk.END)
                    entry.config(bg='white')
            except tk.TclError:
                pass

        # 6. Сбрасываем скидки и тип крепления
        self.radiator_discount_var.set("0")
        self.bracket_discount_var.set("0")
        self.bracket_var.set("Настенные кронштейны")

        # 7. Убираем флаг добавленных кронштейнов
        if hasattr(self, 'preview_brackets_added'):
            delattr(self, 'preview_brackets_added')

        # 8. Скрываем подсказки
        self.hide_tooltip_on_leave()

        # 9. Обновляем подсветку
        self.global_highlight()

        # 10. Принудительно запускаем сборщик мусора
        gc.collect()

        print("[INFO] Сброс выполнен: все окна закрыты, поля очищены, память освобождена")

    def validate_input(self, P):
        """Проверяет вводимые данные в ячейках. Разрешает цифры и знаки +"""
        if P == "":  # Разрешаем пустую строку
            return True
        return all(char.isdigit() or char == '+' for char in P)

    def validate_discount(self, P):
        """
        Проверяет вводимые данные для скидки.
        Разрешает ввод целых и дробных чисел с двумя знаками после запятой.
        Диапазон: от 0 до 100.
        Разделители: точка или запятая.
        """
        if P == "":
            return True
        try:
            # Заменяем запятую на точку для корректного преобразования в float
            normalized_value = P.replace(',', '.')
            # Проверяем, что строка состоит только из цифр, одной точки и не более чем двух знаков после точки
            parts = normalized_value.split('.')
            if len(parts) > 2:
                return False
            if len(parts) == 2 and len(parts[1]) > 2:
                return False
            
            value = float(normalized_value)
            return 0 <= value <= 100
        except ValueError:
            return False

    def on_cell_double_click(self, event, tree, spec_data):
        """Обработчик двойного клика для редактирования ячейки"""
        region = tree.identify("region", event.x, event.y)
        if region == "cell":
            column = tree.identify_column(event.x)
            item = tree.identify_row(event.y)
            # Разрешаем редактирование только столбца "Кол-во" (8-й столбец)
            if column == "#8":
                x, y, width, height = tree.bbox(item, column)
                # Получаем текущее значение
                current_value = tree.item(item, "values")[7]
                # Создаем поле ввода
                entry = ttk.Entry(tree, width=10)
                entry.insert(0, current_value)
                entry.place(x=x, y=y, width=width, height=height)
                entry.focus_set()
                # Сохраняем ссылки для последующего использования
                self._edit_item = item
                self._edit_column = column
                self._edit_entry = entry
                self._edit_spec_data = spec_data
                # Привязываем события
                entry.bind("<Return>", lambda e: self.finish_editing(tree))
                entry.bind("<FocusOut>", lambda e: self.finish_editing(tree))
                entry.bind("<Escape>", lambda e: self.cancel_editing(tree))

    def on_cell_edit_finish(self, event, tree, spec_data):
        """Алиас для finish_editing для привязки событий"""
        self.finish_editing(tree)

    def _cleanup_editing(self):
        """Очищает временные атрибуты редактирования"""
        for attr in ['_edit_entry', '_edit_item', '_edit_column', '_edit_spec_data']:
            if hasattr(self, attr):
                delattr(self, attr)

    def finish_editing(self, tree):
        """Завершает редактирование и сохраняет значение"""
        if not hasattr(self, '_edit_entry') or not hasattr(self, '_edit_item'):
            return

        try:
            item = self._edit_item
            # Проверяем, существует ли строка в Treeview
            if item not in tree.get_children():
                self._edit_entry.destroy()
                self._cleanup_editing()
                return

            new_value = self._edit_entry.get().strip()
            if not new_value:
                new_value = "0"

            # Обновляем Treeview
            values = list(tree.item(item, "values"))
            values[7] = new_value
            tree.item(item, values=values)

            # Обновляем данные спецификации
            if hasattr(self, '_edit_spec_data'):
                spec_data = self._edit_spec_data
                try:
                    row_index = int(values[0]) - 1  # № начинается с 1
                    if 0 <= row_index < len(spec_data):
                        qty = self.spec_generator.parse_quantity(new_value)
                        spec_data.at[row_index, "Кол-во"] = qty
                        price = float(spec_data.at[row_index, "Цена со скидкой, руб (с НДС)"])
                        spec_data.at[row_index, "Сумма, руб (с НДС)"] = round(price * qty, 2)

                        # Обновляем Treeview полностью
                        self.update_treeview(tree, spec_data)

                        # ➕ ВМЕСТО update_footer_totals — обновляем метки вручную
                        total_power = self.spec_generator.calculate_total_power(spec_data)
                        total_weight, total_volume = self.spec_generator.calculate_totals(spec_data)

                        if hasattr(self, 'totals_power_label') and self.totals_power_label.winfo_exists():
                            self.totals_power_label.config(
                                text=f"Суммарная мощность: {self.spec_generator.format_power(total_power)}")
                        if hasattr(self, 'totals_weight_label') and self.totals_weight_label.winfo_exists():
                            self.totals_weight_label.config(
                                text=f"Общий вес: {self.spec_generator.format_weight(total_weight)}")
                        if hasattr(self, 'totals_volume_label') and self.totals_volume_label.winfo_exists():
                            self.totals_volume_label.config(
                                text=f"Общий объём: {total_volume:.5f} м³")

                except (ValueError, IndexError, KeyError) as e:
                    print(f"[DEBUG] Ошибка обновления данных: {e}")

        except tk.TclError as e:
            print(f"[DEBUG] TclError при редактировании: {e}")
        finally:
            if hasattr(self, '_edit_entry'):
                try:
                    self._edit_entry.destroy()
                except tk.TclError:
                    pass
            self._cleanup_editing()

    def cancel_editing(self, tree):
        """Отменяет редактирование"""
        if hasattr(self, '_edit_entry'):
            self._edit_entry.destroy()
            del self._edit_entry
            del self._edit_item
            del self._edit_column
        tree.focus_set()

    def update_totals(self):
        """Обновляет итоговые значения после редактирования"""
        if hasattr(self, '_current_spec_data'):
            spec_data = self._current_spec_data
            # Пересчитываем суммы
            spec_data["Сумма, руб (с НДС)"] = spec_data["Цена со скидкой, руб (с НДС)"] * spec_data["Кол-во"]
            # Обновляем Treeview
            if hasattr(self, '_preview_window') and self._preview_window.winfo_exists():
                for widget in self._preview_window.winfo_children():
                    if isinstance(widget, ttk.Frame):
                        for subwidget in widget.winfo_children():
                            if isinstance(subwidget, ttk.Treeview):
                                self.update_treeview(subwidget, spec_data)
                                break
            # Обновляем метки с итогами
            total_power = self.calculate_total_power(spec_data)
            total_weight, total_volume = self.spec_generator.calculate_totals(spec_data)
            if hasattr(self, 'totals_power_label'):
                self.totals_power_label.config(text=f"Суммарная мощность: {self.spec_generator.format_power(total_power)}")
            if hasattr(self, 'totals_weight_label'):
                self.totals_weight_label.config(text=f"Общий вес: {self.spec_generator.format_weight(total_weight)}")
            if hasattr(self, 'totals_volume_label'):
                self.totals_volume_label.config(text=f"Общий объём: {total_volume:.5f} м³") 
