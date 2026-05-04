"""Построение главного окна и матрицы радиаторов."""
import os
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk


class InterfaceBuilder:
    """
    Класс для построения графического интерфейса с матрицей радиаторов
    """

    def __init__(self, root, app):
        self.root = root
        self.app = app
        
        # Добавляем словари для хранения ссылок на заголовки матрицы
        self.column_headers = {}  # ключ: номер столбца, значение: виджет заголовка
        self.row_headers = {}     # ключ: номер строки, значение: виджет заголовка
        
        # Стили для подсветки
        self.normal_header_style = 'MatrixHeader.TLabel'
        self.highlighted_header_style = 'HighlightedHeader.TLabel'

    def setup_window_geometry(self):
        """
        Настройка геометрии окна с учетом DPI и полного отображения матрицы
        """
        import ctypes
        
        # 1. Сначала полностью скрываем окно
        self.root.withdraw()
        
        # 2. Устанавливаем иконку
        try:
            icon_path = self.app.resource_path("icon.ico")
            self.root.iconbitmap(icon_path)
        except Exception as e:
            print(f"Не удалось установить иконку: {e}")
        
        # 3. Включаем поддержку DPI для Windows
        try:
            # Для Windows 8.1+ и Windows 10/11
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per-Monitor DPI Awareness
        except:
            try:
                # Для Windows Vista+
                ctypes.windll.user32.SetProcessDPIAware()
            except:
                pass  # Если не получилось, продолжаем без DPI awareness
        
        # 4. Ждем полного создания интерфейса и обновления матрицы
        self.root.update_idletasks()
        
        # 5. Получаем размеры экрана с учетом DPI
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        
        # 6. Рассчитываем требуемые размеры для матрицы
        main_frame = self.root.winfo_children()[0]
        matrix_frame = self.app.scrollable_matrix_frame
        
        # Обновляем геометрию матрицы перед расчетом
        matrix_frame.update_idletasks()
        
        # Получаем количество строк и столбцов в матрице
        n_rows = len(matrix_frame.grid_slaves(row=0))  # Заголовки столбцов
        n_cols = len([w for w in matrix_frame.grid_slaves(col=0) if w.grid_info().get('row', 0) > 0])  # Заголовки строк
        
        # Вычисляем требуемую ширину и высоту матрицы
        # Каждая ячейка имеет minsize=65, заголовки тоже занимают место
        cell_width = 70  # С запасом на padding
        cell_height = 35  # С запасом на padding
        header_height = 30
        header_width = 60
        
        # Общая ширина = заголовок строки + все столбцы
        matrix_req_width = header_width + (n_cols * cell_width)
        # Общая высота = заголовок столбца + все строки  
        matrix_req_height = header_height + (n_rows * cell_height)
        
        # Добавляем отступы контейнера
        container_padding_x = 20
        container_padding_y = 20
        
        # Размеры панели настроек и нижней панели
        settings_height = self.app.settings_frame.winfo_reqheight() if hasattr(self.app, 'settings_frame') else 60
        bottom_height = self.app.bottom_panel.winfo_reqheight() if hasattr(self.app, 'bottom_panel') else 50
        
        # Итоговая требуемая ширина и высота окна
        required_width = matrix_req_width + container_padding_x
        required_height = settings_height + matrix_req_height + bottom_height + container_padding_y
        
        # 7. Устанавливаем ширину окна (но не больше экрана)
        window_width = min(required_width, screen_width)
        window_height = min(required_height, int(screen_height * 0.9))  # Максимум 90% высоты экрана
        
        # 8. Вычисляем позицию
        if self.app.window_position_var.get():  # Сверху
            x = 0
            y = 0
        else:  # Снизу
            if self.app.manual_window_x is not None and self.app.manual_window_y is not None:
                # Используем сохранённые координаты
                x = self.app.manual_window_x
                y = self.app.manual_window_y
                print(f"[SETUP] Используем сохранённую позицию: x={x}, y={y}")
            else:
                # Стандартное положение
                x = 0
                y = screen_height - window_height - 60  # 60 пикселей отступа
        
        # Корректируем, чтобы окно не уходило за правый край
        if x + window_width > screen_width:
            x = max(0, screen_width - window_width)
        
        # 9. Устанавливаем геометрию
        self.root.geometry(f"{window_width}x{window_height}+{x}+{y}")
        
        # 10. Минимальные и максимальные размеры
        self.root.minsize(int(required_width * 0.8), int(required_height * 0.8))
        self.root.maxsize(screen_width, screen_height)
        
        # 11. Показываем окно
        self.root.deiconify()
        self.root.focus_force()
        
        # 🔥 ПОСЛЕДНЯЯ ПРОВЕРКА И КОРРЕКЦИЯ
        def final_adjustment():
            if not self.app.window_position_var.get():  # Только если окно снизу
                self.root.update_idletasks()
                current_y = self.root.winfo_y()
                current_height = self.root.winfo_height()
                # Если окно за пределами экрана, корректируем
                if current_y + current_height >= screen_height:
                    print(f"[INITIAL ADJUST] Window needs adjustment")
                    # Поднимаем окно еще выше
                    new_y = screen_height - current_height - 70
                    if new_y < 0:
                        new_y = 0
                    self.root.geometry(f"+{x}+{new_y}")
                    print(f"[INITIAL ADJUST] Adjusted to y={new_y}")
        
        self.root.after(200, final_adjustment)

    def setup_styles(self):
        """Настройка стилей виджетов с инвертированными цветами кнопок:
        - Обычное состояние: тёмно-синий (#263168)
        - При наведении: тёмно-бордовый (#7E1A2F)
        """
        style = ttk.Style()
        style.theme_use('clam')

        # === СТИЛИ ДЛЯ ЗАГОЛОВКОВ МАТРИЦЫ ===
        # Обычный стиль заголовков (без изменений)
        style.configure('MatrixHeader.TLabel', 
                       font=('Segoe UI', 9),
                       relief='ridge',
                       borderwidth=2,
                       background='#e8e8e8',
                       foreground='#000000')
        
        # Стиль для подсвеченных заголовков (темнее на 1 тон)
        style.configure('HighlightedHeader.TLabel',
                       font=('Segoe UI', 9),
                       relief='ridge',
                       borderwidth=2,
                       background='#c8c8c8',  # Темнее #e8e8e8 → #c8c8c8
                       foreground='#000000')
        
        # Стиль для заголовков строк (оставляем как было)
        style.configure('MatrixRowHeader.TLabel',
                       font=('Segoe UI', 9),
                       relief='ridge',
                       borderwidth=2,
                       background='#e8e8e8',
                       foreground='#000000')

        # === ОБЩИЙ ФОН И ЦВЕТ ТЕКСТА ===
        style.configure('.', background="#e1dfdf", foreground='#444141')
        style.configure('TFrame', background='#dedede')
        style.configure('TLabel', background='#dedede', font=('Segoe UI', 9))
        style.configure('TEntry', font=('Segoe UI', 9), fieldbackground='white')
        style.configure('TLabelFrame', background="#dedede", font=('Segoe UI', 9, 'bold'))
        style.configure('TRadiobutton', background='#dedede', font=('Segoe UI', 9))

        # === ОСНОВНЫЕ КНОПКИ (TButton): «Предпросмотр», «Сброс» и др. ===
        # Обычное состояние: фон — тёмно-синий (#263168), текст — белый
        style.configure('TButton', font=('Segoe UI', 9), background='#263168', foreground='white')

        # === МЕНЮ-КНОПКИ (TMenubutton): «Создать», «Загрузить из», «Информация» ===
        # Обычное состояние: фон — тёмно-синий (#263168), текст и стрелка — белые
        style.configure('TMenubutton', font=('Segoe UI', 9), background='#263168', foreground='white', arrowcolor='white')

        # === ПОДСВЕЧЕННЫЕ ПОЛЯ ВВОДА ===
        style.configure('Highlight.TEntry', fieldbackground='#FFD700', font=('Segoe UI', 9))

        # === ПОДСВЕЧЕННЫЕ РАДИОКНОПКИ ===
        style.configure('Highlighted.TRadiobutton', background='#4255b2', foreground='white', font=('Segoe UI', 9))

        # === КНОПКА «Проверить обновление» (нейтральный стиль) ===
        style.configure('Update.TButton',
                        font=('Segoe UI', 9),
                        background='#263168',  # Сохраняем основной цвет
                        foreground='#444141')

        # === АКЦЕНТНАЯ КНОПКА (золотистая) — оставляем без изменений ===
        style.configure("Accent.TButton",
                        background="#ffd700",
                        foreground="#000000",
                        font=('Segoe UI', 9))

        # === СТИЛИ ДЛЯ ТАБЛИЦ (Treeview) ===
        style.configure("Correspondence.Treeview", rowheight=25, font=("Segoe UI", 9))
        style.configure("Correspondence.Treeview.Heading", font=("Segoe UI", 9, "bold"))

        # === РЕАКЦИЯ ОБЫЧНЫХ КНОПОК НА НАВЕДЕНИЕ ===
        # При наведении — фон становится тёмно-бордовым (#7E1A2F)
        # В обычном состоянии (!disabled) — остаётся тёмно-синим (#263168)
        # Текст всегда белый, если кнопка активна
        style.map('TButton',
                background=[('active', "#7E1A2F"), ('!disabled', "#263168")],
                foreground=[('!disabled', 'white')]
                )

        # === РЕАКЦИЯ МЕНЮ-КНОПОК НА НАВЕДЕНИЕ ===
        # При наведении — фон тёмно-бордовый (#7E1A2F)
        # В обычном состоянии — тёмно-синий (#263168)
        # Текст и стрелка — белые
        style.map('TMenubutton',
                background=[('active', '#7E1A2F'), ('!active', '#263168')],
                foreground=[('!active', 'white')],
                arrowcolor=[('!active', 'white')])

        # === РЕАКЦИЯ РАДИОКНОПОК НА НАВЕДЕНИЕ ===
        style.map('TRadiobutton',
                background=[('active', '#4255b2')],
                foreground=[('active', 'white')])

        # === РЕАКЦИЯ АКЦЕНТНОЙ КНОПКИ НА НАВЕДЕНИЕ (оставляем как есть) ===
        style.map("Accent.TButton",
                background=[('active', '#ffed4a'), ('!disabled', '#ffd700')],
                foreground=[('!disabled', '#000000')])

    def create_main_interface(self):
        """
        Создает полный графический интерфейс приложения.
        Каждый элемент создается последовательно с комментариями.
        """
        # 1. Создаем главный контейнер (основной фрейм)
        main_frame = ttk.Frame(self.root)
        # Используем fill="both" и expand=True для полного заполнения окна
        main_frame.pack(fill="both", expand=True, padx=2, pady=2)

        # 2. Создаем верхнюю панель (меню)
        self.create_top_panel(main_frame)

        # 3. Создаем блок с настройками (3 строки друг под другом)
        self.create_settings_row(main_frame)

        # 4. Создаем контейнер для матрицы радиаторов
        self.create_matrix_container(main_frame)

        # 5. Создаем нижнюю панель с кнопками
        self.app.bottom_panel = ttk.Frame(main_frame)
        self.app.bottom_panel.pack(fill="x", pady=(5, 0))

        # Создаем нижнюю панель с кнопками
        self.create_bottom_panel(self.app.bottom_panel)

        return main_frame

    def create_settings_row(self, parent):
        """
        Создает строку с настройками:
        - Блоки "Вид подключения" и "Тип радиатора" на одном уровне (горизонтально)
        - Чекбокс "Показывать параметры" справа на том же уровне
        """
        self.app.settings_frame = ttk.Frame(parent)
        self.app.settings_frame.pack(fill="x", padx=5, pady=5)

        # 1. Создаем горизонтальный контейнер для всех блоков
        top_row_frame = ttk.Frame(self.app.settings_frame)
        top_row_frame.pack(fill="x", pady=(0, 5))

        # 2. Блок 1: Вид подключения (3 радиокнопки в один ряд) с текстом слева
        # Текст "Вид подключения:" слева
        connection_label = ttk.Label(top_row_frame, text="Вид подключения:", font=('Segoe UI', 9))
        connection_label.pack(side="left", padx=(0, 5), pady=5)

        # Обычный Frame с рамкой для радиокнопок подключения
        connection_frame = tk.Frame(top_row_frame, 
                                   relief="solid",
                                   borderwidth=1,
                                   bg='#dedede')
        connection_frame.pack(side="left", padx=0, pady=0)

        # Создаем подсказки для каждого типа подключения
        self.app.vk_right_tooltip = self.create_image_tooltip(connection_frame, self.app.resource_path("1.png"))
        self.app.vk_left_tooltip = self.create_image_tooltip(connection_frame, self.app.resource_path("2.png"))
        self.app.k_side_tooltip = self.create_image_tooltip(connection_frame, self.app.resource_path("3.png"))

        # Варианты подключения - ВСЕ В ОДИН РЯД
        connections = [
            ("VK-нижнее правое", "VK-правое"),
            ("VK-нижнее левое", "VK-левое"),
            ("K-боковое", "K-боковое")
        ]

        for text, value in connections:
            btn = ttk.Radiobutton(
                connection_frame,  # Изменено: был connection_buttons_frame, теперь connection_frame
                text=text,
                variable=self.app.connection_var,
                value=value,
                command=self.app.update_radiator_types
            )
            btn.pack(side="left", padx=10, pady=3)  # pady=3 для компактности
            self.app.connection_radio_buttons.append(btn)

            # Добавляем подсказки для всех типов подключения
            if value == "VK-правое" and self.app.vk_right_tooltip:
                btn.bind("<Enter>", lambda e, btn=btn: self.show_image_tooltip(self.app.vk_right_tooltip, btn))
                btn.bind("<Leave>", lambda e: self.hide_image_tooltip(self.app.vk_right_tooltip))
            elif value == "VK-левое" and self.app.vk_left_tooltip:
                btn.bind("<Enter>", lambda e, btn=btn: self.show_image_tooltip(self.app.vk_left_tooltip, btn))
                btn.bind("<Leave>", lambda e: self.hide_image_tooltip(self.app.vk_left_tooltip))
            elif value == "K-боковое" and self.app.k_side_tooltip:
                btn.bind("<Enter>", lambda e, btn=btn: self.show_image_tooltip(self.app.k_side_tooltip, btn))
                btn.bind("<Leave>", lambda e: self.hide_image_tooltip(self.app.k_side_tooltip))

        self.app.connection_frame = connection_frame

        # 3. Блок 2: Тип радиатора (7 радиокнопки в один ряд) с текстом слева
        # Текст "Тип радиатора:" слева
        radiator_label = ttk.Label(top_row_frame, text="Тип радиатора:", font=('Segoe UI', 9))
        radiator_label.pack(side="left", padx=(20, 5), pady=5)  # padx=(20,5) - отступ слева 20px

        # Обычный Frame с рамкой для радиокнопок типа радиатора
        self.app.radiator_frame = tk.Frame(top_row_frame,
                                          relief="solid",
                                          borderwidth=1,
                                          bg='#dedede')
        self.app.radiator_frame.pack(side="left", padx=0, pady=0)

        # Фрейм для радиокнопок типа радиатора (сохраняем для обновления)
        radiator_buttons_frame = ttk.Frame(self.app.radiator_frame)
        radiator_buttons_frame.pack(fill="x", padx=5, pady=3)  # pady=3 для компактности

        # Типы радиаторов будут заполнены в update_radiator_types
        # Здесь создаем только контейнер
        self.app.radiator_buttons_frame = radiator_buttons_frame

        # 4. Блок 3: Чекбокс "Показывать параметры и стоимость" справа
        checkbox_frame = tk.Frame(top_row_frame,
                                 relief="solid",
                                 borderwidth=1,
                                 bg='#dedede')
        checkbox_frame.pack(side="right", padx=(10, 30), pady=0)

        self.app.show_tooltips_check = ttk.Checkbutton(
            checkbox_frame,  # Изменено: был checkbox_frame (ttk.Frame), теперь checkbox_frame (tk.Frame с рамкой)
            text="Показывать параметры и стоимость",
            variable=self.app.show_tooltips_var,
            command=self.app.toggle_tooltips
        )
        self.app.show_tooltips_check.pack(side="right", padx=5, pady=3)

    def create_bottom_panel(self, parent):
        """
        Создает нижнюю панель с кнопками Предпросмотр, Сброс и блоком Кронштейны и скидки между ними.
        Кнопка «Окно» находится слева с отступом 10px от левого края с нейтральным стилем.
        Кнопка «Предпросмотр» остается на прежнем месте.
        Кнопка «Сброс» остается справа.
        Справа от кнопки «Сброс» добавлен логотип PBO3.png (подготовлен размер 30px)
        """
        # Очищаем родительский фрейм на случай повторного вызова
        for widget in parent.winfo_children():
            widget.destroy()

        # Контейнер для всех элементов нижней панели
        buttons_container = ttk.Frame(parent)
        buttons_container.pack(fill="x", expand=True, pady=0)

        # 1. Кнопка переключения положения окна (нейтральный стиль)
        # Отступ 10px от левого края
        left_padding = ttk.Frame(buttons_container, width=10)
        left_padding.pack(side="left", fill="y")
        left_padding.pack_propagate(False)

        # Создаем кнопку с нейтральным стилем (не используем ttk.Button)
        self.window_toggle_btn = tk.Button(
            buttons_container,
            text="▼ Вниз" if self.app.window_position_var.get() else "▲ Вверх",
            command=self.app.toggle_window_position,
            width=8,
            bg='#dedede',
            fg='black',
            font=('Segoe UI', 9),
            relief='flat',
            bd=0,
            activebackground='#dedede',
            activeforeground='black',
            cursor='hand2'
        )
        self.window_toggle_btn.pack(side="left", padx=(0, 10))

        # 2. Фиксированный отступ для сохранения позиции кнопки "Предпросмотр"
        fixed_spacer = ttk.Frame(buttons_container, width=118)
        fixed_spacer.pack(side="left", fill="y")
        fixed_spacer.pack_propagate(False)

        # 3. Кнопка "Предпросмотр"
        self.app.preview_btn = ttk.Button(
            buttons_container,
            text="Предпросмотр",
            command=self.app.preview_spec,
            width=15
        )
        self.app.preview_btn.pack(side="left", padx=5)

        # 4. Растягивающийся отступ между кнопкой Предпросмотр и блоком Кронштейны
        spacer_left = ttk.Frame(buttons_container)
        spacer_left.pack(side="left", expand=True, fill="x")

        # 5. Блок "Кронштейны и скидки"
        self.create_bracket_discount_row(buttons_container)

        # 6. Растягивающийся отступ между блоком Кронштейны и правой частью
        spacer_right = ttk.Frame(buttons_container)
        spacer_right.pack(side="left", expand=True, fill="x")

        # === ПРАВАЯ ЧАСТЬ: ЕДИНЫЙ КОНТЕЙНЕР ===
        # Создаём отдельный фрейм для всех правых элементов
        right_container = ttk.Frame(buttons_container)
        right_container.pack(side="right", fill="y")

        # 1. ПРАВЫЙ ОТСТУП (10px) - размещаем первым (самым правым)
        right_margin = ttk.Frame(right_container, width=10)
        right_margin.pack(side="right", fill="y")
        right_margin.pack_propagate(False)

        # 2. ЛОГОТИП - размещаем вторым (слева от отступа)
        try:
            logo_path = self.app.resource_path("PBO3.png")
            if os.path.exists(logo_path):
                # Просто загружаем изображение - оно уже нужного размера!
                logo_image = tk.PhotoImage(file=logo_path)
                
                # Создаём метку с логотипом
                logo_label = tk.Label(
                    right_container,
                    image=logo_image,
                    bg='#dedede',
                    bd=0,
                    padx=0,
                    pady=0
                )
                
                # Сохраняем ссылки
                self.app.logo_image = logo_image
                self.app.logo_label = logo_label
                
                # Размещаем логотип СПРАВА ОТ КНОПКИ
                logo_label.pack(side="right", padx=(0, 0))
                
            else:
                # Текстовая заглушка если файл не найден
                logo_text = tk.Label(
                    right_container,
                    text="PBO",
                    bg='#dedede',
                    fg='#444141',
                    font=('Segoe UI', 9, 'bold'),
                    bd=0,
                    padx=8,
                    pady=4
                )
                logo_text.pack(side="right", padx=(0, 0))
                self.app.logo_text = logo_text
                
        except Exception as e:
            print(f"[Логотип] Ошибка: {e}")
            # Текстовая заглушка при ошибке
            logo_text = tk.Label(
                right_container,
                text="PBO",
                bg='#dedede',
                fg='#444141',
                font=('Segoe UI', 9, 'bold'),
                bd=0,
                padx=8,
                pady=4
            )
            logo_text.pack(side="right", padx=(0, 0))
            self.app.logo_text = logo_text

        # 3. КНОПКА "СБРОС" - размещаем третьей (слева от логотипа)
        self.app.reset_btn = ttk.Button(
            right_container,
            text="Сброс",
            command=self.app.reset_fields,
            width=15
        )
        self.app.reset_btn.pack(side="right", padx=(5, 40))

        # Принудительно обновляем, чтобы применить размеры
        right_container.update_idletasks()

    def create_bracket_discount_row(self, parent):
        """
        Создает блок "Кронштейны и скидки" для размещения в нижней панели между кнопками
        Теперь все элементы располагаются в одной строке
        """
        # 1. Текст "Кронштейны и скидки:" слева
        label = ttk.Label(parent, text="Кронштейны и скидки:", font=('Segoe UI', 9))
        label.pack(side="left", padx=(0, 5), pady=5)  # pady=5 для выравнивания

        # 2. Обычный Frame с рамкой вместо LabelFrame
        bracket_frame = tk.Frame(parent, 
                                relief="solid",  # Сплошная рамка
                                borderwidth=1,   # Толщина рамки
                                bg='#dedede')    # Цвет фона как у других элементов
        bracket_frame.pack(side="left", padx=0, pady=0)

        # 3. Радиокнопки кронштейнов - УПАКОВЫВАЕМ НАПРЯМУЮ В bracket_frame
        brackets = ["Настенные", "Напольные", "Без"]
        for bracket in brackets:
            full_text = f"{bracket} кронштейны" if bracket != "Без" else "Без кронштейнов"
            ttk.Radiobutton(
                bracket_frame,  # Прямо в Frame, без промежуточных фреймов
                text=full_text,
                variable=self.app.bracket_var,
                value=full_text
            ).pack(side="left", padx=5, pady=3)  # pady=3 для компактности

        # 4. Скидка на радиаторы - тоже прямо в bracket_frame
        ttk.Label(bracket_frame,
                 text="Радиаторы, %:",
                 width=12).pack(side="left", padx=(10, 0), pady=3)
        
        ttk.Entry(
            bracket_frame,
            textvariable=self.app.radiator_discount_var,
            width=5,
            validate="key",
            validatecommand=(parent.register(self.app.validate_discount), '%P')
        ).pack(side="left", padx=2, pady=3)

        # 5. Скидка на кронштейны - тоже прямо в bracket_frame
        ttk.Label(bracket_frame,
                 text="Кронштейны, %:",
                 width=12).pack(side="left", padx=(5, 0), pady=3)
        
        ttk.Entry(
            bracket_frame,
            textvariable=self.app.bracket_discount_var,
            width=5,
            validate="key",
            validatecommand=(parent.register(self.app.validate_discount), '%P')
        ).pack(side="left", padx=2, pady=3)
        
    def create_matrix_cell(self, sheet_name, data, length, height, row, col):
        """
        Создает ячейку матрицы радиаторов с подсветкой заголовков при наведении и фокусе
        """
        pattern = f"/{height}/{length}"
        match = data[data['Наименование'].str.contains(pattern, na=False)]

        if not match.empty:
            product = match.iloc[0]
            art = str(product['Артикул']).strip()
            # Для ключа используем комбинацию подключение+тип+артикул, если sheet_name пустой
            if sheet_name:
                key = (sheet_name, art)
            else:
                # Формируем ключ из данных продукта
                conn = product.get('Connection', '')
                rad_type = product.get('RadiatorType', '')
                key = (f"{conn} {rad_type}", art)
            
            value = self.app.entry_values.get(key, "")
            
            entry = tk.Entry(
                self.app.scrollable_matrix_frame,
                width=5,
                justify="center",
                bg='#e6f3ff' if self.app.has_any_value() else 'white',
                relief='solid',
                borderwidth=1,
                validate='key',
                validatecommand=(self.root.register(self.app.validate_input), '%P'),
                font=('Segoe UI', 10)
            )
            entry.insert(0, value)

            # Привязываем события для основной функциональности
            entry.bind("<FocusIn>", lambda e: self.app.on_entry_focus_in(e))
            entry.bind("<FocusOut>", lambda e, s=sheet_name, a=art: self.app.on_entry_focus_out(e, s, a))
            entry.bind("<Return>", lambda e, s=sheet_name, a=art: self.app.on_entry_focus_out(e, s, a))
            entry.bind("<Tab>", lambda e, s=sheet_name, a=art: self.app.on_entry_focus_out(e, s, a))
            entry.bind("<Enter>", lambda e, p=product: self.show_tooltip_on_hover(self.app, p))
            entry.bind("<Leave>", lambda e: self.app.hide_tooltip_on_leave())
            
            # Привязываем события для подсветки заголовков ПРИ НАВЕДЕНИИ МЫШИ
            entry.bind("<Enter>", 
                    lambda e, r=row, c=col: self.highlight_headers(r, c), 
                    add="+")
            entry.bind("<Leave>", 
                    lambda e: self.reset_headers_highlight(), 
                    add="+")
            
            # Привязываем события для подсветки заголовков ПРИ ФОКУСЕ КЛАВИАТУРЫ
            entry.bind("<FocusIn>", 
                    lambda e, r=row, c=col: self.highlight_headers(r, c), 
                    add="+")
            entry.bind("<FocusOut>", 
                    lambda e: self.reset_headers_highlight(), 
                    add="+")

            # Добавляем привязки для навигации стрелками
            entry.bind("<Up>", lambda e, r=row, c=col: self.navigate_matrix(e, r, c, "up"))
            entry.bind("<Down>", lambda e, r=row, c=col: self.navigate_matrix(e, r, c, "down"))
            entry.bind("<Left>", lambda e, r=row, c=col: self.navigate_matrix(e, r, c, "left"))
            entry.bind("<Right>", lambda e, r=row, c=col: self.navigate_matrix(e, r, c, "right"))

            self.app.entries[key] = entry
            entry.grid(row=row, column=col, sticky="nsew", padx=1, pady=1)
        else:
            entry = tk.Entry(
                self.app.scrollable_matrix_frame,
                width=5,
                justify="center",
                bg='#f0f0f0',
                relief='solid',
                borderwidth=1,
                state='disabled',
                font=('Segoe UI', 10)
            )
            entry.grid(row=row, column=col, sticky="nsew", padx=1, pady=1)

    def show_tooltip_on_hover(self, app, product):
        """Показывает подсказку при наведении, если включен чекбокс"""
        if not app.show_tooltips_var.get():
            return

        # Проверяем, существует ли подсказка И её главное окно
        if hasattr(app, '_hover_tooltip') and app._hover_tooltip.winfo_exists():
            pass
        else:
            app._hover_tooltip = tk.Toplevel(app.root)
            app._hover_tooltip.wm_overrideredirect(True)
            app._hover_tooltip.withdraw()

            main_frame = tk.Frame(app._hover_tooltip, bg='#ffffe0', padx=5, pady=5)
            main_frame.pack()

            app._name_label = tk.Label(main_frame, font=("Segoe UI", 10, "bold"), bg='#ffffe0', fg='#000000', wraplength=300, justify="left")
            app._name_label.pack(anchor="w")

            app._sep1 = tk.Frame(main_frame, height=1, bg='#cccccc', width=300)
            app._sep1.pack(fill="x", pady=3)

            app._art_label = tk.Label(main_frame, font=("Segoe UI", 9), bg='#ffffe0', fg='#000000', justify="left")
            app._art_label.pack(anchor="w")

            app._params_label = tk.Label(main_frame, font=("Segoe UI", 9), bg='#ffffe0', fg='#000000', justify="left")
            app._params_label.pack(anchor="w")

            app._sep2 = tk.Frame(main_frame, height=1, bg='#cccccc', width=300)
            app._sep2.pack(fill="x", pady=3)

            app._price_label = tk.Label(main_frame, font=("Segoe UI", 9, "bold"), bg='#ffffe0', fg='#000000', justify="left")
            app._price_label.pack(anchor="w")

            app._brackets_info_label = tk.Label(main_frame, font=("Segoe UI", 9, "italic"), bg='#ffffe0', fg='#000000', justify="left")
            app._bracket_line1 = tk.Label(main_frame, font=("Segoe UI", 9), bg='#ffffe0', fg='#000000', justify="left")
            app._bracket_line2 = tk.Label(main_frame, font=("Segoe UI", 9), bg='#ffffe0', fg='#000000', justify="left")
            app._bracket_line3 = tk.Label(main_frame, font=("Segoe UI", 9), bg='#ffffe0', fg='#000000', justify="left")
            app._bracket_line4 = tk.Label(main_frame, font=("Segoe UI", 9), bg='#ffffe0', fg='#000000', justify="left")
            app._bracket_line5 = tk.Label(main_frame, font=("Segoe UI", 9), bg='#ffffe0', fg='#000000', justify="left")

            app._bracket_lines = [
                app._bracket_line1,
                app._bracket_line2,
                app._bracket_line3,
                app._bracket_line4,
                app._bracket_line5
            ]

            app._sep3 = tk.Frame(main_frame, height=1, bg='#cccccc', width=300)
            app._total_with_brackets_label = tk.Label(main_frame, font=("Segoe UI", 9, "bold"), bg='#ffffe0', fg='#000000', justify="left")

        # === Извлечение данных ===
        name = str(product.get('Наименование', ''))
        art = str(product.get('Артикул', ''))
        power = product.get('Мощность, Вт', '')
        weight = product.get('Вес, кг', 0)
        volume = product.get('Объем, м3', 0)

        # Импортируем re в начале метода
        import re
        
        # Извлекаем параметры из названия
        radiator_type = None
        height = None
        length = None
        try:
            # Пробуем найти в формате /тип/высота/длина
            match = re.search(r'/(\d{2})/(\d{3,4})/(\d{3,4})', name)
            if match:
                radiator_type, height, length = match.groups()
                height, length = int(height), int(length)
            else:
                # Пробуем другой формат
                parts = name.split('/')
                if len(parts) >= 3:
                    # Последняя часть - длина
                    length_part = parts[-1].strip()
                    length_match = re.search(r'(\d{3,4})', length_part)
                    if length_match:
                        length = int(length_match.group(1))
                    
                    # Предпоследняя часть - высота
                    height_part = parts[-2].strip()
                    height_match = re.search(r'(\d{3,4})', height_part)
                    if height_match:
                        height = int(height_match.group(1))
                    
                    # Ищем тип в предыдущих частях
                    for part in reversed(parts[:-2]):
                        type_match = re.search(r'(\d{2})', part)
                        if type_match:
                            radiator_type = type_match.group(1)
                            break
        except Exception as e:
            print(f"[DEBUG] Ошибка извлечения параметров: {e}")

        # === Определяем количество радиаторов из ячейки ===
        qty_radiators = 1
        # Ищем значение в entry_values по артикулу
        for (key, val) in app.entry_values.items():
            if isinstance(key, tuple) and len(key) >= 2 and key[1] == art:
                qty_radiators = app.spec_generator.parse_quantity(val) or 1
                break

        # === Формат параметров ===
        power_text = f"Мощность: {power} Вт" if power else "Мощность: не указана"
        params_text = f"{power_text} • Вес: {weight} кг • Объём: {volume} м³"

        def format_price_value(val):
            try:
                p = float(val)
                return f"{p:,.2f}".replace(",", " ").replace(".", ",")
            except:
                return None

        # === Цена радиатора со скидкой (на указанное количество) ===
        base_price = product.get('Цена, руб (с НДС)', '') or product.get('Цена, руб', '')
        try:
            disc_rad = float(app.radiator_discount_var.get() or "0")
            disc_rad = max(0.0, min(100.0, disc_rad))
        except:
            disc_rad = 0.0
        try:
            price_val = float(base_price)
            rad_price_disc_per_unit = price_val * (1.0 - disc_rad / 100.0)
            rad_price_total = rad_price_disc_per_unit * qty_radiators
        except:
            rad_price_disc_per_unit = None
            rad_price_total = None

        if rad_price_disc_per_unit is not None:
            radiator_price_str = (
                f"Цена с НДС: {format_price_value(rad_price_disc_per_unit)} руб × "
                f"{qty_radiators} шт = {format_price_value(rad_price_total)} руб"
            )
        else:
            radiator_price_str = "Цена: не указана"

        # === Обновляем основные строки ===
        if not app._hover_tooltip.winfo_exists():
            return

        app._name_label.config(text=name)
        app._art_label.config(text=f"Артикул: {art}")
        app._params_label.config(text=params_text)
        app._price_label.config(text=radiator_price_str)

        # === Сброс видимости блока кронштейнов ===
        app._brackets_info_label.pack_forget()
        for lbl in app._bracket_lines:
            lbl.pack_forget()
        app._sep3.pack_forget()
        app._total_with_brackets_label.pack_forget()

        # === Обработка кронштейнов ===
        bracket_choice = app.bracket_var.get()
        if bracket_choice != "Без кронштейнов" and radiator_type and height and length:
            try:
                brackets_list = app.spec_generator.calculate_brackets(
                    radiator_type=radiator_type,
                    length=length,
                    height=height,
                    bracket_type=bracket_choice,
                    qty_radiator=qty_radiators
                )
                if brackets_list:
                    app._brackets_info_label.config(text="Кронштейны приобретаются отдельно")
                    app._brackets_info_label.pack(anchor="w")

                    total_brackets_sum = 0.0
                    lines_used = 0

                    for art_bracket, qty_bracket in brackets_list:
                        mask = app.brackets_df['Артикул'] == art_bracket
                        bracket_row = app.brackets_df[mask]
                        if bracket_row.empty:
                            continue
                        bracket_info = bracket_row.iloc[0]
                        full_name = str(bracket_info['Наименование'])

                        # Удаляем "Кронштейн " и всё в скобках
                        display_name = full_name
                        if display_name.startswith("Кронштейн "):
                            display_name = display_name[len("Кронштейн "):]
                        display_name = re.sub(r'\s*\(.*?\)', '', display_name).strip()

                        base_bracket_price = bracket_info.get('Цена, руб', 0)
                        try:
                            disc_br = float(app.bracket_discount_var.get() or "0")
                            disc_br = max(0.0, min(100.0, disc_br))
                        except:
                            disc_br = 0.0
                        try:
                            bracket_price_val = float(base_bracket_price)
                            bracket_price_disc = bracket_price_val * (1.0 - disc_br / 100.0)
                            line_total = bracket_price_disc * qty_bracket
                            total_brackets_sum += line_total
                        except:
                            bracket_price_disc = None
                            line_total = None

                        qty_per_radiator = qty_bracket // qty_radiators if qty_radiators > 0 else qty_bracket

                        if bracket_price_disc is not None:
                            line_text = (
                                f"{display_name} — "
                                f"{qty_per_radiator} шт × {qty_radiators} рад × "
                                f"{format_price_value(bracket_price_disc)} руб = "
                                f"{format_price_value(line_total)} руб"
                            )
                        else:
                            line_text = f"{display_name} — {qty_bracket} шт (цена не указана)"

                        if lines_used < len(app._bracket_lines):
                            app._bracket_lines[lines_used].config(text=line_text)
                            app._bracket_lines[lines_used].pack(anchor="w")
                            lines_used += 1

                    if rad_price_total is not None:
                        total_with_brackets = rad_price_total + total_brackets_sum
                        total_str = f"Итого с кронштейнами: {format_price_value(total_with_brackets)} руб"
                        app._total_with_brackets_label.config(text=total_str)
                        app._sep3.pack(fill="x", pady=3)
                        app._total_with_brackets_label.pack(anchor="w")

            except Exception as e:
                print(f"[ERROR] Ошибка подбора кронштейнов: {e}")

        # === Умное позиционирование (горизонтальное И вертикальное) ===
        pointer_x = app.root.winfo_pointerx()
        pointer_y = app.root.winfo_pointery()
        screen_width = app.root.winfo_screenwidth()
        screen_height = app.root.winfo_screenheight()

        app._hover_tooltip.update_idletasks()
        tooltip_width = app._hover_tooltip.winfo_reqwidth()
        tooltip_height = app._hover_tooltip.winfo_reqheight()

        x = pointer_x + 15
        y = pointer_y + 15

        if x + tooltip_width > screen_width:
            x = pointer_x - tooltip_width - 15
        if y + tooltip_height > screen_height:
            y = pointer_y - tooltip_height - 15
        if y < 0:
            y = 10

        app._hover_tooltip.wm_geometry(f"+{x}+{y}")
        app._hover_tooltip.deiconify()

    def navigate_matrix(self, event, current_row, current_col, direction):
        """
        Навигация по матрице с помощью стрелок клавиатуры
        С подсветкой заголовков для новой ячейки
        """
        # Получаем все дочерние виджеты матрицы
        children = self.app.scrollable_matrix_frame.grid_slaves()

        # Находим следующую ячейку в зависимости от направления
        if direction == "up":
            target_row = current_row - 1
            target_col = current_col
        elif direction == "down":
            target_row = current_row + 1
            target_col = current_col
        elif direction == "left":
            target_row = current_row
            target_col = current_col - 1
        elif direction == "right":
            target_row = current_row
            target_col = current_col + 1
        else:
            return "break"

        # Ищем Entry виджет на нужной позиции
        target_entry = None
        for child in children:
            info = child.grid_info()
            if info:
                row = info.get('row', -1)
                col = info.get('column', -1)
                if row == target_row and col == target_col and isinstance(child, tk.Entry) and child['state'] != 'disabled':
                    target_entry = child
                    break

        # Если нашли Entry - переходим к нему и подсвечиваем заголовки
        if target_entry:
            target_entry.focus_set()
            target_entry.select_range(0, tk.END)
            # Подсвечиваем заголовки для новой ячейки
            self.highlight_headers(target_row, target_col)

        # Всегда возвращаем "break" чтобы предотвратить стандартную обработку
        return "break"

    def create_top_panel(self, parent):
        """
        Создает верхнюю панель с меню.
        """
        self.app.top_panel = ttk.Frame(parent)
        self.app.top_panel.pack(fill="x", pady=(0, 10))
        # Контейнер для кнопок меню с равномерным распределением
        menu_frame = ttk.Frame(self.app.top_panel)
        menu_frame.pack(fill="x", expand=True)

        # Кнопка "Создать спецификацию"
        create_btn = ttk.Button(
            menu_frame,
            text="Создать спецификацию",
            command=lambda: self.app.generate_spec("excel")
        )
        create_btn.grid(row=0, column=0, sticky="ew", padx=5)

        # ========== ИЗМЕНЕНИЕ: кнопка "Загрузить из:" теперь обычная кнопка ==========
        def unified_load():
            """
            Единый метод загрузки файлов.
            Открывает диалог выбора файла и определяет тип по расширению.
            """
            file_path = filedialog.askopenfilename(
                title="Выберите файл спецификации",
                filetypes=[
                    ("Все поддерживаемые файлы", "*.xlsx *.xls *.xlsm *.ods *.csv *.tsv *.txt *.pdf"),
                    ("Excel файлы", "*.xlsx *.xls *.xlsm"),
                    ("OpenOffice/LibreOffice", "*.ods"),
                    ("CSV/TSV файлы", "*.csv *.tsv *.txt"),
                    ("PDF файлы", "*.pdf"),
                    ("Все файлы", "*.*")
                ]
            )
            if not file_path:
                return
            
            # Определяем тип файла по расширению
            _, ext = os.path.splitext(file_path)
            ext = ext.lower()
            
            # PDF файлы - передаем путь в метод
            if ext == '.pdf':
                self.app.load_pdf_spec(file_path)  # <-- ПЕРЕДАЕМ ПУТЬ!
            # Excel и другие табличные форматы
            elif ext in ['.xlsx', '.xls', '.xlsm', '.ods', '.csv', '.tsv', '.txt']:
                self.app.load_foreign_spec_from_path(file_path)
            else:
                messagebox.showerror("Ошибка", f"Неподдерживаемый формат файла: {ext}")
        
        load_btn = ttk.Button(
            menu_frame,
            text="Загрузить спецификацию",
            command=unified_load
        )
        load_btn.grid(row=0, column=1, sticky="ew", padx=5)

        # Кнопка "Информация" (остается как Menubutton)
        info_btn = ttk.Menubutton(menu_frame, text="Информация")
        info_menu = tk.Menu(info_btn, tearoff=0)
        
        info_items = [
            ("Лицензионное соглашение", lambda: self.app.show_info("agreement")),
            ("Инструкция по использованию программы", self.app.open_instruction_pdf),
            ("Прайс-лист от 30.04.26", self.app.open_price_list),
            ("Формуляр для регистрации проектов", self.app.open_project_form),
            ("Каталог отопительного оборудования", lambda: webbrowser.open("https://laggartt.ru/catalogs/laggartt/#p=499")),
            ("Паспорт на радиатор", lambda: webbrowser.open("https://b24.ez.meteor.ru/~yKwOz")),
            ("Сертификат соответствия", lambda: webbrowser.open("https://b24.ez.meteor.ru/~jmXyC")),
            ("Пересчёт мощностей радиаторов LaggarTT", self.app.open_power_calculation),
        ]
        
        for idx, (item_text, command) in enumerate(info_items):
            info_menu.add_command(label=item_text, command=command)
            if idx == 1 or idx == 4:  # Разделители после инструкции и после каталога
                info_menu.add_separator()
        
        info_btn["menu"] = info_menu
        info_btn.grid(row=0, column=2, sticky="ew", padx=5)

        # Кнопка "Проверить обновление"
        update_btn = ttk.Button(
            menu_frame,
            text="Проверить обновление",
            command=lambda: webbrowser.open("https://b24.engpx.ru/~kMmVo"),
            width=18
        )
        update_btn.grid(row=0, column=3, sticky="ew", padx=5)

        # Настраиваем равномерное распределение колонок
        total_columns = 4  # Создать, Загрузить, Информация, Проверить обновление
        for i in range(total_columns):
            menu_frame.grid_columnconfigure(i, weight=1)

    def create_matrix_container(self, parent):
        """
        Создает контейнер для матрицы радиаторов.
        Матрица всегда видна целиком без прокрутки.
        """
        self.app.matrix_container = ttk.Frame(parent)
        # Используем fill="both" и expand=True, чтобы контейнер занимал всё доступное место
        self.app.matrix_container.pack(fill="both", expand=True, padx=2, pady=2)

        # УБИРАЕМ ВЕРТИКАЛЬНЫЙ ТЕКСТ "высота радиаторов, мм"
        # Вместо Canvas оставляем просто пустой фрейм для отступов
        self.app.height_label_canvas = ttk.Frame(self.app.matrix_container, width=5)
        self.app.height_label_canvas.grid(row=0, column=0, sticky="ns", padx=(0, 0))

        # Внутренний фрейм матрицы радиаторов
        self.app.scrollable_matrix_frame = ttk.Frame(self.app.matrix_container, style='TFrame')
        self.app.scrollable_matrix_frame.grid(row=0, column=1, sticky="nsew")

        # Настраиваем растяжение колонок grid в matrix_container
        self.app.matrix_container.columnconfigure(0, weight=0)  # Пустой фрейм фиксирован
        self.app.matrix_container.columnconfigure(1, weight=1)  # Матрица растягивается
        self.app.matrix_container.rowconfigure(0, weight=1)
        
        # 🔥 ВАЖНО: Настраиваем растяжение для полного отображения матрицы
        # Разрешаем основному окну изменять размер под содержимое
        self.root.pack_propagate(False)  # Запрещаем главному окну сжиматься

    def create_image_tooltip(self, parent, image_path):
        """
        Создает подсказку с картинкой
        """
        try:
            # Проверяем существование файла
            if not os.path.exists(image_path):
                print(f"Файл изображения не найден: {image_path}")
                return None
            tooltip = tk.Toplevel(parent)
            tooltip.wm_overrideredirect(True)
            tooltip.withdraw()
            img = tk.PhotoImage(file=image_path)
            label = ttk.Label(tooltip, image=img)
            label.image = img  # Сохраняем ссылку на изображение
            label.pack()
            return tooltip
        except Exception as e:
            print(f"Ошибка загрузки изображения для подсказки: {e}")
            return None

    def show_image_tooltip(self, tooltip, widget):
        """
        Показывает подсказку с картинкой рядом с указателем мыши.
        Смещение: +40px по горизонтали (вправо), +50px по вертикали (вниз).
        """
        if tooltip:
            # Получаем координаты указателя мыши
            pointer_x = self.root.winfo_pointerx()
            pointer_y = self.root.winfo_pointery()
            # Рассчитываем позицию подсказки
            x = pointer_x + 10
            y = pointer_y + 10
            tooltip.wm_geometry(f"+{x}+{y}")
            tooltip.deiconify()

    def hide_image_tooltip(self, tooltip):
        """
        Скрывает подсказку с картинкой
        """
        if tooltip and tooltip.winfo_exists():
            tooltip.withdraw()

    def show_selected_matrix(self):
        """
        Показывает матрицу для выбранного типа подключения и радиатора
        """
        # Очищаем словари заголовков при создании новой матрицы
        self.column_headers.clear()
        self.row_headers.clear()
        
        for widget in self.app.scrollable_matrix_frame.winfo_children():
            widget.destroy()

        connection = self.app.connection_var.get()
        radiator_type = self.app.radiator_type_var.get()
        
        # Получаем отфильтрованные данные через новый метод
        data = self.app.filter_radiators_by_params(connection, radiator_type)
        
        if data.empty:
            # Если не сработало, пробуем старый способ для обратной совместимости
            sheet_name = f"{connection} {radiator_type}"
            if sheet_name in self.app.sheets:
                data = self.app.sheets[sheet_name]
            else:
                tk.messagebox.showerror("Ошибка", f"Данные для '{connection} {radiator_type}' не найдены")
                return

        lengths = list(range(400, 3100, 100))
        heights = [300, 400, 500, 600, 900]

        # Создаем стиль для заголовков
        style = ttk.Style()
        style.configure('MatrixHeader.TLabel', 
                    font=('Segoe UI', 9),
                    relief='ridge',
                    borderwidth=2,
                    background='#e8e8e8',
                    foreground='#000000')

        style.configure('MatrixRowHeader.TLabel',
                    font=('Segoe UI', 9),
                    relief='ridge',
                    borderwidth=2,
                    background='#e8e8e8',
                    foreground='#000000')

        # Заголовки столбцов (длины) - в первой строке
        for j, l in enumerate(lengths):
            label = ttk.Label(
                self.app.scrollable_matrix_frame,
                text=str(l),
                width=5,
                style='MatrixHeader.TLabel',
                anchor="center"
            )
            label.grid(row=0, column=j+1, sticky="nsew", padx=1, pady=1)
            # Сохраняем ссылку на заголовок столбца
            self.column_headers[j+1] = label  # j+1 потому что столбец 0 - заголовки строк

        # Заголовки строк (высоты) - во второй и последующих строках
        for i, h in enumerate(heights):
            label = ttk.Label(
                self.app.scrollable_matrix_frame,
                text=str(h),
                width=5,
                style='MatrixRowHeader.TLabel',
                anchor="center"
            )
            label.grid(row=i+1, column=0, sticky="nsew", padx=1, pady=1)
            # Сохраняем ссылку на заголовок строки
            self.row_headers[i+1] = label  # i+1 потому что строка 0 - заголовки столбцов

            # Ячейки с радиаторами
            for j, l in enumerate(lengths):
                # Передаем имя листа для обратной совместимости (может быть пустым)
                sheet_name_for_cell = f"{connection} {radiator_type}" if data.empty else ""
                self.create_matrix_cell(sheet_name_for_cell, data, l, h, i+1, j+1)

        # Уменьшаем минимальные размеры ячеек для шрифта 10
        for col in range(len(lengths) + 1):
            self.app.scrollable_matrix_frame.columnconfigure(col, minsize=65, weight=1)

        # Уменьшаем высоту строк
        for i in range(len(heights) + 1):
            self.app.scrollable_matrix_frame.rowconfigure(i, minsize=30)
        
        # 🔥 ВАЖНО: После создания матрицы обновляем геометрию окна
        # чтобы окно точно вмещало всю матрицу без прокрутки
        self.root.after(100, lambda: self.setup_window_geometry())

    def highlight_headers(self, row, column):
        """
        Подсвечивает заголовки строки и столбца для указанной ячейки
        row: номер строки ячейки (1-5)
        column: номер столбца ячейки (1-27)
        """
        # Подсвечиваем заголовок столбца
        if column in self.column_headers:
            self.column_headers[column].configure(style='HighlightedHeader.TLabel')
        
        # Подсвечиваем заголовок строки
        if row in self.row_headers:
            self.row_headers[row].configure(style='HighlightedHeader.TLabel')

    def reset_headers_highlight(self):
        """
        Возвращает все заголовки к обычному стилю
        """
        # Сбрасываем подсветку всех заголовков столбцов
        for col, header in self.column_headers.items():
            header.configure(style='MatrixHeader.TLabel')
        
        # Сбрасываем подсветку всех заголовков строк
        for row, header in self.row_headers.items():
            header.configure(style='MatrixRowHeader.TLabel')

    def create_context_menu(self, tree, spec_data):
        """
        Создает контекстное меню для удаления строк
        """
        context_menu = tk.Menu(tree, tearoff=0)
        context_menu.add_command(
            label="Удалить",
            command=lambda: self.app.delete_selected_row(tree, spec_data)
        )
        context_menu.add_separator()  # Добавляем разделитель

        def show_context_menu(event):
            item = tree.identify_row(event.y)
            if item:
                tree.selection_set(item)
                context_menu.post(event.x_root, event.y_root)

        tree.bind("<Button-3>", show_context_menu)

