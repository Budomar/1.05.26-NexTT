"""Выбор аналога LaggarTT по матрице размеров."""
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, Optional

import pandas as pd


class MeteorSelector:
    """
    Менеджер выбора аналога LaggarTT с реальными данными
    """
    
    def __init__(self, parent, main_app, close_callback: Optional[Callable] = None):
        self.parent = parent
        self.main_app = main_app
        self.close_callback = close_callback
        
        # Данные
        self.original_name = ""
        self.current_item = None
        self.tree_reference = None
        
        # Текущий выбор
        self.selected_connection = tk.StringVar(value="VK-правое")
        self.selected_type = tk.StringVar(value="10")
        self.preview_length = None
        self.preview_height = None
        
        # Для подсветки
        self.current_highlighted_cells = []
        self.current_highlighted_headers = []
        
        # Цвета кнопок
        self.normal_button_bg = '#263168'  # Темно-синий фон
        self.normal_button_fg = 'white'     # Белый текст
        self.highlight_bg = '#7E1A2F'       # Светло-голубой при наведении
        self.highlight_fg = 'white'         # Черный текст при наведении
        self.active_button_bg = '#1a2456'   # Темнее синий при нажатии
        
        # Размеры матрицы
        self.heights = [300, 400, 500, 600, 900]  # 5 строк
        self.lengths = list(range(400, 3100, 100))  # 27 столбцов (400-3000)
        
        # Окно и виджеты
        self._selector_window = None
        self.matrix_frame = None
        self.matrix_cells = {}
        self.row_headers = {}  # Заголовки строк
        self.col_headers = {}  # Заголовки столбцов
        
    def show_analog_selector(self, tree, item, original_name: str) -> None:
        """Показывает окно выбора аналога LaggarTT"""
        self.tree_reference = tree
        self.current_item = item
        self.original_name = original_name
        
        self._create_selector_window()
        
    def _create_selector_window(self) -> None:
        """Создает окно выбора аналога с АДАПТИВНОЙ структурой"""
        self._selector_window = tk.Toplevel(self.parent)
        self._selector_window.title("Подбор аналогов LaggarTT")
        # Полноэкранный режим
        screen_width = self._selector_window.winfo_screenwidth()
        screen_height = self._selector_window.winfo_screenheight()
        self._selector_window.geometry(f"{screen_width}x{screen_height}+0+0")
        self._selector_window.state('zoomed')
        self._selector_window.configure(bg='#f5f5f5')

        # === ГЛАВНЫЙ КОНТЕЙНЕР (вертикальный pack) ===
        main_container = ttk.Frame(self._selector_window)
        main_container.pack(fill="both", expand=True, padx=20, pady=20)

        # === 1. ЗАГОЛОВОК (фиксированная высота) ===
        header_frame = ttk.Frame(main_container)
        header_frame.pack(fill="x", pady=(0, 15))
        title_text = tk.Text(
            header_frame,
            font=("Arial", 16, "bold"),
            foreground="#2c3e50",
            background="#f5f5f5",
            wrap="word",
            height=2,
            padx=0,
            pady=0,
            borderwidth=0,
            highlightthickness=0,
            relief="flat"
        )
        title_text.pack(anchor="w", fill="x")
        title_text.insert("1.0", f"Подбор аналога LaggarTT для: {self.original_name}")
        title_text.config(state="disabled")

        # === 2. БЛОК НАСТРОЕК (горизонтальный, фиксированная высота) ===
        settings_frame = ttk.Frame(main_container)
        settings_frame.pack(fill="x", pady=(0, 20))
        # Контейнер для трех колонок
        settings_container = ttk.Frame(settings_frame)
        settings_container.pack(fill="x", expand=True)
        # ФИКСИРОВАННЫЕ ПРОПОРЦИИ: 30% | 40% | 30%
        # Используем grid с minsize для гарантии минимальной ширины
        settings_container.columnconfigure(0, weight=30, minsize=200)
        settings_container.columnconfigure(1, weight=40, minsize=300)
        settings_container.columnconfigure(2, weight=30, minsize=200)

        # === ШАГ 1: ПОДКЛЮЧЕНИЕ (30%) ===
        step1_frame = ttk.LabelFrame(settings_container, text="ШАГ 1: ПОДКЛЮЧЕНИЕ", padding=10)
        step1_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        # Горизонтальное расположение радиокнопок
        connections = ["VK-правое", "VK-левое", "K-боковое"]
        for i, conn in enumerate(connections):
            rb = ttk.Radiobutton(
                step1_frame,
                text=conn,
                variable=self.selected_connection,
                value=conn,
                command=self._on_connection_changed
            )
            rb.pack(side="left", padx=(0 if i == 0 else 5, 0))

        # === ШАГ 2: ТИП РАДИАТОРА (40%) ===
        self.step2_frame = ttk.LabelFrame(settings_container, text="ШАГ 2: ТИП РАДИАТОРА", padding=10)
        self.step2_frame.grid(row=0, column=1, sticky="nsew", padx=(0, 10))
        # Фрейм для центрирования радиокнопок
        self.step2_inner = ttk.Frame(self.step2_frame)
        self.step2_inner.pack(expand=True, fill="both")
        self._update_available_types()

        # === ИТОГИ ВЫБОРА (30%) ===
        summary_frame = ttk.LabelFrame(settings_container, text="ИТОГИ ВЫБОРА", padding=10)
        summary_frame.grid(row=0, column=2, sticky="nsew")
        # Переменные для отображения
        self.analog_name_var = tk.StringVar(value="Выберите параметры")
        self.article_var = tk.StringVar(value="—")
        self.power_var = tk.StringVar(value="—")
        self.weight_var = tk.StringVar(value="—")
        self.volume_var = tk.StringVar(value="—")
        # Компактное отображение
        summary_grid = ttk.Frame(summary_frame)
        summary_grid.pack(fill="both", expand=True)
        # Название аналога - ОДНА СТРОКА
        name_label = ttk.Label(
            summary_grid,
            textvariable=self.analog_name_var,
            font=("Arial", 12, "bold"),
            foreground="#2c3e50"
        )
        name_label.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 5))
        # Остальные поля
        ttk.Label(summary_grid, text="Артикул:", font=("Arial", 10, "bold")).grid(row=1, column=0, sticky="w")
        ttk.Label(summary_grid, textvariable=self.article_var, font=("Arial", 10)).grid(row=1, column=1, sticky="w", padx=(5, 0))
        ttk.Label(summary_grid, text="Мощность:", font=("Arial", 10, "bold")).grid(row=2, column=0, sticky="w", pady=(2, 0))
        ttk.Label(summary_grid, textvariable=self.power_var, font=("Arial", 10)).grid(row=2, column=1, sticky="w", padx=(5, 0), pady=(2, 0))
        ttk.Label(summary_grid, text="Вес:", font=("Arial", 10, "bold")).grid(row=3, column=0, sticky="w", pady=(2, 0))
        ttk.Label(summary_grid, textvariable=self.weight_var, font=("Arial", 10)).grid(row=3, column=1, sticky="w", padx=(5, 0), pady=(2, 0))
        ttk.Label(summary_grid, text="Объем:", font=("Arial", 10, "bold")).grid(row=4, column=0, sticky="w", pady=(2, 0))
        ttk.Label(summary_grid, textvariable=self.volume_var, font=("Arial", 10)).grid(row=4, column=1, sticky="w", padx=(5, 0), pady=(2, 0))
        summary_grid.columnconfigure(1, weight=1)

        # === 3. МАТРИЦА (ГЛАВНЫЙ растягивающийся элемент) ===
        matrix_container = ttk.LabelFrame(main_container, text="ШАГ 3: ВЫБОР РАЗМЕРА")
        matrix_container.pack(fill="both", expand=True, pady=(0, 20))
        # Внутренний фрейм матрицы
        self.matrix_frame = ttk.Frame(matrix_container)
        self.matrix_frame.pack(fill="both", expand=True, padx=5, pady=5)
        # Создаем матрицу
        self._create_adaptive_matrix()

        # === 4. НИЖНИЙ БЛОК (фиксированная высота) ===
        bottom_frame = ttk.Frame(main_container)
        bottom_frame.pack(fill="x", side="bottom", pady=(10, 0))
        bottom_frame.columnconfigure(0, weight=7)  # Инструкция — 70%
        bottom_frame.columnconfigure(1, weight=3)  # Кнопка — 30%

        # === ЕДИНЫЙ БЛОК ИНСТРУКЦИИ (70%) ===
        instruction_text = (
            "1. ВЫБЕРИТЕ ПОДКЛЮЧЕНИЕ:\n"
            "• VK-правое/левое — нижнее подключение\n"
            "• K-боковое — боковое подключение\n\n"
            "2. ВЫБЕРИТЕ ТИП:\n"
            "• Для радиаторов с нижним правым подключением: 10, 11, 20, 21, 22, 30, 33\n"
            "• Для радиаторов с нижним левым подключением: 10, 11, 30, 33\n"
            "• Для радиаторов с боковым подключением: 10, 11, 20, 21, 22, 30, 33\n\n"
            "3. ВЫБЕРИТЕ РАЗМЕР:\n"
            "• Горизонтально — ДЛИНА (мм)\n"
            "• Вертикально — ВЫСОТА (мм)\n"
            "• Нажмите 'ВЫБРАТЬ' в нужной ячейке\n\n"
            "4. ИТОГИ ВЫБОРА:\n"
            "• При наведении на ячейку отображаются фактические данные LaggarTT\n"
        )
        instruction_label = tk.Label(
            bottom_frame,
            text=instruction_text,
            bg="#f9f9f9",
            relief="solid",
            borderwidth=1,
            padx=10,
            pady=5,
            justify="left",
            anchor="nw",
            wraplength=600
        )
        instruction_label.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        # === КНОПКА ЗАКРЫТЬ (30%, центрирована) ===
        button_container = ttk.Frame(bottom_frame)
        button_container.grid(row=0, column=1, sticky="nsew")
        button_container.grid_rowconfigure(0, weight=1)
        button_container.grid_rowconfigure(2, weight=1)
        button_container.grid_columnconfigure(0, weight=1)
        button_container.grid_columnconfigure(2, weight=1)

        close_btn = ttk.Button(
            button_container,
            text="Закрыть",
            command=self._on_close,
            width=15
        )
        close_btn.grid(row=1, column=1, sticky="")

        # Обновляем предпросмотр
        self._update_preview()

        # Фокус на окно
        self._selector_window.focus_set()

        # Привязываем обработчик изменения размера окна
        self._selector_window.bind("<Configure>", self._on_window_resize)
        
    def _create_adaptive_matrix(self) -> None:
        """Создает адаптивную матрицу"""
        
        # Очищаем матрицу
        for widget in self.matrix_frame.winfo_children():
            widget.destroy()
        
        self.matrix_cells.clear()
        self.row_headers.clear()
        self.col_headers.clear()
        
        # Получаем ширину контейнера
        container_width = self.matrix_frame.winfo_width()
        if container_width < 100:
            container_width = self._selector_window.winfo_width() - 100
            
        # Рассчитываем размер ячейки
        num_columns = len(self.lengths) + 1
        min_cell_width = 50
        calculated_width = max(min_cell_width, (container_width // num_columns))
        
        # Высота ячеек
        row_height = 35
        
        # Размер шрифта
        font_size = 9 if calculated_width >= 70 else 8 if calculated_width >= 60 else 7
        
        # === СОЗДАЕМ МАТРИЦУ ===
        
        # 1. Пустой уголок
        corner_label = tk.Label(
            self.matrix_frame,
            text="ДЛИНА →\nВЫСОТА ↓",
            font=('Arial', font_size, 'bold'),
            relief='ridge',
            borderwidth=1,
            bg='#e8e8e8',
            fg='#000000',
            anchor="center",
            justify="center",
            width=12,
            height=2
        )
        corner_label.grid(row=0, column=0, sticky="nsew", padx=1, pady=1)
        
        # 2. Заголовки столбцов
        for col_idx, length in enumerate(self.lengths, start=1):
            label = tk.Label(
                self.matrix_frame,
                text=str(length),
                font=('Arial', font_size, 'bold'),
                relief='ridge',
                borderwidth=1,
                bg='#e8e8e8',
                fg='#000000',
                anchor="center",
                justify="center",
                width=8,
                height=1
            )
            label.grid(row=0, column=col_idx, sticky="nsew", padx=1, pady=1)
            self.col_headers[length] = label
            
        # 3. Заголовки строк и ячейки
        for row_idx, height in enumerate(self.heights, start=1):
            # Заголовок строки
            label = tk.Label(
                self.matrix_frame,
                text=str(height),
                font=('Arial', font_size, 'bold'),
                relief='ridge',
                borderwidth=1,
                bg='#e8e8e8',
                fg='#000000',
                anchor="center",
                justify="center",
                width=12,
                height=1
            )
            label.grid(row=row_idx, column=0, sticky="nsew", padx=1, pady=1)
            self.row_headers[height] = label
            
            # Ячейки с кнопками
            for col_idx, length in enumerate(self.lengths, start=1):
                btn_text = "ВЫБРАТЬ" if calculated_width >= 65 else "ВЫБР" if calculated_width >= 50 else "В"
                
                btn = tk.Button(
                    self.matrix_frame,
                    text=btn_text,
                    font=('Arial', 7),  # ИЗМЕНЕНИЕ: фиксированный размер 7 вместо font_size
                    relief='raised',
                    borderwidth=1,
                    bg=self.normal_button_bg,
                    fg=self.normal_button_fg,
                    activebackground=self.active_button_bg,
                    activeforeground='white',
                    cursor='hand2',
                    command=self._create_selection_handler(length, height)
                )
                btn.grid(row=row_idx, column=col_idx, sticky="nsew", padx=1, pady=1)
                
                self.matrix_cells[(height, length)] = btn
                
                # Подсказка при наведении
                btn.bind("<Enter>", lambda e, l=length, h=height: self._on_cell_hover_with_highlight(l, h))
                btn.bind("<Leave>", lambda e: self._on_cell_leave())
        
        # 4. Настраиваем размеры ячеек
        for col in range(num_columns):
            self.matrix_frame.columnconfigure(col, weight=1, minsize=calculated_width)
        
        for row in range(len(self.heights) + 1):
            self.matrix_frame.rowconfigure(row, weight=0, minsize=row_height)
    
    def _on_cell_hover_with_highlight(self, length: int, height: int) -> None:
        """Обработчик наведения на ячейку с подсветкой"""
        
        self._remove_highlight()
        
        self.preview_length = length
        self.preview_height = height
        
        # Подсвечиваем строку
        for l in self.lengths:
            cell = self.matrix_cells.get((height, l))
            if cell:
                cell.configure(bg=self.highlight_bg, fg=self.highlight_fg)
                self.current_highlighted_cells.append(cell)
        
        # Подсвечиваем столбец
        for h in self.heights:
            cell = self.matrix_cells.get((h, length))
            if cell and cell not in self.current_highlighted_cells:
                cell.configure(bg=self.highlight_bg, fg=self.highlight_fg)
                self.current_highlighted_cells.append(cell)
        
        # Подсвечиваем заголовки с БЕЛЫМ ЦВЕТОМ ТЕКСТА
        row_header = self.row_headers.get(height)
        if row_header:
            row_header.configure(bg=self.highlight_bg, fg='white')
            self.current_highlighted_headers.append(row_header)
        
        col_header = self.col_headers.get(length)
        if col_header:
            col_header.configure(bg=self.highlight_bg, fg='white')
            self.current_highlighted_headers.append(col_header)
        
        self._update_preview()

    def _remove_highlight(self) -> None:
        """Убирает подсветку со всех ячеек и заголовков"""
        for cell in self.current_highlighted_cells:
            try:
                cell.configure(bg=self.normal_button_bg, fg=self.normal_button_fg)
            except:
                pass
        
        for header in self.current_highlighted_headers:
            try:
                # ВОССТАНАВЛИВАЕМ ОРИГИНАЛЬНЫЕ ЦВЕТА ЗАГОЛОВКОВ
                header.configure(bg='#e8e8e8', fg='#000000')
            except:
                pass
        
        self.current_highlighted_cells.clear()
        self.current_highlighted_headers.clear()
    
    def _on_cell_leave(self) -> None:
        self._remove_highlight()
       
      
    def _find_laggartt_radiator(self, connection: str, rad_type: str, height: int, length: int):
        """Находит радиатор LaggarTT в едином DataFrame"""
        # Фильтруем по параметрам
        mask = (
            (self.main_app.radiators_df['Connection'] == connection) &
            (self.main_app.radiators_df['RadiatorType'] == int(rad_type))
        )
        filtered_df = self.main_app.radiators_df[mask]
        
        if filtered_df.empty:
            return None
        
        pattern = f"/{height}/{length}"
        try:
            match = filtered_df[filtered_df['Наименование'].str.contains(pattern, na=False)]
            if not match.empty:
                return match.iloc[0]
        except Exception:
            pass
        
        return None
        
    def _on_window_resize(self, event=None) -> None:
        if self.matrix_frame and event and event.widget == self._selector_window:
            if hasattr(self, '_resize_timer'):
                self._selector_window.after_cancel(self._resize_timer)
            self._resize_timer = self._selector_window.after(200, self._create_adaptive_matrix)
            
    def _on_connection_changed(self) -> None:
        self._update_available_types()
        self._update_preview()
        
    def _update_available_types(self) -> None:
        for widget in self.step2_inner.winfo_children():
            widget.destroy()
            
        if self.selected_connection.get() == "VK-левое":
            available_types = ["10", "11", "30", "33"]
        else:
            available_types = ["10", "11", "20", "21", "22", "30", "33"]
            
        # Радиокнопки в один ряд
        for i, rad_type in enumerate(available_types):
            rb = ttk.Radiobutton(
                self.step2_inner,
                text=f"Тип {rad_type}",
                variable=self.selected_type,
                value=rad_type,
                command=self._update_preview
            )
            rb.pack(side="left", padx=(0 if i == 0 else 5, 0))
                
        # Заполнители для фиксации ширины
        if len(available_types) < 7:
            for _ in range(7 - len(available_types)):
                spacer = ttk.Label(self.step2_inner, text="  ")
                spacer.pack(side="left", padx=5)
            
    def _update_preview(self) -> None:
        if not all([self.selected_connection.get(), 
                    self.selected_type.get(), 
                    self.preview_height, 
                    self.preview_length]):
            self.analog_name_var.set("Выберите параметры")
            self.article_var.set("—")
            self.power_var.set("—")
            self.weight_var.set("—")
            self.volume_var.set("—")
            return
        
        conn = self.selected_connection.get()
        rad_type = self.selected_type.get()
        height = self.preview_height
        length = self.preview_length
        
        radiator = self._find_laggartt_radiator(conn, rad_type, height, length)
        
        if radiator is not None:
            analog_name = f"LaggarTT {conn} {rad_type} {height}×{length}"
            self.analog_name_var.set(analog_name)
            
            def get_safe_value(column_name, default="—"):
                if column_name not in radiator:
                    return default
                
                value = radiator[column_name]
                
                if pd.isna(value) or value is None or str(value).strip() == '':
                    return default
                
                if isinstance(value, (int, float, np.integer, np.floating)):
                    if column_name in ['Вес, кг', 'Объем, м3']:
                        return f"{value:.2f}".rstrip('0').rstrip('.')
                    elif column_name == 'Мощность, Вт':
                        return str(int(value))
                    else:
                        return str(value)
                
                return str(value).strip()
            
            article = get_safe_value('Артикул', "—")
            power = get_safe_value('Мощность, Вт', "—")
            weight = get_safe_value('Вес, кг', "—")
            volume = get_safe_value('Объем, м3', "—")
            
            self.article_var.set(article)
            self.power_var.set(f"{power} Вт" if power != "—" else "—")
            self.weight_var.set(f"{weight} кг" if weight != "—" else "—")
            self.volume_var.set(f"{volume} м³" if volume != "—" else "—")
        else:
            self.analog_name_var.set(f"LaggarTT {conn} {rad_type} {height}×{length}")
            self.article_var.set("—")
            self.power_var.set("Не найден в ассортименте")
            self.weight_var.set("—")
            self.volume_var.set("—")
        
    def _create_selection_handler(self, length: int, height: int):
        def handler():
            self.preview_length = length
            self.preview_height = height
            
            radiator = self._find_laggartt_radiator(
                self.selected_connection.get(),
                self.selected_type.get(),
                height,
                length
            )
            
            if radiator is None:
                messagebox.showwarning(
                    "Радиатор не найден",
                    f"Радиатор LaggarTT {self.selected_connection.get()} {self.selected_type.get()} "
                    f"размером {height}×{length} не найден в ассортименте.\n"
                    f"Пожалуйста, выберите другой размер."
                )
                return
            
            article = "—"
            if 'Артикул' in radiator and not pd.isna(radiator['Артикул']):
                article = str(radiator['Артикул']).strip()
            
            if hasattr(self.main_app, '_set_meteor_analog_and_save_pattern'):
                success = self.main_app._set_meteor_analog_and_save_pattern(
                    self.tree_reference, 
                    self.current_item, 
                    self.original_name, 
                    self.selected_connection.get(),
                    self.selected_type.get(), 
                    length, 
                    height, 
                    self._selector_window
                )
                
                if success:
                    if hasattr(self.main_app, 'apply_saved_patterns_to_table'):
                        updated_count = self.main_app.apply_saved_patterns_to_table(self.tree_reference)
                        
                        if updated_count > 0:
                            messagebox.showinfo(
                                "Аналог выбран",
                                f"Для '{self.original_name}' выбран аналог LaggarTT.\n"
                                f"Артикул: {article}\n"
                                f"Выбор сохранён в базе данных.\n"
                                f"Автоматически подобрано ещё {updated_count} радиаторов."
                            )
                        else:
                            messagebox.showinfo(
                                "Аналог выбран", 
                                f"Для '{self.original_name}' выбран аналог LaggarTT.\n"
                                f"Артикул: {article}\n"
                                f"Выбор сохранён в базе данных."
                            )
                    
                    self._selector_window.destroy()
        
        return handler
        
    def _on_close(self) -> None:
        if self.close_callback:
            self.close_callback()
        
        if self._selector_window:
            self._selector_window.destroy()

