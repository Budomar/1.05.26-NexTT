# Файл: `ARCHITECTURE.md` (обновлённая версия)

```markdown
# ARCHITECTURE.md — Архитектурный якорь проекта NexTT

Этот файл содержит ключевую информацию о новой архитектуре. Он используется как "якорь контекста" при работе с ИИ в разных чатах.

## 1. Общая архитектура (Гибридный подход)

Проект сочетает монолитное ядро (интерфейс, расчёты) с модульной подсистемой импорта и парсинга.

```
┌─────────────────────────────────────────────────────────────┐
│                     MONOLITH (ЯДРО)                          │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐  │
│  │ RadiatorApp │  │InterfaceBuilder│  │   SpecGenerator    │  │
│  │   (ядро)    │  │               │  │ (НЕ МЕНЯТЬ СИГНАТУРЫ)│  │
│  └─────────────┘  └─────────────┘  └─────────────────────┘  │
│         │                                                     │
│         ▼                                                     │
│  ┌──────────────────────────────────────────────────────┐    │
│  │                  ImportFacade (Фасад)                 │    │
│  │  Единственная точка входа в подсистему импорта       │    │
│  └──────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                 MODULES (ПОДСИСТЕМА ИМПОРТА)                 │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐  │
│  │   loading   │  │   parsing   │  │      matching       │  │
│  │  загрузчики │  │   парсеры   │  │  поиск аналогов    │  │
│  └─────────────┘  └─────────────┘  └─────────────────────┘  │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐  │
│  │  learning   │  │    models   │  │       utils         │  │
│  │  обучение   │  │   структуры │  │      логгер         │  │
│  └─────────────┘  └─────────────┘  └─────────────────────┘  │
└─────────────────────────────────────────────────────────────┘
```

## 2. Структура пакетов

```
project_root/
│
├── main.py                      # Точка входа, класс RadiatorApp
├── interface_builder.py          # InterfaceBuilder
├── spec_generator.py             # SpecGenerator (НЕ МЕНЯТЬ СИГНАТУРЫ!)
├── meteor_selector.py            # MeteorSelector (будет модифицирован)
│
├── models/                       # Единые структуры данных
│   └── __init__.py               # Все dataclass'ы (ParsedRadiator, AnalogCandidate, ImportResult)
│
├── utils/                        # Вспомогательные модули
│   └── logger.py                 # AppLogger
│
├── parsing/                       # Парсинг названий
│   ├── __init__.py
│   ├── normalizer.py             # TextNormalizer
│   ├── brand_detector.py         # BrandDetector
│   ├── connection_detector.py    # ConnectionDetector
│   ├── base_parser.py            # BaseBrandParser
│   ├── prado_parser.py           # PradoParser (priority=100)
│   ├── oasis_parser.py           # OasisParser (priority=90)
│   ├── kermi_parser.py           # KermiParser (priority=90)
│   ├── royal_parser.py           # RoyalParser (priority=80)
│   ├── evra_parser.py            # EvraParser (priority=80)
│   ├── lidea_parser.py           # LideaParser (priority=70)
│   ├── rommer_parser.py          # RommerParser (priority=70)
│   ├── universal_parser.py       # UniversalParser (priority=0)
│   ├── parser_registry.py        # ParserRegistry (автообнаружение)
│   └── orchestrator.py           # ParsingOrchestrator
│
├── matching/                      # Поиск аналогов и таблица
│   ├── __init__.py
│   ├── laggar_index.py           # LaggarIndex
│   ├── analog_finder.py          # AnalogFinder
│   ├── matching_table.py         # MatchingTable
│   └── import_manager.py         # ImportManager
│
├── loading/                       # Загрузчики файлов
│   ├── __init__.py
│   ├── excel_loader.py           # ExcelLoader
│   ├── pdf_loader.py             # PDFLoader
│   ├── column_selector_simple.py # SimpleColumnSelector
│   └── pdf_navigator.py          # PdfNavigator (ленивая загрузка + кэш)
│
├── learning/                      # Обучение
│   ├── __init__.py
│   ├── rule.py                   # LearnedRule
│   └── learning_engine.py        # LearningEngine (с валидацией и очисткой)
│
├── integration/                   # Интеграционный слой
│   └── facade.py                 # ImportFacade
│
├── tools/                         # Инструменты
│   └── migrate_patterns.py       # Скрипт миграции
│
├── build.spec                     # Конфигурация PyInstaller
├── requirements.txt               # Зависимости
├── ARCHITECTURE.md                # Этот файл
│
├── icon.ico                       # Иконка приложения
├── 1.png, 2.png, 3.png            # Подсказки для типов подключения
├── PBO3.png                        # Логотип
├── Матрица.xlsx                    # Основные данные
├── Инструкция.pdf                  # Руководство пользователя
├── Прайс-лист.xlsx                 # Прайс-лист
├── Формуляр для регистрации проектов.xlsm  # Формуляр
└── Программа пересчета мощностей радиаторов LaggarTT.xlsx  # Калькулятор
```

## 3. Ключевые контракты (неизменяемы)

### 3.1. Фасад (единственная точка входа для старого кода)

```python
# integration/facade.py
@dataclass
class ImportResult:
    success: bool
    data: List[Dict]
    correspondence_df: pd.DataFrame
    errors: List[str]
    warnings: List[str]

class ImportFacade:
    @staticmethod
    def import_file(file_path: str, app) -> ImportResult
    @staticmethod
    def process_raw_data(raw_data: List[Dict], app) -> ImportResult
    @staticmethod
    def commit_to_matrix(confirmed_data: List[Dict], app) -> bool
```

### 3.2. Модели данных

```python
# models/__init__.py
@dataclass
class ParsedRadiator:
    brand: Optional[str]
    series: Optional[str]
    connection: str  # 'VK-правое', 'VK-левое', 'K-боковое'
    type: str
    height: int
    length: int
    raw_text: str
    confidence: float

@dataclass
class AnalogCandidate:
    article: str
    name: str
    connection: str
    type: str
    height: int
    length: int
    exact_match: bool
    deviation: int
    power: Optional[float] = None
    weight: Optional[float] = None
    volume: Optional[float] = None
    price: Optional[float] = None
```

### 3.3. Базовый парсер

```python
# parsing/base_parser.py
class BaseBrandParser(ABC):
    @property
    @abstractmethod
    def brand_name(self) -> str: ...
    
    @property
    def priority(self) -> int: return 0  # чем выше, тем раньше
    
    @abstractmethod
    def can_parse(self, text: str) -> bool: ...
    
    @abstractmethod
    def parse(self, text: str) -> Optional[ParsedRadiator]: ...
```

## 4. Интеграция с `RadiatorApp`

В `RadiatorApp` добавляются новые атрибуты:

```python
self.laggar_index = LaggarIndex()          # строится после load_data()
self.learning_engine = LearningEngine()    # загружает learned_rules.json
self.logger = AppLogger(self)               # единый логгер
```

Новые методы загрузки (вызываются из меню):
- `load_foreign_spec_new()` — для Excel/CSV
- `load_pdf_spec_new()` — для PDF

## 5. Охраняемая бизнес-логика (НЕ МЕНЯТЬ!)

Следующие методы должны работать идентично версии 1.4:

| Компонент | Метод | Описание |
|-----------|-------|----------|
| Расчёт кронштейнов | `SpecGenerator.calculate_brackets()` | Формулы подбора |
| Подготовка спецификации | `SpecGenerator.prepare_spec_data()` | Применение скидок |
| Генерация Excel | `SpecGenerator.save_excel_spec()` | Формат, стили, итоги |
| Навигация по матрице | `InterfaceBuilder.navigate_matrix()` | Стрелки, Tab, Enter |
| Валидация ввода | `RadiatorApp.validate_input()` | Только цифры и '+' |
| Валидация скидок | `RadiatorApp.validate_discount()` | Числа 0-100, 2 знака |
| Подсказки на ячейках | `InterfaceBuilder.show_tooltip_on_hover()` | Полная спецификация (п.1.10) |
| Подсказки на кнопках | `InterfaceBuilder.show_image_tooltip()` | Изображения 1.png, 2.png, 3.png |

## 6. Внешние ресурсы

### Статические (в EXE)
- `icon.ico` — иконка
- `1.png`, `2.png`, `3.png` — подсказки подключения
- `PBO3.png` — логотип
- `Матрица.xlsx` — основные данные
- `Инструкция.pdf`, `Прайс-лист.xlsx`, формуляры, калькулятор

### Динамические (рядом с .exe)
- `learned_rules.json` — обученные правила
- `error_log.txt` — журнал ошибок (ротация 10 МБ)
- `settings.json` — настройки окна

### Временные (кэш)
- `%TEMP%/nexTT/pdf_cache/` — кэш миниатюр PDF

## 7. Правила расширения

1. **Новый парсер бренда** = новый файл в `parsing/`, наследующий `BaseBrandParser`.
2. **Приоритет** задаётся через `priority` (100 — частые бренды, 0 — универсальный).
3. **Реестр парсеров** (`ParserRegistry`) автоматически обнаруживает все классы.
4. **Обученные правила** сохраняются в `learned_rules.json`.
5. **Индекс** (`LaggarIndex`) перестраивается при каждой загрузке данных.
6. **Миграция** старых правил выполняется скриптом `tools/migrate_patterns.py`.