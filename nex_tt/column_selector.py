"""Выбор столбцов наименования и количества при импорте."""
import tkinter as tk
from tkinter import messagebox, ttk

import pandas as pd


class ColumnSelector:
    """
    Менеджер выбора столбцов - полный визуальный клон correspondence_manager
    """
    
    def __init__(self, parent, df, file_path, callback):
        self.parent = parent
        self.df = df
        self.file_path = file_path
        self.callback = callback
        
        # Окно
        self._selector_window = None
        self._tree = None
        self._instruction_panel = None
        self._instruction_visible = False
        
        # Данные
        self.selected_name_col = -1
        self.selected_qty_col = -1
        self.full_data = []
        
        # 🔥 НОВОЕ: флаг, указывающий что выбранный столбец содержит артикулы LaggarTT
        self.is_article_column = False
        
        # Хранение пользовательских ширин столбцов
        self.column_widths = {}
        
        # Результат
        self._result = {"confirmed": False}
        
        # Элементы для отображения прогресса
        self.progress_frame = None
        self.progress_bar = None
        self.progress_label = None
        self.progress_percent = None
        
        # Словарь для хранения оригинальных цветов ячеек (для сброса подсветки)
        self._original_cell_colors = {}
        
    def show(self):
        """Показывает окно выбора столбцов и ожидает результата"""
        self._create_selector_window()
        self._selector_window.wait_window()
        return self._get_result()
        
    def _get_result(self):
        return self._result

    def _create_selector_window(self):
        """Создает окно выбора столбцов - полный клон correspondence_manager"""
        self._selector_window = tk.Toplevel(self.parent)
        self._selector_window.title(f"Мастер импорта спецификации - {os.path.basename(self.file_path)}")
        
        # Полноэкранный режим как в correspondence_manager
        screen_width = self._selector_window.winfo_screenwidth()
        screen_height = self._selector_window.winfo_screenheight()
        self._selector_window.geometry(f"{screen_width}x{screen_height}+0+0")
        self._selector_window.state('zoomed')
        self._selector_window.configure(bg='#f5f5f5')
        self._selector_window.transient(self.parent)
        self._selector_window.grab_set()
        
        # === ВЕРХНЯЯ ИНФОРМАЦИОННАЯ ПАНЕЛЬ ===
        self._create_header_panel()
        
        # === ОСНОВНОЙ КОНТЕЙНЕР С ТАБЛИЦЕЙ ===
        main_container = ttk.Frame(self._selector_window)
        main_container.pack(fill="both", expand=True, padx=20, pady=(0, 1))
        
        content_container = ttk.Frame(main_container)
        content_container.pack(fill="both", expand=True)
        
        # Фрейм для таблицы
        table_frame = ttk.Frame(content_container)
        table_frame.pack(side="left", fill="both", expand=True)
        
        # Панель инструкции (изначально скрыта)
        self._instruction_panel = ttk.Frame(content_container, width=400, style='TFrame')
        self._instruction_panel.place(x=2000, y=0, relheight=1)
        self._instruction_panel.pack_propagate(False)
        self._instruction_visible = False
        
        # Кнопка для показа/скрытия инструкции
        self._toggle_instruction_btn = ttk.Button(
            main_container,
            text="📚 Показать инструкцию",
            command=self._toggle_instruction,
            width=25
        )
        self._toggle_instruction_btn.pack(anchor="ne", pady=(0, 10))
        
        # Создаем содержимое инструкции
        self._create_instruction_content()
        
        # === ТАБЛИЦА С ДАННЫМИ ===
        self._create_data_table(table_frame)
        
        # === ПАНЕЛЬ УПРАВЛЕНИЯ ===
        self._create_control_panel()
        
        # === ПАНЕЛЬ ПРОГРЕССА (изначально скрыта) ===
        self._create_progress_panel()
        
        # Фокус на таблицу
        self._tree.focus_set()
        
        # Инициализируем индикаторы
        self._update_indicators()

    def _create_progress_panel(self):
        """Создает панель для отображения прогресса поиска аналогов"""
        self.progress_frame = ttk.Frame(self._selector_window)
        # Изначально скрываем, показывается только при запуске поиска
        self.progress_frame.pack_forget()
        
        # Заголовок
        progress_title = ttk.Label(
            self.progress_frame,
            text="🔍 ПОИСК АНАЛОГОВ LaggarTT",
            font=("Segoe UI", 12, "bold"),
            foreground="#2c3e50"
        )
        progress_title.pack(anchor="w", pady=(10, 5))
        
        # Прогресс-бар
        self.progress_bar = ttk.Progressbar(
            self.progress_frame,
            mode='determinate',
            length=600
        )
        self.progress_bar.pack(fill="x", pady=5)
        
        # Метка статуса
        progress_container = ttk.Frame(self.progress_frame)
        progress_container.pack(fill="x", pady=5)
        
        self.progress_label = ttk.Label(
            progress_container,
            text="Подготовка к поиску...",
            font=("Segoe UI", 9),
            foreground="#34495e"
        )
        self.progress_label.pack(side="left")
        
        self.progress_percent = ttk.Label(
            progress_container,
            text="0%",
            font=("Segoe UI", 9, "bold"),
            foreground="#2c3e50"
        )
        self.progress_percent.pack(side="right")

    def show_progress_panel(self):
        """Показывает панель прогресса и скрывает элементы выбора"""
        # Скрываем элементы выбора столбцов
        self._toggle_instruction_btn.pack_forget()
        self.selection_info.pack_forget()
        
        # Показываем панель прогресса
        self.progress_frame.pack(fill="x", padx=20, pady=20, before=self._control_frame)
        
        # Обновляем заголовок окна
        self._selector_window.title(f"Поиск аналогов LaggarTT - {os.path.basename(self.file_path)}")

    def update_progress(self, value, text):
        """Обновляет прогресс бар и текст статуса"""
        if self.progress_bar and self.progress_bar.winfo_exists():
            self.progress_bar['value'] = value
            self.progress_label.config(text=text)
            self.progress_percent.config(text=f"{int(value)}%")
            self._selector_window.update_idletasks()

    def _create_header_panel(self):
        """Создает верхнюю панель"""
        header_frame = ttk.Frame(self._selector_window, style='TFrame')
        header_frame.pack(fill="x", padx=20, pady=20)
        
        # Заголовок
        title_label = ttk.Label(
            header_frame,
            text="📋 ШАГ 1: ВЫБОР СТОЛБЦОВ ДЛЯ ИМПОРТА",
            font=("Segoe UI", 16, "bold"),
            foreground="#2c3e50",
            background="#f5f5f5"
        )
        title_label.pack(anchor="w", pady=(0, 12))
        
        # Описание процесса
        desc_label = ttk.Label(
            header_frame,
            text="Программа загрузила вашу спецификацию. Теперь нужно указать какие столбцы содержат нужные данные: названия радиаторов (или артикулы LaggarTT) и их количества",
            font=("Segoe UI", 11),
            foreground="#34495e",
            background="#f5f5f5"
        )
        desc_label.pack(anchor="w", pady=(0, 12))
        
        # Инструкция что делать дальше
        instruction_text = """Что делать дальше:
        1. Просмотрите таблицу ниже
        2. Нажмите на заголовок столбца с названиями радиаторов (или артикулами LaggarTT) - таблица станет жёлтой, столбец переименуется в "Наименование" или "Артикул"
        3. Нажмите на заголовок столбца с количеством - таблица станет зелёной, столбец переименуется в "Количество"
        4. Если ошиблись - нажмите на выбранный столбец ещё раз для отмены
        5. После выбора обоих столбцов нажмите "Продолжить" """
        
        instruction_label = ttk.Label(
            header_frame,
            text=instruction_text,
            font=("Segoe UI", 10),
            foreground="#2c3e50",
            justify="left"
        )
        instruction_label.pack(anchor="w")

    def _update_table_color(self):
        """Обновляет цвет всей таблицы в зависимости от состояния выбора"""
        # Определяем цвет в зависимости от того, что выбрано
        if self.selected_name_col != -1 and self.selected_qty_col != -1:
            # Выбраны оба столбца - зелёный
            color = "#e6ffe6"  # Бледно-зелёный
        elif self.selected_name_col != -1:
            # Выбран только столбец наименования - жёлтый
            color = "#fff9e6"  # Бледно-жёлтый
        else:
            # Ничего не выбрано - красный
            color = "#ffe6e6"  # Бледно-красный
        
        # Создаём тег для подсветки всей таблицы
        tag_name = "table_highlight"
        
        # Настраиваем цвет фона для тега
        self._tree.tag_configure(tag_name, background=color)
        
        # Получаем все строки в Treeview
        items = self._tree.get_children()
        
        for item in items:
            # Получаем текущие теги строки
            current_tags = list(self._tree.item(item, "tags"))
            
            # Удаляем старый тег подсветки, если он был
            if tag_name in current_tags:
                current_tags.remove(tag_name)
            
            # Добавляем новый тег
            current_tags.append(tag_name)
            
            # Применяем теги к строке
            self._tree.item(item, tags=current_tags)

    def _create_data_table(self, parent):
        """Создает таблицу с данными, исключая полностью пустые столбцы"""
        # === СНАЧАЛА ФИЛЬТРУЕМ СТОЛБЦЫ ===
        self.filtered_columns = []
        for col_idx in range(len(self.df.columns)):
            col_data = self.df.iloc[:, col_idx]
            non_nan_values = col_data.dropna().astype(str)
            has_real_data = any(val.strip() != '' for val in non_nan_values)
            if has_real_data:
                self.filtered_columns.append(col_idx)

        # Если все столбцы пустые — оставляем хотя бы один
        if not self.filtered_columns:
            self.filtered_columns = [0]

        # === ТЕПЕРЬ СОЗДАЁМ ТАБЛИЦУ ТОЛЬКО ПО НЕПУСТЫМ СТОЛБЦАМ ===
        table_container = ttk.Frame(parent)
        table_container.pack(fill="both", expand=True)

        style = ttk.Style()
        style.configure("ColumnSelector.Treeview", rowheight=25, font=("Segoe UI", 9))
        style.configure("ColumnSelector.Treeview.Heading", font=("Segoe UI", 9, "bold"))

        # Видимые столбцы — индексы 0, 1, 2... для отфильтрованного набора
        self.visible_columns = list(range(len(self.filtered_columns)))
        self._tree = ttk.Treeview(
            table_container,
            columns=self.visible_columns,
            show="headings",
            height=20,
            selectmode="none",
            style="ColumnSelector.Treeview"
        )

        # Инициализируем ширины
        self.column_widths = {}
        for col in self.visible_columns:
            self.column_widths[col] = 150

        # Настраиваем заголовки и ширину
        for col in self.visible_columns:
            orig_col_num = self.filtered_columns[col] + 1
            self._tree.heading(col, text=str(orig_col_num))
            self._tree.column(col, width=150, anchor="center", minwidth=100)

        # Подготавливаем данные ТОЛЬКО по непустым столбцам
        self.full_data = []
        for r_idx in range(len(self.df)):
            row_data = []
            for orig_col_idx in self.filtered_columns:
                cell_value = self.df.iloc[r_idx, orig_col_idx]
                display_value = "" if pd.isna(cell_value) else str(cell_value)
                row_data.append(display_value)
            self.full_data.append(row_data)

        # Заполняем таблицу
        self._fill_treeview()
        
        # Применяем начальную красную подсветку (ничего не выбрано)
        self._update_table_color()

        # Привязываем обработчики
        for col in self.visible_columns:
            self._tree.heading(col, command=lambda idx=col: self._on_header_click(idx))

        self._tree.bind('<ButtonRelease-1>', self._on_column_resize)

        # Скроллбары
        v_scrollbar = ttk.Scrollbar(table_container, orient="vertical", command=self._tree.yview)
        h_scrollbar = ttk.Scrollbar(table_container, orient="horizontal", command=self._tree.xview)
        self._tree.configure(yscrollcommand=v_scrollbar.set, xscrollcommand=h_scrollbar.set)

        self._tree.grid(row=0, column=0, sticky="nsew")
        v_scrollbar.grid(row=0, column=1, sticky="ns")
        h_scrollbar.grid(row=1, column=0, sticky="ew")
        table_container.grid_rowconfigure(0, weight=1)
        table_container.grid_columnconfigure(0, weight=1)

    def _on_column_resize(self, event):
        """Обрабатывает изменение ширины столбцов пользователем и сохраняет её"""
        region = self._tree.identify_region(event.x, event.y)
        if region == "separator":
            # Даем время tkinter обновить ширину, затем сохраняем
            self._selector_window.after(50, self._save_column_widths)

    def _save_column_widths(self):
        """Сохраняет текущие ширины столбцов после изменения пользователем"""
        try:
            for col in self.visible_columns:
                current_width = self._tree.column(col, 'width')
                self.column_widths[col] = current_width
        except Exception as e:
            print(f"Ошибка при сохранении ширины столбцов: {e}")

    def _fill_treeview(self):
        """Заполняет Treeview данными, заменяя \n на пробел для отображения полного текста"""
        for item in self._tree.get_children():
            self._tree.delete(item)
        
        for row_data in self.full_data:
            # Заменяем \n и \r на пробел в каждой ячейке
            clean_row = []
            for cell in row_data:
                if pd.isna(cell) or cell is None:
                    clean_row.append("")
                else:
                    # Приводим к строке и заменяем переносы
                    cell_str = str(cell)
                    clean_cell = cell_str.replace('\r', ' ').replace('\n', ' ')
                    # Убираем лишние пробелы
                    clean_cell = ' '.join(clean_cell.split())
                    clean_row.append(clean_cell)
            self._tree.insert("", "end", values=clean_row)

    # ========== 🔥 НОВЫЙ МЕТОД: проверка на артикулы LaggarTT ==========
    def _is_laggar_article_column(self, col_idx):
        """
        Проверяет, содержит ли столбец артикулы LaggarTT/METEOR.
        Возвращает True, если большинство непустых значений — артикулы.
        """
        orig_col_idx = self.filtered_columns[col_idx]
        col_data = self.df.iloc[:, orig_col_idx].dropna().astype(str)
        
        if col_data.empty:
            return False
        
        # Считаем, сколько значений похожи на артикулы LaggarTT или METEOR
        article_count = 0
        total_count = 0
        
        for val in col_data:
            val_clean = val.strip()
            if not val_clean:
                continue
            
            total_count += 1
            
            # Артикулы LaggarTT: 77247... (10 цифр)
            # Артикулы METEOR: 77246... (10 цифр)
            cleaned = re.sub(r'\D', '', val_clean)
            if len(cleaned) == 10 and (cleaned.startswith('77246') or cleaned.startswith('77247')):
                article_count += 1
            # Также проверяем формат с пробелами/тире: "77247 12345" или "77247-12345"
            elif re.search(r'7724[67][\s\-]?\d{5}', val_clean):
                article_count += 1
        
        # Если хотя бы 60% непустых значений — артикулы, считаем столбец артикульным
        if total_count > 0 and (article_count / total_count) >= 0.6:
            return True
        
        return False

    def _highlight_column(self, col_idx, color):
        """Подсвечивает ТОЛЬКО один столбец заданным цветом (без затрагивания других)"""
        # Создаём уникальный тег для этого столбца
        tag_name = f"col_{col_idx}_highlight"
        
        # Настраиваем цвет фона для этого тега
        self._tree.tag_configure(tag_name, background=color)
        
        # Получаем все строки в Treeview
        items = self._tree.get_children()
        
        for item in items:
            # Получаем текущие теги строки
            current_tags = list(self._tree.item(item, "tags"))
            
            # Удаляем старый тег для этого столбца, если он был
            old_tag = f"col_{col_idx}_highlight"
            if old_tag in current_tags:
                current_tags.remove(old_tag)
            
            # Добавляем новый тег
            current_tags.append(tag_name)
            
            # Применяем теги к строке
            self._tree.item(item, tags=current_tags)
    
    def _clear_column_highlight(self, col_idx):
        """Убирает подсветку ТОЛЬКО с одного столбца"""
        # Получаем все строки в Treeview
        items = self._tree.get_children()
        
        for item in items:
            # Получаем текущие теги строки
            current_tags = list(self._tree.item(item, "tags"))
            
            # Удаляем тег для этого столбца
            old_tag = f"col_{col_idx}_highlight"
            if old_tag in current_tags:
                current_tags.remove(old_tag)
            
            # Применяем обновлённые теги
            self._tree.item(item, tags=current_tags)
    
    def _create_control_panel(self):
        """Создает панель управления - ТОЧНО КАК В CORRESPONDENCE_MANAGER"""
        self._control_frame = ttk.Frame(self._selector_window)
        self._control_frame.pack(fill="x", padx=20, pady=70)
        
        # Левая часть - информация о выборе
        self.selection_info = ttk.Label(
            self._control_frame,
            text="Нажмите на заголовок столбца для выбора...",
            font=("Segoe UI", 10),
            foreground="#34495e",
            background="#f5f5f5"
        )
        self.selection_info.pack(side="left", anchor="w")
        
        # Правая часть - кнопки (ТОЧНО КАК В CORRESPONDENCE_MANAGER)
        button_frame = ttk.Frame(self._control_frame)
        button_frame.pack(side="right")
        
        # Кнопка "Продолжить" - АКТИВНА ТОЛЬКО КОГДА ВЫБРАНЫ ОБА СТОЛБЦА
        self.confirm_btn = ttk.Button(
            button_frame,
            text="Продолжить",
            command=self._on_confirm,
            width=20,
            state="disabled"
        )
        self.confirm_btn.pack(side="left", padx=(0, 10))
        
        # Кнопка "Закрыть"
        ttk.Button(
            button_frame,
            text="Закрыть",
            command=self._on_cancel,
            width=15
        ).pack(side="left", padx=10)

    def _create_instruction_content(self):
        """Создает содержимое панели инструкции"""
        for widget in self._instruction_panel.winfo_children():
            widget.destroy()
        
        # Заголовок инструкции
        title_label = ttk.Label(
            self._instruction_panel,
            text="📚 ИНСТРУКЦИЯ ПО ВЫБОРУ СТОЛБЦОВ",
            font=("Segoe UI", 12, "bold"),
            foreground="#2c3e50",
            background="#f9f9f9"
        )
        title_label.pack(anchor="w", pady=(15, 10), padx=15)
        
        # Содержимое инструкции
        instruction_content = """
    🎯 ЦЕЛЬ РАБОТЫ:

    Это окно помогает правильно определить какие столбцы 
    в вашей спецификации содержат нужные данные для подбора 
    аналогов LaggarTT.

    📊 ПОНИМАНИЕ ТАБЛИЦЫ:

    • Цифры 1, 2, 3... - номера столбцов в вашем файле
    • Данные ниже - предпросмотр содержимого файла
    • Прокручивайте таблицу для просмотра всех данных

    🎨 ЦВЕТОВАЯ ИНДИКАЦИЯ:

    🔴 Красный - ничего не выбрано (начальное состояние)
    🟡 Жёлтый - выбран столбец с наименованием или артикулом
    🟢 Зелёный - выбраны оба столбца (наименование/артикул + количество)

    🛠️ ОСНОВНЫЕ ДЕЙСТВИЯ:

    1. ВЫБОР СТОЛБЦА НАЗВАНИЙ ИЛИ АРТИКУЛОВ:
    - Найдите столбец с названиями радиаторов ИЛИ артикулами LaggarTT
    - Нажмите на цифру заголовка этого столбца
    - Таблица окрасится в жёлтый цвет
    - Программа автоматически определит, что в столбце:
      * Если там названия — столбец будет "Наименование"
      * Если там артикулы LaggarTT (77247...) — столбец будет "Артикул"

    2. ВЫБОР СТОЛБЦА КОЛИЧЕСТВА:
    - Найдите столбец с количеством радиаторов  
    - Нажмите на цифру заголовка этого столбца
    - Таблица окрасится в зелёный цвет
    - Столбец переименуется в "Количество"

    3. ОТМЕНА ВЫБОРА:
    - Нажмите на выбранный столбец ещё раз
    - Таблица вернётся к предыдущему цвету
    - Столбец вернёт свой номер

    4. ЗАВЕРШЕНИЕ ВЫБОРА:
    - Нажмите кнопку "Продолжить"
    - Программа загрузит данные по выбранным столбцам

    💡 ВАЖНЫЕ МОМЕНТЫ:

    • ОБА столбца обязательны для выбора
    • Нельзя выбрать один столбец для обоих типов данных
    • Цвет таблицы подсказывает на каком этапе вы находитесь
    • Если в столбце есть артикулы LaggarTT — они будут импортированы напрямую

    🚀 СОВЕТЫ ПО ВЫБОРУ:

    • Для названий ищите столбцы с текстом типа:
    "Радиатор Kermi FTV 22 500x800"
    "Radiator Purmo Vertical 33"
    "VC 11 300x1000"

    • Для артикулов ищите столбцы с числами типа:
    "7724712345"
    "77246-12345"

    • Для количества ищите столбцы с числами:
    "1", "2", "10" и т.д.

    • Если не уверены - посмотрите предпросмотр данных
    в таблице под заголовками
    """
        
        instruction_text = tk.Text(
            self._instruction_panel,
            wrap="word",
            font=("Segoe UI", 9),
            background="#f9f9f9",
            relief="flat",
            padx=15,
            pady=10,
            height=40
        )
        instruction_text.insert("1.0", instruction_content)
        instruction_text.config(state="disabled")
        instruction_text.pack(fill="both", expand=True, padx=5, pady=5)
        
        # Кнопка скрытия инструкции внутри панели
        close_btn = ttk.Button(
            self._instruction_panel,
            text="📚 Скрыть инструкцию",
            command=self._toggle_instruction,
            width=25
        )
        close_btn.pack(pady=10)

    def _toggle_instruction(self):
        """Показывает/скрывает панель инструкции"""
        if not hasattr(self, '_instruction_panel') or not self._instruction_panel.winfo_exists():
            return
        
        if self._instruction_visible:
            # Скрываем инструкцию (выезжает вправо)
            self._animate_instruction_out()
            self._toggle_instruction_btn.config(text="📚 Показать инструкцию")
            self._instruction_visible = False
        else:
            # Показываем инструкцию (выезжает слева)
            self._animate_instruction_in()
            self._toggle_instruction_btn.config(text="📚 Скрыть инструкцию")
            self._instruction_visible = True

    def _animate_instruction_in(self):
        """Анимация выезда инструкции слева"""
        if not hasattr(self, '_instruction_panel') or not self._instruction_panel.winfo_exists():
            return
        
        # Получаем родительский контейнер
        main_container = self._instruction_panel.master
        container_width = main_container.winfo_width()
        
        # Целевая позиция - прижата к правому краю
        target_x = container_width - 400
        
        current_x = self._instruction_panel.winfo_x()
        
        # Если панель уже на месте, выходим
        if current_x <= target_x:
            return
        
        # Анимация - перемещаем панель влево
        new_x = current_x - 50
        if new_x < target_x:
            new_x = target_x
        
        self._instruction_panel.place(x=new_x, y=0, relheight=1)
        
        # Продолжаем анимацию, пока не достигнем цели
        if new_x > target_x:
            self._selector_window.after(10, self._animate_instruction_in)

    def _animate_instruction_out(self):
        """Анимация заезда инструкции вправо"""
        if not hasattr(self, '_instruction_panel') or not self._instruction_panel.winfo_exists():
            return
        
        # Получаем родительский контейнер
        main_container = self._instruction_panel.master
        container_width = main_container.winfo_width()
        
        current_x = self._instruction_panel.winfo_x()
        target_x = container_width + 400
        
        # Если панель уже скрыта, выходим
        if current_x >= target_x:
            return
        
        # Анимация - перемещаем панель вправо
        new_x = current_x + 50
        if new_x > target_x:
            new_x = target_x
        
        self._instruction_panel.place(x=new_x, y=0, relheight=1)
        
        # Продолжаем анимацию, пока не достигнем цели
        if new_x < target_x:
            self._selector_window.after(10, self._animate_instruction_out)

    def _update_indicators(self):
        """Обновляет индикаторы и подсказки"""
        
        # Обновляем информацию в панели управления
        if self.selected_name_col != -1 and self.selected_qty_col != -1:
            # Получаем оригинальные номера столбцов для отображения
            orig_name_num = self.filtered_columns[self.selected_name_col] + 1
            orig_qty_num = self.filtered_columns[self.selected_qty_col] + 1
            
            # 🔥 НОВОЕ: определяем текст для первого столбца
            if self.is_article_column:
                name_text = f"Артикул (столбец {orig_name_num})"
            else:
                name_text = f"Наименование (столбец {orig_name_num})"
            
            self.selection_info.config(
                text=f"✅ Выбрано: {name_text}, Количество (столбец {orig_qty_num})"
            )
            self.confirm_btn.config(state="normal")
        elif self.selected_name_col != -1:
            orig_name_num = self.filtered_columns[self.selected_name_col] + 1
            
            # 🔥 НОВОЕ: определяем текст для первого столбца
            if self.is_article_column:
                name_text = f"Артикул (столбец {orig_name_num})"
            else:
                name_text = f"Наименование (столбец {orig_name_num})"
            
            self.selection_info.config(text=f"🟡 Выбрано: {name_text}")
            self.confirm_btn.config(state="disabled")
        elif self.selected_qty_col != -1:
            orig_qty_num = self.filtered_columns[self.selected_qty_col] + 1
            self.selection_info.config(text=f"🟢 Выбрано: Количество (столбец {orig_qty_num})")
            self.confirm_btn.config(state="disabled")
        else:
            self.selection_info.config(text="🔴 Ничего не выбрано. Нажмите на заголовок столбца для выбора...")
            self.confirm_btn.config(state="disabled")
        
        # Обновляем заголовки и цвет таблицы
        self._update_headers()

    def _update_headers(self):
        """Обновляет оформление заголовков с сохранением пользовательских ширин"""
        for i in self.visible_columns:
            # Используем сохраненную ширину для этого столбца
            target_width = self.column_widths.get(i, 150)
            orig_col_num = self.filtered_columns[i] + 1
            
            # Определяем новый текст заголовка
            if i == self.selected_name_col:
                # 🔥 НОВОЕ: проверяем флаг и ставим соответствующий заголовок
                if self.is_article_column:
                    new_text = "Артикул"
                else:
                    new_text = "Наименование"
            elif i == self.selected_qty_col:
                new_text = "Количество"
            else:
                new_text = str(orig_col_num)
            
            # Обновляем текст заголовка
            self._tree.heading(i, text=new_text)
            # ВСЕГДА устанавливаем сохраненную ширину
            self._tree.column(i, width=target_width)
        
        # Обновляем цвет всей таблицы
        self._update_table_color()

    def _on_header_click(self, col_idx):
        """
        Обрабатывает клик по заголовку столбца.
        🔥 НОВОЕ: при выборе столбца с названиями проверяет, не артикулы ли это.
        """
        
        # Проверяем, кликнули ли по уже выбранному столбцу наименования
        if col_idx == self.selected_name_col:
            # Снимаем выбор столбца наименования
            self.selected_name_col = -1
            self.is_article_column = False  # 🔥 сбрасываем флаг
        
        # Проверяем, кликнули ли по уже выбранному столбцу количества
        elif col_idx == self.selected_qty_col:
            # Снимаем выбор столбца количества
            self.selected_qty_col = -1
        
        # Если столбец наименования ещё не выбран
        elif self.selected_name_col == -1:
            self.selected_name_col = col_idx
            # 🔥 НОВОЕ: проверяем, артикулы ли это
            self.is_article_column = self._is_laggar_article_column(col_idx)
            
            # Если этот столбец уже был выбран как количество - снимаем количество
            if self.selected_qty_col == col_idx:
                self.selected_qty_col = -1
        
        # Если столбец количества ещё не выбран и это не тот же столбец, что наименование
        elif self.selected_qty_col == -1 and col_idx != self.selected_name_col:
            self.selected_qty_col = col_idx
        
        # Обновляем индикаторы (это вызовет _update_headers и обновление цвета)
        self._update_indicators()

    def _on_confirm(self):
        """Обрабатывает подтверждение выбора"""
        if self.selected_name_col == -1 or self.selected_qty_col == -1:
            messagebox.showwarning("Не все столбцы выбраны", 
                "Пожалуйста, выберите ОБА столбца:\n- Столбец с названиями радиаторов (или артикулами)\n- Столбец с количеством")
            return

        # Преобразуем индексы
        orig_name_col = self.filtered_columns[self.selected_name_col]
        orig_qty_col = self.filtered_columns[self.selected_qty_col]

        # 🔥 НОВОЕ: добавляем флаг is_article_column в результат
        self._result = {
            "name_col": orig_name_col,
            "qty_col": orig_qty_col,
            "qty_part": 0,
            "confirmed": True,
            "is_article_column": self.is_article_column  # 🔥 передаём флаг
        }

        # Показываем панель прогресса
        self.show_progress_panel()
        
        # Обновляем прогресс
        self.update_progress(10, "Подготовка данных...")
        self._selector_window.update_idletasks()

        # Вызываем callback с небольшой задержкой для отрисовки прогресс-бара
        if self.callback:
            self._selector_window.after(100, lambda: self.callback(self._result, self))

    def complete_processing(self):
        """Вызывается когда обработка завершена"""
        self.update_progress(100, "Поиск завершен!")
        
        # Автоматически закрываем через 1 секунду
        self._selector_window.after(1000, self._selector_window.destroy)

    def _on_cancel(self):
        """Обрабатывает отмену выбора"""
        self._result = {"confirmed": False}
        
        if self.callback:
            self.callback(self._result)
        
        self._selector_window.grab_release()
        self._selector_window.destroy()

