import os
import sys
import re
import json
import gc
import time
import queue
import threading
import traceback
import string
import platform
import subprocess
import tempfile
import webbrowser
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Any, Callable
from pathlib import Path
import pandas as pd
import numpy as np
import pyperclip
import chardet
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, Border, Side, numbers
from openpyxl.utils import get_column_letter
from spec_normalizer import SpecNormalizer
try:
    import fitz  # PyMuPDF
    from PIL import Image, ImageTk
    from io import BytesIO
    HAS_PDF_LIBS = True
except ImportError:
    print("[WARNING] Библиотеки для миниатюр PDF не установлены")
    HAS_PDF_LIBS = False

try:
    import pdfplumber
    HAS_PDFPLUMBER = True
except ImportError:
    HAS_PDFPLUMBER = False
    print("[WARNING] pdfplumber не установлен, PDF функциональность ограничена")

# ==============================================================================
# ГРАФИЧЕСКИЙ ИНТЕРФЕЙС (TKINTER)
# ==============================================================================
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, scrolledtext

class PatternManager:
    """Управляет шаблонами для автоматического определения параметров радиаторов конкурентов."""

    def __init__(self, patterns_file: str = "patterns.json"):
        self.patterns_file = patterns_file
        # Определяем путь к файлу РЯДОМ с .exe (или скриптом)
        self.external_file_path = os.path.join(os.path.dirname(sys.argv[0]), self.patterns_file)
        self.patterns: List[Dict[str, Any]] = []
        self.load_patterns()

    def resource_path(self, relative_path):
        """Get absolute path to resource, works for dev and for PyInstaller"""
        try:
            # PyInstaller создаёт временную папку _MEIPASS
            base_path = sys._MEIPASS
        except Exception:
            base_path = os.path.abspath(".")
        return os.path.join(base_path, relative_path)

    def load_patterns(self):
        """Загружает паттерны из внешнего файла (patterns.json рядом с .exe).
        Если файла нет — создаёт его на основе встроенного ресурса."""
        
        # 1. Если внешний файл существует — грузим из него
        if os.path.exists(self.external_file_path):
            try:
                with open(self.external_file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.patterns = self._ensure_list_format(data)
                    # Логирование убрано
                    return
            except Exception as e:
                print(f"[ERROR] Ошибка загрузки внешнего {self.external_file_path}: {e}")

        # 2. Если внешнего файла нет — создаём его из ВСТРОЕННОГО ресурса
        try:
            internal_path = self.resource_path("patterns.json")
            if os.path.exists(internal_path):
                # Читаем встроенный файл
                with open(internal_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.patterns = self._ensure_list_format(data)
                # Копируем встроенный файл во внешний
                with open(self.external_file_path, 'w', encoding='utf-8') as f:
                    json.dump(self.patterns, f, ensure_ascii=False, indent=4)
            else:
                self.patterns = []
                with open(self.external_file_path, 'w', encoding='utf-8') as f:
                    json.dump(self.patterns, f, ensure_ascii=False, indent=4)
                
        except Exception as e:
            print(f"[ERROR] Ошибка инициализации паттернов: {e}")
            self.patterns = []

    def _ensure_list_format(self, data):
        """Преобразует данные в формат списка, даже если пришёл словарь (старый формат)."""
        if isinstance(data, list):
            return data
        elif isinstance(data, dict):
            # Старый формат — конвертируем
            print("[PATTERNS] Конвертация старого формата (dict) в новый (list)...")
            return self._convert_old_format(data)
        else:
            return []        

    def _convert_old_format(self, old_data: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Конвертирует старый формат (словарь полных названий) в новый (список паттернов)."""
        new_patterns = []
        for original_name, params in old_data.items():
             # Создаем паттерн, который ищет точное совпадение всей строки
             # re.escape экранирует специальные символы
             escaped_name = re.escape(original_name.lower())
             # Заменяем экранированные пробелы на \s+ (один или более пробельных символов)
             # Это делает правило более устойчивым к незначительным изменениям форматирования
             pattern_for_exact_match = escaped_name.replace(r'\ ', r'\s+')
             new_rule = {
                 "pattern": pattern_for_exact_match,
                 "connection": params.get("connection", "VK-правое"),
                 "rad_type": params.get("rad_type", "10"),
                 "height": params.get("height", 500),
                 "length": params.get("length", 1000),
                 "source": "converted" # Метка для отладки
             }
             new_patterns.append(new_rule)
        return new_patterns

    def save_pattern(self, name, connection, rad_type, height, length, art, met_name):
        """
        Сохраняет новое правило в ВНЕШНИЙ файл patterns.json (рядом с .exe)
        """
        try:
            print(f"\n[SAVE_PATTERN] Сохранение паттерна для: '{name}'")
            print(f"[SAVE_PATTERN] Параметры: conn={connection}, type={rad_type}, h={height}, l={length}")
            
            # Создаём умный паттерн
            pattern = self._create_smart_pattern(name.lower(), rad_type, height, length)
            
            new_pattern = {
                "pattern": pattern,
                "connection": connection,
                "rad_type": rad_type,
                "height": height,
                "length": length,
                "source": "learned",
                "original_example": name,
                "learned_art": art,
                "learned_meteor_name": met_name,
                "learned_timestamp": datetime.now().isoformat()
            }
            
            # Загружаем существующие паттерны
            if os.path.exists(self.external_file_path):
                try:
                    with open(self.external_file_path, 'r', encoding='utf-8') as f:
                        patterns = json.load(f)
                    if not isinstance(patterns, list):
                        patterns = []
                except Exception:
                    patterns = []
            else:
                patterns = []
            
            # Проверяем на дубликаты (по комбинации pattern + connection)
            duplicate_found = False
            for i, existing in enumerate(patterns):
                if (existing.get("pattern") == pattern and 
                    existing.get("connection") == connection and
                    existing.get("rad_type") == rad_type):
                    # Обновляем существующий
                    patterns[i] = new_pattern
                    duplicate_found = True
                    print(f"[SAVE_PATTERN] Обновлён существующий паттерн (дубликат)")
                    break
            
            if not duplicate_found:
                # Добавляем новый паттерн в начало
                patterns.insert(0, new_pattern)
            
            # Сохраняем
            with open(self.external_file_path, 'w', encoding='utf-8') as f:
                json.dump(patterns, f, ensure_ascii=False, indent=4)
            
            print(f"[SAVE_PATTERN] ✅ Сохранено в: {self.external_file_path}")
            print(f"[SAVE_PATTERN] Всего паттернов: {len(patterns)}")
            
            # Перезагружаем паттерны в память
            self.patterns = patterns
            
        except Exception as e:
            print(f"[SAVE_PATTERN] ❌ Ошибка: {e}")
            import traceback
            traceback.print_exc()

    def _create_smart_pattern(self, name_lower, rad_type, height, length):
        """
        Создает умный regex-паттерн на основе названия радиатора.
        Заменяет конкретные числа на именованные группы захвата.
        """
        import re
        
        print(f"\n[CREATE_PATTERN] Вход: name='{name_lower}', type={rad_type}, h={height}, l={length}")
        
        # ========== ЛИДЕЯ ==========
        lidea_pattern = r'(л[кkуy])\s*(\d{2})[\-\s]*(\d{3,4})'
        lidea_match = re.search(lidea_pattern, name_lower)
        
        if lidea_match:
            pattern = (r'(?P<brand>л[кkуy])\s*'
                       r'(?P<type>\d{2})[\-\s]*'
                       r'(?P<code>\d{3,4})')
            print(f"[CREATE_PATTERN] Лидея: {pattern}")
            return pattern
        
        # ========== ОБЫЧНЫЙ ПАТТЕРН ==========
        # Нормализуем
        normalized = re.sub(r'\s+', ' ', name_lower.strip())
        
        # Экранируем специальные символы regex
        escaped = re.escape(normalized)
        
        type_str = str(rad_type)
        height_str = str(height)
        length_str = str(length)
        
        # Заменяем длину (самое длинное число) — используем lambda для замены
        length_escaped = re.escape(length_str)
        escaped = re.sub(
            r'(?<!\d)' + length_escaped + r'(?!\d)',
            lambda m: '(?P<length>\\d{3,4})',
            escaped
        )
        
        # Заменяем высоту
        height_escaped = re.escape(height_str)
        escaped = re.sub(
            r'(?<!\d)' + height_escaped + r'(?!\d)',
            lambda m: '(?P<height>\\d{2,4})',
            escaped
        )
        
        # Заменяем тип
        type_escaped = re.escape(type_str)
        escaped = re.sub(
            r'(?<!\d)' + type_escaped + r'(?!\d)',
            lambda m: '(?P<type>\\d{1,2})',
            escaped
        )
        
        # Делаем пробелы гибкими
        escaped = escaped.replace('\\ ', '\\s+')
        # Делаем дефисы и слеши гибкими
        escaped = re.sub(r'\\-', r'[\\-\\s]*', escaped)
        escaped = re.sub(r'\\/', r'[\\s\\\\/]*', escaped)
        
        print(f"[CREATE_PATTERN] Итоговый паттерн: {escaped}")
        return escaped

    def test_pattern_on_series(self, pattern_index: int, test_names: List[str]):
        """
        Тестирует паттерн на серии названий для отладки.
        """
        if 0 <= pattern_index < len(self.patterns):
            pattern_data = self.patterns[pattern_index]
            regex_pattern = pattern_data["pattern"]
            
            print(f"\n=== ТЕСТ ПАТТЕРНА #{pattern_index} ===")
            print(f"Паттерн: {regex_pattern}")
            print(f"Пример: {pattern_data.get('original_example', 'N/A')}")
            
            compiled_regex = re.compile(regex_pattern, re.IGNORECASE)
            
            for test_name in test_names:
                match = compiled_regex.search(test_name.lower())
                if match:
                    print(f"✅ СОВПАДЕНИЕ: {test_name}")
                    if "type" in match.groupdict():
                        print(f"   Тип: {match.group('type')}")
                    if "height" in match.groupdict():
                        print(f"   Высота: {match.group('height')}")
                    if "length" in match.groupdict():
                        print(f"   Длина: {match.group('length')}")
                else:
                    print(f"❌ НЕТ СОВПАДЕНИЯ: {test_name}")        

    def find_match(self, name: str) -> Optional[Dict[str, Any]]:
        """
        Ищет подходящий паттерн для названия и извлекает параметры.
        
        Алгоритм:
        1. Перебирает все сохранённые паттерны
        2. Для каждого проверяет совпадение с названием
        3. Если паттерн содержит именованные группы (?P<type>...), извлекает значения
        4. Если паттерн из Лидеи — парсит код (высота + длина)
        5. Выбирает паттерн с наилучшим приоритетом (learned > converted)
        """
        name_lower = name.lower().strip()
        name_original = name
        
        best_match = None
        best_priority = -1
        
        for pattern_data in self.patterns:
            try:
                regex_pattern = pattern_data.get("pattern", "")
                if not regex_pattern:
                    continue
                
                compiled = re.compile(regex_pattern, re.IGNORECASE)
                match = compiled.search(name_lower)
                
                if not match:
                    continue
                
                # Определяем приоритет источника паттерна
                source = pattern_data.get("source", "default")
                priority = 3 if source == "learned" else (2 if source == "converted" else 1)
                
                if priority <= best_priority:
                    continue
                
                # Извлекаем параметры
                connection = pattern_data.get("connection", "VK-правое")
                rad_type = pattern_data.get("rad_type", "10")
                height = pattern_data.get("height", 500)
                length = pattern_data.get("length", 1000)
                
                # Если есть именованные группы — используем их значения
                groupdict = match.groupdict() if hasattr(match, 'groupdict') else {}
                
                if groupdict:
                    # Тип
                    if "type" in groupdict and groupdict["type"]:
                        rad_type = groupdict["type"]
                    
                    # Высота и длина
                    if "height" in groupdict and groupdict["height"]:
                        try:
                            height = int(groupdict["height"])
                        except ValueError:
                            pass
                    
                    if "length" in groupdict and groupdict["length"]:
                        try:
                            length = int(groupdict["length"])
                        except ValueError:
                            pass
                    
                    # Спецобработка Лидеи: из кода извлекаем высоту и длину
                    if "code" in groupdict and groupdict["code"]:
                        code = groupdict["code"]
                        height, length = self._decode_lidea_code(code, height, length)
                        # Для Лидеи также определяем подключение по префиксу
                        if "brand" in groupdict:
                            brand = groupdict["brand"].lower()
                            if brand in ['лк', 'lk']:
                                connection = 'K-боковое'
                            else:
                                connection = 'VK-правое'
                
                elif len(match.groups()) >= 3:
                    # Если нет именованных групп, но есть обычные — берём первые три
                    try:
                        rad_type = match.group(1)
                        height = int(match.group(2))
                        length = int(match.group(3))
                    except (ValueError, IndexError):
                        pass
                
                # Сохраняем лучший результат
                best_priority = priority
                best_match = {
                    "connection": connection,
                    "recognized": True,
                    "matched_by": "saved_pattern",
                    "pattern_source": source,
                    "rad_type": rad_type,
                    "height": height,
                    "length": length,
                }
                
                if "original_example" in pattern_data:
                    best_match["original_example"] = pattern_data["original_example"]
                
            except re.error:
                continue
            except Exception:
                continue
        
        return best_match
    
    def _decode_lidea_code(self, code: str, default_height: int, default_length: int) -> tuple:
        """
        Декодирует код Лидеи: первая цифра = высота, остальные = длина/100.
        """
        try:
            digits = re.sub(r'\D', '', code)
            if not digits or len(digits) < 2:
                return default_height, default_length
            
            first_digit = int(digits[0])
            height_map = {3: 300, 4: 400, 5: 500, 6: 600, 9: 900}
            height = height_map.get(first_digit, default_height)
            
            if len(digits) >= 2:
                last_digits = int(digits[1:])
                length = last_digits * 100
                if length > 3000 and len(digits) >= 3:
                    length = int(digits[-2:]) * 100
            else:
                length = default_length
            
            return height, length
        except:
            return default_height, default_length
    
    def _determine_actual_connection(self, name_lower: str, base_connection: str) -> str:
        """
        Определяет фактическое подключение на основе содержания названия.
        Учитывает симметричные типы радиаторов METEOR (20,21,22).
        """
        # ========== НОРМАЛИЗАЦИЯ НАЗВАНИЯ ==========
        normalized = re.sub(r'[-\s/]+', ' ', name_lower)
        normalized = ' '.join(normalized.split())
        
        # ========== БЛОК ПРАВИЛ ПО БРЕНДАМ ==========
        # Стальные панельные радиаторы
        
        # 1. KERMI
        if any(x in normalized for x in ['kermi', 'kermy']):
            if any(x in normalized for x in ['ftv', 'fkv', 'ft v', 'fk v']):
                print(f"[CONNECTION DEBUG] Kermi FTV/FKV -> нижнее подключение")
                if any(x in normalized for x in ['left', 'lewo', 'лево', ' l ']):
                    return "VK-левое"
                return "VK-правое"
            elif any(x in normalized for x in ['fko', 'fto', 'fk0', 'fk o', 'ft o']):
                print(f"[CONNECTION DEBUG] Kermi FKO/FTO -> боковое подключение")
                return "K-боковое"
        
        # 2. PURMO
        if 'purmo' in normalized:
            if any(x in normalized for x in ['ventil compact', 'ventil-compact', 'ventil_compact', 'vc', ' cv ']):
                print(f"[CONNECTION DEBUG] PURMO Ventil Compact/CV -> нижнее подключение")
                if any(x in normalized for x in ['left', 'lewo', 'лево', ' l ']):
                    return "VK-левое"
                return "VK-правое"
            elif any(x in normalized for x in ['compact', ' c ']):
                print(f"[CONNECTION DEBUG] PURMO Compact/C -> боковое подключение")
                return "K-боковое"
        
        # 3. BUDERUS
        if 'buderus' in normalized:
            if any(x in normalized for x in ['vk-profil', 'vk_profil', 'vkprofil', 'vk profil']):
                print(f"[CONNECTION DEBUG] Buderus VK-Profil -> нижнее подключение")
                if any(x in normalized for x in [' left', ' l ']) or normalized.endswith(' l'):
                    return "VK-левое"
                return "VK-правое"
            elif any(x in normalized for x in ['k-profil', 'k_profil', 'kprofil', 'k profil']):
                print(f"[CONNECTION DEBUG] Buderus K-Profil -> боковое подключение")
                return "K-боковое"
        
        # 4. ROYAL THERMO
        if any(x in normalized for x in ['royal', 'royalthermo', 'royal thermo']):
            if any(x in normalized for x in ['ventil compact', 'ventil-compact', 'vc']):
                print(f"[CONNECTION DEBUG] Royal Thermo VC -> нижнее подключение")
                return "VK-правое"
            elif any(x in normalized for x in ['ventil hygiene', 'ventil-hygiene', 'vh']):
                print(f"[CONNECTION DEBUG] Royal Thermo VH -> нижнее подключение")
                if any(x in normalized for x in ['left', 'lewo', 'лево', ' l ']):
                    return "VK-левое"
                return "VK-правое"
            elif any(x in normalized for x in ['compact', ' c ']) and 'vc' not in normalized:
                print(f"[CONNECTION DEBUG] Royal Thermo C -> боковое подключение")
                return "K-боковое"
            elif any(x in normalized for x in ['hygiene', ' h ']):
                print(f"[CONNECTION DEBUG] Royal Thermo H -> боковое подключение")
                return "K-боковое"
        
        # 5. EVRA
        if 'evra' in normalized:
            if any(x in normalized for x in ['ventil compact', 'ventil-compact', 'cv']):
                print(f"[CONNECTION DEBUG] EVRA CV -> нижнее подключение")
                return "VK-правое"
            elif any(x in normalized for x in ['compact', ' c ']) and 'cv' not in normalized:
                print(f"[CONNECTION DEBUG] EVRA C -> боковое подключение")
                return "K-боковое"
        
        # 6. OASIS
        if 'oasis' in normalized:
            if any(x in normalized for x in ['pn', ' u ']):
                print(f"[CONNECTION DEBUG] Oasis PN/U -> нижнее подключение")
                if 'pn l' in normalized or 'pn_l' in normalized or 'pn-l' in normalized:
                    return "VK-левое"
                return "VK-правое"
            elif any(x in normalized for x in ['pb', ' h ']):
                print(f"[CONNECTION DEBUG] Oasis PB/H -> боковое подключение")
                return "K-боковое"
        
        # 7. PRADO
        if 'prado' in normalized:
            if 'universal' in normalized:
                print(f"[CONNECTION DEBUG] PRADO Universal -> нижнее подключение")
                return "VK-правое"
            elif 'classic' in normalized:
                print(f"[CONNECTION DEBUG] PRADO Classic -> боковое подключение")
                return "K-боковое"
        
        # 8. VALFEX
        if 'valfex' in normalized:
            if 'vc r' in normalized or 'vc_r' in normalized or 'vc-r' in normalized:
                return "VK-правое"
            elif 'vc l' in normalized or 'vc_l' in normalized or 'vc-l' in normalized:
                return "VK-левое"
            elif ' c ' in normalized:
                return "K-боковое"
        
        # 9. ROMMER
        if 'rommer' in normalized:
            if any(x in normalized for x in ['ventil', ' v ']) and 'l' not in normalized:
                return "VK-правое"
            elif 'v l' in normalized or 'v_l' in normalized or 'v-l' in normalized:
                return "VK-левое"
            elif any(x in normalized for x in ['compact', ' c ']):
                return "K-боковое"
            elif 'c h' in normalized or 'c_h' in normalized or 'c-h' in normalized:
                return "K-боковое"
            elif 'v h' in normalized or 'v_h' in normalized or 'v-h' in normalized:
                return "VK-правое"
        
        # 10. LEMAX
        if 'lemax' in normalized:
            if any(x in normalized for x in ['valve compact', 'valve-compact', 'vc']):
                return "VK-правое"
            elif any(x in normalized for x in ['compact', ' c ']):
                return "K-боковое"
        
        # 11. KORADO
        if 'korado' in normalized or 'korado' in normalized:
            # KORADO Radik VK - нижнее, KORADO Radik K - боковое
            if any(x in normalized for x in ['radik vk', 'radik_vk', 'vk']):
                print(f"[CONNECTION DEBUG] KORADO Radik VK -> нижнее подключение")
                if 'l' in normalized[-3:] or 'левое' in normalized:
                    return "VK-левое"
                return "VK-правое"
            elif any(x in normalized for x in ['radik k', 'radik_k', ' k ']):
                print(f"[CONNECTION DEBUG] KORADO Radik K -> боковое подключение")
                return "K-боковое"
        
        # 12. STELRAD
        if 'stelrad' in normalized:
            # Stelrad Planar - боковое, Stelrad Compact - боковое, Stelrad Softline - нижнее
            if 'softline' in normalized:
                print(f"[CONNECTION DEBUG] Stelrad Softline -> нижнее подключение")
                return "VK-правое"
            elif any(x in normalized for x in ['planar', 'compact']):
                print(f"[CONNECTION DEBUG] Stelrad Planar/Compact -> боковое подключение")
                return "K-боковое"
        
        # 13. FERROLI
        if 'ferroli' in normalized:
            # Ferroli ALFA C - боковое, Ferroli ALFA V - нижнее
            if any(x in normalized for x in ['alfa v', 'alfa_v', ' v ']) and 'c' not in normalized:
                print(f"[CONNECTION DEBUG] Ferroli ALFA V -> нижнее подключение")
                return "VK-правое"
            elif any(x in normalized for x in ['alfa c', 'alfa_c', ' c ']):
                print(f"[CONNECTION DEBUG] Ferroli ALFA C -> боковое подключение")
                return "K-боковое"
        
        # 14. RUTERM
        if 'ruterm' in normalized:
            # RUTERM RVP - нижнее, RUTERM RKP - боковое
            if 'rvp' in normalized:
                print(f"[CONNECTION DEBUG] RUTERM RVP -> нижнее подключение")
                return "VK-правое"
            elif 'rkp' in normalized:
                print(f"[CONNECTION DEBUG] RUTERM RKP -> боковое подключение")
                return "K-боковое"
        
        # 15. FORTE
        if 'forte' in normalized:
            # FORTE FV - нижнее, FORTE FK - боковое
            if 'fv' in normalized:
                print(f"[CONNECTION DEBUG] FORTE FV -> нижнее подключение")
                return "VK-правое"
            elif 'fk' in normalized:
                print(f"[CONNECTION DEBUG] FORTE FK -> боковое подключение")
                return "K-боковое"
        
        # 16. TERMA
        if 'terma' in normalized:
            # TERMA Terma C - боковое, Terma V - нижнее
            if any(x in normalized for x in [' v ', 'v-']):
                print(f"[CONNECTION DEBUG] TERMA V -> нижнее подключение")
                return "VK-правое"
            elif any(x in normalized for x in [' c ', 'c-']):
                print(f"[CONNECTION DEBUG] TERMA C -> боковое подключение")
                return "K-боковое"
        
        # 17. KORAD
        if 'korad' in normalized:
            # KORAD KORAD VK - нижнее, KORAD K - боковое
            if any(x in normalized for x in ['vk', 'vk']):
                print(f"[CONNECTION DEBUG] KORAD VK -> нижнее подключение")
                return "VK-правое"
            elif ' k ' in normalized:
                print(f"[CONNECTION DEBUG] KORAD K -> боковое подключение")
                return "K-боковое"
        
        # 18. HITERM
        if 'hiterm' in normalized:
            # HITERM HITerm VK - нижнее, HITERM K - боковое
            if any(x in normalized for x in ['vk', 'vk']):
                print(f"[CONNECTION DEBUG] HITERM VK -> нижнее подключение")
                return "VK-правое"
            elif ' k ' in normalized:
                print(f"[CONNECTION DEBUG] HITERM K -> боковое подключение")
                return "K-боковое"
        
        # 19. VOGEL & NOOT
        if 'vogel' in normalized or 'vogel&noot' in normalized:
            # Vogel&Noot VKN - нижнее, Vogel&Noot KN - боковое
            if 'vkn' in normalized:
                print(f"[CONNECTION DEBUG] Vogel&Noot VKN -> нижнее подключение")
                return "VK-правое"
            elif 'kn' in normalized:
                print(f"[CONNECTION DEBUG] Vogel&Noot KN -> боковое подключение")
                return "K-боковое"
        
        # 20. RADSON
        if 'radson' in normalized:
            # Radson VK - нижнее, Radson K - боковое
            if any(x in normalized for x in ['vk', 'vk']):
                print(f"[CONNECTION DEBUG] Radson VK -> нижнее подключение")
                return "VK-правое"
            elif ' k ' in normalized:
                print(f"[CONNECTION DEBUG] Radson K -> боковое подключение")
                return "K-боковое"
        
        # 21. HITACHI
        if 'hitachi' in normalized:
            # Hitachi VK - нижнее, Hitachi K - боковое
            if any(x in normalized for x in ['vk', 'vk']):
                print(f"[CONNECTION DEBUG] Hitachi VK -> нижнее подключение")
                return "VK-правое"
            elif ' k ' in normalized:
                print(f"[CONNECTION DEBUG] Hitachi K -> боковое подключение")
                return "K-боковое"
        
        # ========== ЯВНЫЕ УКАЗАНИЯ В НАЗВАНИИ ==========
        lower_keywords = [
            'ventil', 'vc', 'vk', 'valve', 'нижн', 'нижним', 'нижнее', 'нижнее подключение',
            'universal', 'vh', 'VH', 'pn', 'ov', 'vk-profil', 'cv', 'rvp', 'fv', 'vkn', 'softline'
        ]
        
        side_keywords = [
            'боков', 'боковое', 'боковой', 'боковое подключение', 'k-profil', 'k-боковое', 
            'k-профиль', 'oc', 'pb', 'rkp', 'fk', 'kn', 'planar'
        ]
        
        left_keywords = ['левое', 'левой', 'левом', ' l', '-l', '(l', 'left', 'lewo', 'vc l', 'vc_l']
        right_keywords = ['правое', 'правой', 'правом', ' r', '-r', '(r', 'right', 'prawo', 'vc r', 'vc_r']
        
        has_lower = any(keyword in normalized for keyword in lower_keywords)
        has_side = any(keyword in normalized for keyword in side_keywords)
        has_left = any(keyword in normalized for keyword in left_keywords)
        has_right = any(keyword in normalized for keyword in right_keywords)
        
        print(f"[CONNECTION DEBUG] '{name_lower}' -> lower: {has_lower}, side: {has_side}, left: {has_left}, right: {has_right}")
        
        # ОПРЕДЕЛЯЕМ ПОДКЛЮЧЕНИЕ
        if 'нижнее подключение' in normalized or 'vk-profil' in normalized:
            print(f"[CONNECTION DEBUG] Обнаружено явное указание нижнего подключения")
            type_match = re.search(r'(?:тип|type)?\s*(\d+)[\-\s]', normalized)
            if type_match:
                rad_type = type_match.group(1)
                if rad_type in ['20', '21', '22']:
                    print(f"[CONNECTION DEBUG] Симметричный тип {rad_type} - принудительно VK-правое")
                    return "VK-правое"
            if has_left:
                return "VK-левое"
            elif has_right:
                return "VK-правое"
            else:
                return "VK-правое"
        
        elif 'боковое подключение' in normalized or 'k-profil' in normalized:
            print(f"[CONNECTION DEBUG] Обнаружено явное указание бокового подключения")
            return "K-боковое"
        
        elif has_lower and not has_side:
            type_match = re.search(r'(?:тип|type)?\s*(\d+)[\-\s]', normalized)
            if type_match:
                rad_type = type_match.group(1)
                if rad_type in ['20', '21', '22']:
                    print(f"[CONNECTION DEBUG] Симметричный тип {rad_type} - принудительно VK-правое")
                    return "VK-правое"
            if has_left:
                return "VK-левое"
            elif has_right:
                return "VK-правое"
            else:
                return "VK-правое"
        
        elif has_side and not has_lower:
            return "K-боковое"
        
        elif has_lower and has_side:
            vc_count = normalized.count('vc') + normalized.count('ventil') + normalized.count('valve') + normalized.count('vk-profil') + normalized.count('cv')
            oc_count = normalized.count('oc') + normalized.count('боков') + normalized.count('k-profil')
            if vc_count > oc_count:
                type_match = re.search(r'(?:тип|type)?\s*(\d+)[\-\s]', normalized)
                if type_match:
                    rad_type = type_match.group(1)
                    if rad_type in ['20', '21', '22']:
                        print(f"[CONNECTION DEBUG] Симметричный тип {rad_type} - принудительно VK-правое")
                        return "VK-правое"
                return "VK-правое"
            else:
                return "K-боковое"
        
        else:
            print(f"[CONNECTION DEBUG] Используем подключение из паттерна: {base_connection}")
            return base_connection

    def add_pattern(self, name, connection, rad_type, height, length, art, met_name):
        # Создаём новое правило
        new_pattern = {
            "pattern": self.create_pattern_from_name(name),
            "connection": connection,
            "rad_type": rad_type,
            "height": height,
            "length": length,
            "source": "learned"
        }
        self.patterns.append(new_pattern)
        # Вызов save_pattern с 7 аргументами
        # ПЕРЕДАЁМ ВСЕ 7 АРГУМЕНТОВ
        self.save_pattern(name, connection, rad_type, height, length, art, met_name)

    def learn_pattern(self, original_name, meteor_params, meteor_art, meteor_name):
        """
        Обучает новому правилу на основе названия конкурента и выбранного аналога METEOR.
        """
        try:
            print(f"\n{'='*80}")
            print(f"[LEARNING] НАЧАЛО ОБУЧЕНИЯ")
            print(f"{'='*80}")
            print(f"[LEARNING] Оригинальное имя: '{original_name}'")
            print(f"[LEARNING] Параметры METEOR: {meteor_params}")
            print(f"[LEARNING] Артикул METEOR: {meteor_art}")
            print(f"[LEARNING] Наименование METEOR: {meteor_name}")

            # Проверяем, является ли название форматом Лидеи
            import re
            lidea_pattern = r'(л[кkуy])\s*(\d{2})[\-\s]*(\d{3,4})'
            is_lidea = bool(re.search(lidea_pattern, original_name.lower()))
            print(f"[LEARNING] Является Лидеей: {is_lidea}")
            
            # 🔥 ДЛЯ ЛИДЕИ НЕ СОЗДАЕМ ПАТТЕРН!
            if is_lidea:
                print(f"[LEARNING] ⚠️ Пропуск сохранения паттерна для Лидеи (используется встроенный парсер)")
                print(f"{'='*80}\n")
                return

            # Извлекаем параметры METEOR из словаря
            connection = meteor_params['connection']
            rad_type = meteor_params['rad_type']
            height = meteor_params['height']
            length = meteor_params['length']

            # Вызов save_pattern с правильными аргументами
            print(f"[LEARNING] Вызов save_pattern...")
            
            self.save_pattern(original_name, connection, rad_type, height, length, meteor_art, meteor_name)
            
            print(f"[LEARNING] ✅ Обучение завершено для: {original_name}")
            print(f"{'='*80}\n")
            
        except Exception as e:
            print(f"[ERROR PatternManager] Ошибка при обучении правила для '{original_name}': {e}")
            import traceback
            traceback.print_exc()
            
    def get_all_patterns(self) -> List[Dict[str, Any]]:
        """Возвращает список всех текущих правил."""
        return self.patterns

    def remove_pattern(self, index: int):
        """Удаляет правило по индексу."""
        if 0 <= index < len(self.patterns):
            removed_rule = self.patterns.pop(index)
            self.save_patterns()
            print(f"[INFO] Удалено правило: {removed_rule}")
        else:
            print(f"[WARNING] Попытка удаления несуществующего правила с индексом {index}")
            
    def update_pattern(self, index: int, new_rule: Dict[str, Any]):
        """Обновляет правило по индексу."""
        if 0 <= index < len(self.patterns):
            self.patterns[index] = new_rule
            self.save_patterns()
            print(f"[INFO] Обновлено правило с индексом {index}")
        else:
            print(f"[WARNING] Попытка обновления несуществующего правила с индексом {index}")

class DebugTools:
    def __init__(self, root, pattern_manager):
        self.root = root
        self.pattern_manager = pattern_manager
        
    def show_pattern_debug_window(self):
        """Окно отладки шаблонов"""
        debug_window = tk.Toplevel(self.root)
        debug_window.title("Отладка шаблонов")
        debug_window.geometry("1200x700")
        
        main_frame = ttk.Frame(debug_window)
        main_frame.pack(fill="both", expand=True, padx=10, pady=10)
        
        control_frame = ttk.Frame(main_frame)
        control_frame.pack(fill="x", pady=(0, 10))
        
        debug_text = scrolledtext.ScrolledText(
            main_frame,
            wrap="word",
            font=("Consolas", 9)
        )
        debug_text.pack(fill="both", expand=True)
        
        scrollbar = ttk.Scrollbar(debug_text)
        scrollbar.pack(side="right", fill="y")
        debug_text.config(yscrollcommand=scrollbar.set)
        scrollbar.config(command=debug_text.yview)
        
        ttk.Button(control_frame, text="Обновить данные", 
                  command=lambda: self.update_debug_info(debug_text)).pack(side="left", padx=5)
        ttk.Button(control_frame, text="Проверить все шаблоны", 
                  command=lambda: self.test_all_patterns(debug_text)).pack(side="left", padx=5)
        ttk.Button(control_frame, text="Экспорт в файл", 
                  command=lambda: self.export_debug_info(debug_text)).pack(side="left", padx=5)
        
        self.update_debug_info(debug_text)

    def update_debug_info(self, debug_text):
        """Обновление информации в отладочном окне"""
        debug_text.delete(1.0, tk.END)
        
        debug_text.insert(tk.END, "="*80 + "\n")
        debug_text.insert(tk.END, "ИНФОРМАЦИЯ О ФАЙЛЕ ШАБЛОНОВ\n")
        debug_text.insert(tk.END, "="*80 + "\n")
        
        patterns_file = "patterns.json"
        if os.path.exists(patterns_file):
            file_size = os.path.getsize(patterns_file)
            debug_text.insert(tk.END, f"Файл: {patterns_file}\n")
            debug_text.insert(tk.END, f"Размер: {file_size} байт\n")
            debug_text.insert(tk.END, f"Последнее изменение: {datetime.fromtimestamp(os.path.getmtime(patterns_file))}\n")
        else:
            debug_text.insert(tk.END, f"Файл {patterns_file} не существует!\n")
        
        debug_text.insert(tk.END, "\n" + "="*80 + "\n")
        debug_text.insert(tk.END, "ЗАГРУЖЕННЫЕ ШАБЛОНЫ\n")
        debug_text.insert(tk.END, "="*80 + "\n")
        
        patterns = self.pattern_manager.patterns
        debug_text.insert(tk.END, f"Всего шаблонов: {len(patterns)}\n\n")
        
        for i, pattern_data in enumerate(patterns, 1):
            debug_text.insert(tk.END, f"Шаблон #{i}:\n")
            debug_text.insert(tk.END, f"  Regex: {pattern_data.get('pattern', 'НЕТ')}\n")
            debug_text.insert(tk.END, f"  Подключение: {pattern_data.get('connection', 'НЕТ')}\n")
            debug_text.insert(tk.END, f"  Тип: {pattern_data.get('rad_type', 'НЕТ')}\n")
            debug_text.insert(tk.END, f"  Высота: {pattern_data.get('height', 'НЕТ')}\n")
            debug_text.insert(tk.END, f"  Длина: {pattern_data.get('length', 'НЕТ')}\n")
            
            try:
                re.compile(pattern_data.get('pattern', ''))
                debug_text.insert(tk.END, "  Regex: ВАЛИДНЫЙ\n")
            except re.error as e:
                debug_text.insert(tk.END, f"  Regex: ОШИБКА - {e}\n")
            
            debug_text.insert(tk.END, "-"*40 + "\n")

    def test_all_patterns(self, debug_text):
        """Тестирование всех шаблонов"""
        debug_text.insert(tk.END, "\n" + "="*80 + "\n")
        debug_text.insert(tk.END, "ТЕСТИРОВАНИЕ ШАБЛОНОВ\n")
        debug_text.insert(tk.END, "="*80 + "\n")
        debug_text.insert(tk.END, "Функция тестирования шаблонов\n")

    def export_debug_info(self, debug_text):
        """Экспорт отладочной информации в файл"""
        file_path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
            title="Сохранить отладочную информацию"
        )
        
        if file_path:
            try:
                content = debug_text.get(1.0, tk.END)
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.write(content)
                debug_text.insert(tk.END, f"\nИнформация сохранена в: {file_path}\n")
            except Exception as e:
                debug_text.insert(tk.END, f"\nОшибка сохранения: {e}\n")

class PDFParser:
    """
    УНИВЕРСАЛЬНЫЙ ВСЕЯДНЫЙ ПАРСЕР PDF С МАКСИМАЛЬНОЙ ОТЛАДКОЙ И ОПТИМИЗАЦИЕЙ
    Автоматизирует чтение, парсинг и переподбор данных из PDF в Excel
    Теперь с пропуском нерелевантных страниц для ускорения обработки
    """
    def __init__(self, progress_callback: Optional[Callable[[int, int], None]] = None):
        """
        Инициализация парсера
        :param progress_callback: Функция обратного вызова для отслеживания прогресса: callback(current_page, total_pages)
        """
        self.supported_types = {"VK-PROF", "K-PROF"}
        self.debug_mode = True  # ВКЛЮЧАЕМ ОТЛАДКУ ПО УМОЛЧАНИЮ
        self.analysis_results = {}
        self.progress_callback = progress_callback
        
        # Ключевые слова для быстрой проверки страниц (радиаторы и смежная тематика)
        self.radiator_keywords = [
            # Основные термины
            'радиатор', 'радиаторный', 'радиаторная', 'радиаторное', 'радиаторные',
            'стальной', 'панельный', 'панельная', 'панельное', 'панельные',
            'отопление', 'отопительный', 'отопительная', 'отопительное', 
            'конвектор', 'конвекторный',
            
            # Типы и серии
            'тип 11', 'тип 22', 'тип 33', 'тип 21', 'тип 23', 'тип 10', 'тип 20',
            'h33', 'h22', 'h21', 'c21', 'c22', 'h33-', 'h22-', 'h21-', 'c11',
            'compact', 'ventil', 'гигиенический', 'hygiene', 'универсал',
            
            # Бренды
            'royal', 'thermo', 'royal thermo', 'buderus', 'kermi', 'purmo', 'purmo',
            'evra', 'hiterm', 'cv', 'ftv', 'fto', 'ftk',
            
            # Подключение
            'нижним подключением', 'боковым подключением',
            'нижнее подключение', 'боковое подключение', 'нижний подключение',
            'универсальное подключение',
            
            # Размеры
            'высотой', 'длиной', 'l=', 'высота', 'длина', 'ширина', 'глубина',
            '500x800', '300x1000', '400x1200', '600x900',
            
            # Английские термины
            'radiator', 'panel', 'heater', 'steel', 'radiators', 'convector',
            'panel radiator', 'steel panel',
            
            # Для спецификаций
            'спецификация', 'ведомость', 'оборудование', 'материалы',
            'позиция', 'наименование', 'марка', 'тип',
            
            # Единицы измерения
            'шт', 'шт.', 'ед', 'ед.', 'pcs', 'pc', 'qty', 'quantity',
            'кол-во', 'количество', 'единиц',
            
            # Мощность
            'вт', 'ватт', 'watt', 'qn', 'qp', 'мощность', 'теплоотдача',
            
            # Регистры
            'рг-', 'регистр', 'регистровый',
        ]
    
    def get_pdf_page_count(self, file_path: str) -> int:
        """
        Получить количество страниц в PDF файле
        :param file_path: Путь к PDF файлу
        :return: Количество страниц
        """
        try:
            import pdfplumber
            with pdfplumber.open(file_path) as pdf:
                return len(pdf.pages)
        except Exception as e:
            self._log(f"❌ Ошибка при получении количества страниц: {e}", "ERROR")
            raise RuntimeError(f"Не удалось определить количество страниц в PDF: {e}")
            
    def _log(self, message: str, level: str = "INFO"):
        """Логирование только в консоль"""
        timestamp = datetime.now().strftime('%H:%M:%S')
        log_message = f"[{timestamp}][{level}] {message}"
        print(log_message)

    def _log_table_info(self, table: List, table_name: str):
        """Логирование информации о таблице"""
        if not table:
            self._log(f"📭 Таблица {table_name}: ПУСТАЯ", "DEBUG")
            return
        rows_count = len(table)
        cols_count = max(len(row) for row in table) if table else 0
        non_empty_cells = sum(1 for row in table for cell in row if cell and str(cell).strip())
        self._log(f"📊 Таблица {table_name}: {rows_count} строк, {cols_count} колонок, {non_empty_cells} непустых ячеек", "DEBUG")
        for i, row in enumerate(table[:2]):
            row_preview = [str(cell)[:50] + "..." if cell and len(str(cell)) > 50 else str(cell) for cell in row[:5]]
            self._log(f"   Строка {i}: {row_preview}", "DEBUG")

    # ============ НОВЫЙ МЕТОД: БЫСТРАЯ ПРОВЕРКА СТРАНИЦЫ ============
    def _should_process_page(self, page, page_num: int) -> bool:
        """
        Быстрая проверка, стоит ли обрабатывать страницу
        Возвращает True если на странице есть признаки таблиц с радиаторами
        """
        try:
            # 1. Извлекаем текст страницы
            text = page.extract_text()
            
            # 2. Если текст очень короткий (< 50 символов) - вероятно, это чертеж/схема
            if not text or len(text.strip()) < 50:
                self._log(f"📄 Страница {page_num}: ПРОПУСК (мало текста, вероятно чертеж)", "SKIP")
                return False
            
            text_lower = text.lower()
            
            # 3. Проверяем наличие ключевых слов (РАСШИРЕННЫЙ СПИСОК)
            found_keywords = []
            for keyword in self.radiator_keywords:
                if keyword in text_lower:
                    found_keywords.append(keyword)
            
            # 4. Проверяем специфические паттерны радиаторов (РАСШИРЕННЫЕ)
            radiator_patterns = [
                r'\b[HСCКK]\d{1,2}[-\s]*\d{3,4}[-\s]*\d{3,4}\b',  # H33-200-1000, C21-300-600
                r'\bPURMO\s+[CHK]\s*\d{1,2}',  # PURMO C 21, PURMO H 20
                r'\bтип\s*\d+\s*[Ll]\s*[=:]\s*\d+\s*мм',
                r'\bвысотой\s*\d+\s*мм',
                r'\bдлин[аой]\s*\d+\s*мм',
                r'\b\d{3,4}\s*[xх×]\s*\d{3,4}\s*Вт\b',  # 500x800 Вт
                r'\b[Qq][нp]\s*[=:]\s*\d+\s*Вт\b',  # Qн=2356 Вт
                r'\b(?:радиатор|конвектор)\s*[^.]{0,50}\d+\s*шт\b',  # радиатор ... 2 шт
            ]
            
            found_patterns = []
            for pattern in radiator_patterns:
                if re.search(pattern, text_lower, re.IGNORECASE):
                    found_patterns.append(pattern)
            
            # 5. Ищем столбец "Количество" или "Кол-во" (разные варианты)
            has_quantity_column = re.search(
                r'коли[ -]?чество|кол[ -]?во|ед\.|шт\.|pcs|pc|qty|единиц|штук',
                text_lower
            )
            
            # 6. Ищем спецификации/ведомости
            has_spec_header = re.search(
                r'спецификация|ведомость|оборудован[иея]|материал[ыов]|позиция|наименование',
                text_lower
            )
            
            # 7. Логируем что нашли
            if found_keywords:
                self._log(f"📄 Страница {page_num}: найдены ключевые слова: {found_keywords[:3]}...", "CHECK")
            if found_patterns:
                self._log(f"📄 Страница {page_num}: найдены паттерны радиаторов", "CHECK")
            if has_quantity_column:
                self._log(f"📄 Страница {page_num}: есть столбец количества", "CHECK")
            if has_spec_header:
                self._log(f"📄 Страница {page_num}: есть заголовок спецификации", "CHECK")
            
            # 8. Критерии для обработки страницы (БОЛЕЕ ГИБКИЕ):
            # - Есть ключевые слова ИЛИ паттерны
            # - И (столбец количества ИЛИ заголовок спецификации)
            should_process = (
                (len(found_keywords) >= 1 or len(found_patterns) >= 1) and 
                (has_quantity_column or has_spec_header)
            )
            
            # Дополнительный критерий: если есть четкие модели PURMO, обрабатываем
            if not should_process and re.search(r'PURMO\s+[CHK]\s*\d{1,2}', text_lower):
                self._log(f"📄 Страница {page_num}: найдены модели PURMO, обрабатываем", "CHECK")
                should_process = True
            
            if not should_process:
                self._log(f"📄 Страница {page_num}: ПРОПУСК (нет признаков таблиц с радиаторами)", "SKIP")
                # Быстрый анализ первых строк текста для отладки
                lines = text.split('\n')[:5]
                preview = ' | '.join([line[:50] for line in lines if line.strip()])
                if preview:
                    self._log(f"   📝 Предпросмотр: {preview[:100]}...", "DEBUG")
            
            return should_process
            
        except Exception as e:
            self._log(f"⚠️ Ошибка при проверке страницы {page_num}: {e}", "DEBUG")
            # В случае ошибки лучше обработать страницу (безопасный режим)
            return True

    # ============ ДОПОЛНЕНИЯ ДЛЯ РАДИАТОРОВ ============
    def _normalize_text(self, text: str) -> str:
        """
        Универсальный препроцессинг текста для борьбы с OCR и шумом:
        - Удаляет дублирование букв (aa → a)
        - Заменяет латиницу на кириллицу
        - Нормализует x/×/х → x
        - Убирает артикулы и мусор
        """
        if not text or not isinstance(text, str):
            return ""
        
        # 1. Удаляем повторяющиеся буквы (OCR-артефакты)
        text = re.sub(r'([а-яА-Яa-zA-Z])\1+', r'\1', text)
        
        # 2. Нормализуем латиницу в кириллицу (расширенный список)
        latin_to_cyrillic = {
            'o': 'о', 'O': 'О',
            'p': 'р', 'P': 'Р',
            'a': 'а', 'A': 'А',
            'e': 'е', 'E': 'Е',
            'x': 'х', 'X': 'Х',
            'c': 'с', 'C': 'С',
            'y': 'у', 'Y': 'У',
            'k': 'к', 'K': 'К',
            'm': 'м', 'M': 'М',
            't': 'т', 'T': 'Т',
            'b': 'в', 'B': 'В',
            'H': 'Н', 'N': 'Н',
            'f': 'ф', 'F': 'Ф',
            'i': 'и', 'I': 'И',
            'g': 'г', 'G': 'Г',
            'l': 'л', 'L': 'Л',
            'z': 'з', 'Z': 'З',
            'u': 'у', 'j': 'й', 'q': 'я', 'Q': 'Я',
            'd': 'д', 'D': 'Д',
            'r': 'р', 'R': 'Р',
            's': 'с', 'S': 'С',
            'v': 'в', 'V': 'В',
            'w': 'ш', 'W': 'Ш',
            'h': 'н', 'H': 'Н',
            'n': 'п', 'N': 'П',
        }
        
        for en, ru in latin_to_cyrillic.items():
            text = text.replace(en, ru)
        
        # 3. Нормализуем различные символы "x" к единому виду
        text = re.sub(r'[x×х]', 'x', text)
        
        # 4. Заменяем запятые в числах на точки (1,5 → 1.5)
        text = re.sub(r'(\d),(\d)', r'\1.\2', text)
        
        # 5. Убираем артикулы и мусор
        text = re.sub(r'(?:арт|артикул|code|код)\s*[.:]?\s*\S*\d+\S*', '', text, flags=re.IGNORECASE)
        
        # 6. Нормализуем пробелы и дефисы
        text = re.sub(r'\s+', ' ', text)
        text = re.sub(r'[-\s]+', '-', text)
        
        # 7. Убираем лишние символы в начале/конце
        text = text.strip('.,;:!?()[]{}"\'')
        
        return text.strip()

    def extract_radiator_name(self, text: str) -> Optional[str]:
        """Извлекает название радиатора с использованием SpecNormalizer"""
        if not text or not isinstance(text, str):
            return None
        
        normalizer = SpecNormalizer(debug=False)
        parsed = normalizer.normalize_and_extract(text)
        if parsed.recognized:
            # Формируем читаемое название из параметров
            return f"{parsed.connection} {parsed.rad_type} {parsed.height}×{parsed.length}"
        return None

    def extract_quantity_from_row(self, row: pd.Series) -> int:
        """Извлекает количество из всей строки DataFrame (более всеядно)"""
        quantity = 0
        
        for cell in row:
            if pd.notna(cell):
                str_cell = str(cell).strip()
                
                # Убираем лишние пробелы и нормализуем
                str_cell = re.sub(r'\s+', ' ', str_cell)
                
                # 1. Прямое число (123)
                if re.match(r'^\d+$', str_cell):
                    return int(str_cell)
                
                # 2. Число с единицами измерения (2 шт, 4ед., 10 шт.)
                qty_patterns = [
                    r'^(\d+)\s*шт\.?$',          # "2 шт", "4шт."
                    r'^(\d+)\s*ед\.?$',          # "2 ед", "4ед."
                    r'^(\d+)\s*pcs?\.?$',        # "2 pcs", "4pc"
                    r'^qty\s*[=:\s]*(\d+)',      # "qty=2", "qty: 4"
                    r'^кол-?во\s*[=:\s]*(\d+)',  # "кол-во=2", "количество: 4"
                    r'^(\d+)\s*$',               # Просто число с пробелами вокруг
                ]
                
                for pattern in qty_patterns:
                    match = re.search(pattern, str_cell, re.IGNORECASE)
                    if match:
                        try:
                            return int(match.group(1))
                        except:
                            continue
                
                # 3. Ищем число в составе строки (если нет других вариантов)
                # Но только если строка короткая и явно содержит количество
                if len(str_cell) < 30:
                    numbers = re.findall(r'\b(\d+)\b', str_cell)
                    if numbers:
                        # Предпочитаем последнее число (часто количество в конце)
                        return int(numbers[-1])
        
        return quantity

    def extract_radiators_from_dataframe(self, df: pd.DataFrame) -> List[Dict[str, Any]]:
        """Преобразует DataFrame в список радиаторов"""
        results = []
        for idx, row in df.iterrows():
            full_row_text = ' '.join(str(cell) for cell in row if pd.notna(cell) and str(cell).strip())
            if not full_row_text.strip():
                continue

            context_ok = any(kw in full_row_text.lower() for kw in [
                'радиатор', 'панельный', 'buderus', 'royal', 'thermo', 'evra', 'k-prof', 'vk-prof', 'cv', 'hiterm',
                'pupmo', 'стальной', 'отопление', 'тип 11', 'тип 22', 'тип 33',
                'compact', 'ventil', 'нижним подключением', 'боковым подключением'
            ])
            if not context_ok:
                continue

            radiator_name = self.extract_radiator_name(full_row_text)
            if not radiator_name:
                continue

            quantity = self.extract_quantity_from_row(row)
            if quantity == 0:
                continue

            source_page = row.get('_source_page', 'unknown')
            results.append({
                'name': radiator_name,
                'quantity': quantity,
                'source_page': source_page,
                'original_row': full_row_text[:200]
            })

        # Объединяем дубли по (name, source_page)
        unique_results = {}
        for item in results:
            key = (item['name'], item['source_page'])
            if key in unique_results:
                unique_results[key]['quantity'] += item['quantity']
            else:
                unique_results[key] = item

        return list(unique_results.values())

    # ============ ОСНОВНОЙ МЕТОД ПАРСИНГА (ОПТИМИЗИРОВАННЫЙ) С ПОДДЕРЖКОЙ ВЫБОРА СТРАНИЦ ============
    def parse_to_dataframe(self, file_path: str, 
                        start_page: int = 1, 
                        end_page: Optional[int] = None,
                        max_pages: Optional[int] = None,
                        pages: Optional[List[int]] = None) -> pd.DataFrame:
        """
        ГЛАВНЫЙ МЕТОД - парсит ЛЮБОЙ PDF в DataFrame с оптимизацией скорости
        Пропускает страницы без признаков таблиц с радиаторами
        Поддерживает выбор конкретных страниц через параметр pages
        
        :param file_path: Путь к PDF файлу
        :param start_page: Номер первой страницы для обработки (начиная с 1) - используется если pages=None
        :param end_page: Номер последней страницы для обработки (None = до конца) - используется если pages=None
        :param max_pages: Максимальное количество страниц для обработки - используется если pages=None
        :param pages: Список конкретных страниц для обработки (номера с 1). Если задан, игнорирует start_page/end_page/max_pages
        :return: DataFrame с результатами парсинга
        """
        try:
            import pdfplumber
        except ImportError:
            raise RuntimeError("❌ БИБЛИОТЕКА PDFPLUMBER НЕ УСТАНОВЛЕНА! Выполните: pip install pdfplumber")
        
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"❌ ФАЙЛ НЕ НАЙДЕН: {file_path}")
        
        self._log("🚀" * 50)
        self._log(f"🚀 ЗАПУСК ОПТИМИЗИРОВАННОГО ПАРСИНГА PDF: {os.path.basename(file_path)}")
        
        # Определяем режим работы
        if pages is not None:
            self._log(f"📄 РЕЖИМ: обработка выбранных страниц")
            self._log(f"📄 Выбранные страницы: {sorted(pages)}")
        else:
            self._log(f"📄 РЕЖИМ: обработка диапазона страниц")
            if start_page != 1:
                self._log(f"📄 НАЧАЛЬНАЯ СТРАНИЦА: {start_page}")
            if end_page:
                self._log(f"📄 КОНЕЧНАЯ СТРАНИЦА: {end_page}")
            if max_pages:
                self._log(f"⚡ ОГРАНИЧЕНИЕ: не более {max_pages} страниц")
        
        self._log(f"📁 Полный путь: {file_path}")
        self._log(f"📏 Размер файла: {os.path.getsize(file_path) / 1024 / 1024:.2f} MB")
        self._log("🚀" * 50)
        
        try:
            all_tables = []
            total_pages_processed = 0
            total_pages_skipped = 0
            
            with pdfplumber.open(file_path) as pdf:
                total_pages_in_pdf = len(pdf.pages)
                self._log(f"📄 ОБНАРУЖЕНО СТРАНИЦ В PDF: {total_pages_in_pdf}")
                
                # Подготавливаем список страниц для обработки
                pages_to_process = []
                
                if pages is not None:
                    # Режим: обработка конкретных выбранных страниц
                    # Проверяем корректность номеров страниц
                    valid_pages = []
                    for page_num in pages:
                        if 1 <= page_num <= total_pages_in_pdf:
                            valid_pages.append(page_num)
                        else:
                            self._log(f"⚠️  Страница {page_num} пропущена (вне диапазона 1-{total_pages_in_pdf})", "WARNING")
                    
                    if not valid_pages:
                        raise ValueError(f"Нет корректных страниц для обработки. Диапазон страниц: 1-{total_pages_in_pdf}")
                    
                    pages_to_process = sorted(set(valid_pages))  # Убираем дубликаты и сортируем
                    self._log(f"📄 Будет обработано страниц: {len(pages_to_process)} из {len(pages)} запрошенных")
                    
                    # Обновляем для отображения в логировании
                    start_page = min(pages_to_process)
                    end_page = max(pages_to_process)
                    
                else:
                    # Режим: обработка диапазона страниц (старая логика)
                    if start_page < 1:
                        start_page = 1
                        self._log(f"⚠️  start_page исправлен на 1 (минимальное значение)")
                    
                    if end_page is None:
                        end_page = total_pages_in_pdf
                        self._log(f"📄 Конечная страница не указана, берём до конца: {end_page}")
                    elif end_page > total_pages_in_pdf:
                        end_page = total_pages_in_pdf
                        self._log(f"⚠️  end_page исправлен на {total_pages_in_pdf} (максимум в файле)")
                    
                    # Проверяем валидность диапазона
                    if start_page > end_page:
                        self._log(f"❌ ОШИБКА: start_page ({start_page}) > end_page ({end_page})")
                        raise ValueError(f"Некорректный диапазон страниц: {start_page}-{end_page}")
                    
                    # Применяем ограничение max_pages
                    pages_in_range = end_page - start_page + 1
                    if max_pages and max_pages > 0 and pages_in_range > max_pages:
                        original_end = end_page
                        end_page = start_page + max_pages - 1
                        if end_page > total_pages_in_pdf:
                            end_page = total_pages_in_pdf
                        self._log(f"⚡ ОГРАНИЧЕНИЕ max_pages: сокращаем диапазон с {start_page}-{original_end} до {start_page}-{end_page}")
                    
                    # Создаем список всех страниц в диапазоне
                    pages_to_process = list(range(start_page, end_page + 1))
                
                self._log(f"📄 ФИНАЛЬНЫЙ СПИСОК СТРАНИЦ ДЛЯ ОБРАБОТКИ: {pages_to_process[:10]}{'...' if len(pages_to_process) > 10 else ''}")
                self._log(f"📄 ВСЕГО ДЛЯ ОБРАБОТКИ: {len(pages_to_process)} стр.")
                
                # Быстрый анализ структуры только первых страниц
                analysis_pages = min(3, len(pages_to_process))
                for i in range(analysis_pages):
                    page_idx = pages_to_process[i] - 1
                    if page_idx < len(pdf.pages):
                        page = pdf.pages[page_idx]
                        text_preview = page.extract_text()[:100] if page.extract_text() else "Нет текста"
                        self._log(f"🔍 Превью стр. {pages_to_process[i]}: {text_preview}...")
                
                # Обрабатываем только выбранные страницы
                for idx, page_num in enumerate(pages_to_process):
                    page_idx = page_num - 1
                    page = pdf.pages[page_idx]
                    
                    # 🔥 ВЫЗЫВАЕМ ОБРАТНЫЙ ВЫЗОВ ПРОГРЕССА (если задан)
                    if self.progress_callback:
                        # Прогресс относительно общего количества обрабатываемых страниц
                        current_in_range = idx + 1
                        total_in_range = len(pages_to_process)
                        self.progress_callback(current_in_range, total_in_range)
                    
                    # 🔥 БЫСТРАЯ ПРОВЕРКА: СТОИТ ЛИ ОБРАБАТЫВАТЬ ЭТУ СТРАНИЦУ?
                    if not self._should_process_page(page, page_num):
                        total_pages_skipped += 1
                        continue
                    
                    self._log(f"\n📖 {'='*60}")
                    self._log(f"📖 ОБРАБОТКА СТРАНИЦЫ {page_num} (в PDF: стр. {page_num}/{total_pages_in_pdf})")
                    self._log(f"📖 Прогресс: {idx + 1}/{len(pages_to_process)}")
                    self._log(f"📖 {'='*60}")
                    
                    page_tables = self._extract_tables_universal(page, page_num)
                    if page_tables:
                        all_tables.extend(page_tables)
                        total_pages_processed += 1
                    
                    # Анализ текста только если есть таблицы
                    if page_tables:
                        self._extract_and_analyze_text(page, page_num)
            
            # Сводка по обработке
            self._log(f"\n📊 {'='*60}")
            self._log(f"📊 СВОДКА ПО ПАРСИНГУ:")
            self._log(f"📊 Всего страниц в PDF: {total_pages_in_pdf}")
            
            if pages is not None:
                self._log(f"📊 Запрошенные страницы: {len(pages)} шт.")
                self._log(f"📊 Валидные страницы: {len(pages_to_process)} шт.")
            else:
                self._log(f"📊 Запрошенный диапазон: {start_page}-{end_page}")
            
            self._log(f"📊 Обработано страниц: {total_pages_processed}")
            self._log(f"📊 Пропущено страниц: {total_pages_skipped}")
            self._log(f"📊 Найдено таблиц: {len(all_tables)}")
            
            if pages_to_process and (min(pages_to_process) > 1 or max(pages_to_process) < total_pages_in_pdf):
                self._log(f"📊 Парсинг выполнен не полностью: обработано {len(pages_to_process)} из {total_pages_in_pdf} страниц")
            
            if max_pages and len(pages_to_process) >= max_pages:
                self._log(f"📊 Достигнуто ограничение max_pages: {max_pages}")
                
            self._log(f"📊 Экономия времени: {(total_pages_skipped/len(pages_to_process))*100:.1f}% страниц пропущено")
            self._log(f"📊 {'='*60}")
            
            if all_tables:
                # Выбираем только лучшие таблицы (без дублирования страниц)
                best_tables = []
                pages_processed = set()
                for table in all_tables:
                    page = table['_source_page'].iloc[0] if '_source_page' in table.columns else 0
                    if page not in pages_processed:
                        best_tables.append(table)
                        pages_processed.add(page)
                
                self._log(f"📊 Выбрано {len(best_tables)} лучших таблиц из {len(all_tables)}")
                result_df = self._merge_all_tables(best_tables)
            else:
                result_df = pd.DataFrame()
            
            result_df = self._replace_na_values(result_df)
            self._analyze_final_result(result_df, file_path)
            
            if not result_df.empty:
                self._log(f"✅ УСПЕХ! СОЗДАН DATAFRAME: {result_df.shape}")
                # Извлекаем радиаторы из результата
                radiators = self.extract_radiators_from_dataframe(result_df)
                self._log(f"✅ Извлечено {len(radiators)} позиций радиаторов")
                # Показываем примеры найденных радиаторов
                if radiators:
                    self._log("📋 Примеры найденных радиаторов:")
                    for i, rad in enumerate(radiators[:5]):
                        self._log(f"   {i+1}. {rad['name']} - {rad['quantity']} шт. (стр. {rad['source_page']})")
            else:
                self._log("⚠️ ВНИМАНИЕ: В PDF НЕ НАЙДЕНО ТАБЛИЧНЫХ ДАННЫХ")
            
            return result_df
            
        except Exception as e:
            error_msg = f"❌ КРИТИЧЕСКАЯ ОШИБКА ПАРСИНГА {file_path}:\n{str(e)}\n{traceback.format_exc()}"
            self._log(error_msg, "ERROR")
            raise RuntimeError(error_msg)

    # ============ ВСПОМОГАТЕЛЬНЫЕ МЕТОДЫ ============
    def parse_to_dataframe_with_pages(self, file_path: str, pages: List[int]) -> pd.DataFrame:
        """
        Упрощенный метод для парсинга только указанных страниц
        :param file_path: Путь к PDF файлу
        :param pages: Список страниц для обработки (номера с 1)
        :return: DataFrame с результатами парсинга
        """
        return self.parse_to_dataframe(file_path, pages=pages)
    
    def _analyze_pdf_structure_quick(self, pdf, max_pages: int = 3):
        """Быстрый анализ структуры PDF (только первые страницы)"""
        self._log(f"\n🔍 БЫСТРЫЙ АНАЛИЗ СТРУКТУРЫ PDF (первые {max_pages} страниц):")
        try:
            metadata = pdf.metadata
            if metadata:
                self._log(f"📋 Тип PDF: {metadata.get('Producer', 'Неизвестно')}")
            
            for i in range(min(max_pages, len(pdf.pages))):
                page = pdf.pages[i]
                text = page.extract_text()[:200] if page.extract_text() else "Нет текста"
                self._log(f"📄 Страница {i+1}: {page.width:.1f}x{page.height:.1f}, текст: {text[:100]}...")
                
        except Exception as e:
            self._log(f"⚠️ Ошибка быстрого анализа PDF: {e}", "DEBUG")

    # ============ СТАНДАРТНЫЕ МЕТОДЫ (БЕЗ ИЗМЕНЕНИЙ) ============
    def _analyze_pdf_structure(self, pdf):
        self._log("\n🔍 АНАЛИЗ СТРУКТУРЫ PDF:")
        try:
            metadata = pdf.metadata
            if metadata:
                self._log(f"📋 Метаданные PDF: {json.dumps(metadata, indent=2, default=str)}")
            for i in range(min(3, len(pdf.pages))):
                page = pdf.pages[i]
                self._log(f"📄 Страница {i+1}: {page.width:.1f}x{page.height:.1f}, слов: {len(page.extract_words())}")
        except Exception as e:
            self._log(f"⚠️ Ошибка анализа структуры PDF: {e}", "DEBUG")

    def _extract_tables_universal(self, page, page_num: int) -> List[pd.DataFrame]:
        tables_df = []
        strategies = [
            {"name": "СТРАТЕГИЯ ПО УМОЛЧАНИЮ", "params": {}},
            {"name": "ЛИНИИ+ЛИНИИ", "params": {"vertical_strategy": "lines", "horizontal_strategy": "lines"}},
            {"name": "ТЕКСТ+ТЕКСТ", "params": {"vertical_strategy": "text", "horizontal_strategy": "text"}},
            {"name": "ЛИНИИ+ТЕКСТ", "params": {"vertical_strategy": "lines", "horizontal_strategy": "text"}},
            {"name": "ТЕКСТ+ЛИНИИ", "params": {"vertical_strategy": "text", "horizontal_strategy": "lines"}},
            {"name": "СНИППЕТЫ", "params": {"snap_tolerance": 5, "join_tolerance": 5}},
        ]
        for strategy in strategies:
            strategy_name = strategy["name"]
            strategy_params = strategy["params"]
            self._log(f"\n🎯 ИСПОЛЬЗУЮ СТРАТЕГИЮ: {strategy_name}")
            self._log(f"⚙️  Параметры: {strategy_params}")
            try:
                tables = page.extract_tables(strategy_params)
                if tables:
                    self._log(f"✅ Найдено таблиц: {len(tables)}")
                    for table_idx, table in enumerate(tables):
                        table_name = f"Страница_{page_num}_{strategy_name}_Таблица_{table_idx+1}"
                        self._log_table_info(table, table_name)
                        if table and self._is_valid_table(table):
                            df = self._table_to_dataframe(table, page_num, strategy_name, table_idx)
                            if not df.empty:
                                # === ФИЛЬТРАЦИЯ МУСОРНЫХ ТАБЛИЦ ===
                                if df.shape[0] < 2 or df.shape[1] < 2:
                                    self._log(f"❌ Пропущена таблица: слишком мелкая ({df.shape})", "DEBUG")
                                    continue
                                text_flat = ' '.join(df.astype(str).values.flatten())
                                radiator_keywords = (
                                    r'радиатор|стальной|панельный|отопительн|'
                                    r'radiator|heater|panel\s+heater|convector|'
                                    r'шт|шт\.|ед|ед\.|pcs|pc|pieces|qty|quantity|q-?ty|кол-?во|количество|'
                                    r'U\d{2}-\d{3,4}-\d{3,4}|C\d{2}-\d{3,4}-\d{3,4}|'
                                    r'[VK]\d{2}|VK-\d{2}|K-\d{2}|type\s*\d+|тип\s*\d+|'
                                    r'compact|classic|ventil|prado|purmo|kermi|royal|ftv|fto|ftk|'
                                    r'нижн(?:ее|ий)\s+подключ|боков\w+\s+подключ|universal'
                                )
                                if not re.search(radiator_keywords, text_flat, re.IGNORECASE):
                                    self._log(f"❌ Пропущена таблица: нет признаков радиаторов", "DEBUG")
                                    continue
                                # === КОНЕЦ ФИЛЬТРАЦИИ ===
                                tables_df.append(df)
                                self._log(f"✅ Таблица добавлена в результаты", "SUCCESS")
                            else:
                                self._log(f"⚠️ Таблица отфильтрована (пустая после очистки)", "WARNING")
                        else:
                            self._log(f"❌ Таблица невалидна", "DEBUG")
                else:
                    self._log(f"❌ Таблиц не найдено", "DEBUG")
            except Exception as e:
                self._log(f"❌ Ошибка стратегии {strategy_name}: {e}", "ERROR")
                continue
        self._log(f"📊 ИТОГО со страницы {page_num}: {len(tables_df)} валидных таблиц")
        return tables_df    

    def _is_valid_table(self, table: List) -> bool:
        if not table or len(table) == 0:
            return False
        total_cells = sum(len(row) for row in table)
        non_empty_cells = sum(1 for row in table for cell in row if cell and str(cell).strip())
        fill_ratio = non_empty_cells / total_cells if total_cells > 0 else 0
        is_valid = (non_empty_cells >= 2 and fill_ratio > 0.1 and len(table) >= 1)
        self._log(f"🔍 Анализ таблицы: {len(table)} строк, {total_cells} ячеек, {non_empty_cells} заполненных ({fill_ratio:.1%})", "DEBUG")
        self._log(f"🔍 Таблица валидна: {is_valid}", "DEBUG")
        return is_valid

    def _table_to_dataframe(self, table: List, page_num: int, strategy_name: str, table_idx: int) -> pd.DataFrame:
        try:
            self._log(f"🔄 Конвертация таблицы в DataFrame...", "DEBUG")
            
            # --- ОБЪЕДИНЕНИЕ МНОГОСТРОЧНЫХ ЯЧЕЕК ---
            merged_rows = []
            i = 0
            while i < len(table):
                current_row = [str(cell).strip() if pd.notna(cell) and cell is not None else "" for cell in table[i]]
                
                # Проверяем, является ли строка "продолжением" (не содержит ключевых слов радиатора)
                def is_continuation(row_text: str) -> bool:
                    text_lower = row_text.lower()
                    # Если строка содержит параметры типа K-Profil, /500/, цифры с '/', — это продолжение
                    if re.search(r'(k-profil|vk-profil|/\d{3,4}/|\d{1,2}/\d{3,4}/\d{3,4})', text_lower):
                        return True
                    # Если строка короткая и состоит из букв/цифр/дефисов/слешей — тоже продолжение
                    if len(text_lower) < 50 and re.fullmatch(r'[\w\s\-/]+', text_lower):
                        return True
                    return False

                # Проверяем, является ли предыдущая строка "началом названия"
                def is_radiator_start(row_text: str) -> bool:
                    text_lower = row_text.lower()
                    radiator_keywords = ['радиатор', 'radiator', 'meteor', 'classic', 'compact', 'k-profil', 'vk-profil']
                    return any(kw in text_lower for kw in radiator_keywords)

                # Попытка объединить с последующей строкой
                if i + 1 < len(table):
                    next_row = [str(cell).strip() if pd.notna(cell) and cell is not None else "" for cell in table[i + 1]]
                    current_full = " ".join(current_row).strip()
                    next_full = " ".join(next_row).strip()

                    # Условие для склейки:
                    # Текущая строка — начало радиатора, следующая — продолжение И не содержит количества/цены
                    if (current_full and is_radiator_start(current_full)) and \
                    (next_full and is_continuation(next_full)) and \
                    not re.search(r'(шт|ед|qty|кол-во|цена|price|сумма|\d+\s*шт)', next_full.lower()):
                        
                        # Объединяем по столбцам
                        merged_row = []
                        max_cols = max(len(current_row), len(next_row))
                        for j in range(max_cols):
                            val1 = current_row[j] if j < len(current_row) else ""
                            val2 = next_row[j] if j < len(next_row) else ""
                            if val1 and val2:
                                merged_row.append(f"{val1} {val2}")
                            else:
                                merged_row.append(val1 or val2)
                        merged_rows.append(merged_row)
                        i += 2  # пропускаем следующую строку
                        continue
                
                merged_rows.append(current_row)
                i += 1

            # Создаём DataFrame
            df = pd.DataFrame(merged_rows)
            original_shape = df.shape
            self._log(f"📊 Исходный DataFrame после объединения: {original_shape}", "DEBUG")
            df = self._clean_table_dataframe(df)
            if df.empty:
                self._log(f"❌ DataFrame пуст после очистки", "DEBUG")
                return pd.DataFrame()
            df['_source_page'] = page_num
            df['_source_strategy'] = strategy_name
            df['_source_table_index'] = table_idx
            df['_row_index_original'] = range(len(df))
            self._log(f"✅ Успешная конвертация: {original_shape} -> {df.shape}", "SUCCESS")
            return df
        except Exception as e:
            self._log(f"❌ Ошибка конвертации таблицы: {e}", "ERROR")
            return pd.DataFrame()

    # ============ НОВЫЙ МЕТОД: ПАРСИНГ С ВЫБОРОМ СТРАНИЦ ============
    def parse_to_dataframe_with_range(self, file_path: str, 
                                      start_page: int = 1, 
                                      end_page: Optional[int] = None,
                                      max_pages: Optional[int] = None) -> pd.DataFrame:
        """
        Парсит PDF в DataFrame с возможностью выбора диапазона страниц
        
        :param file_path: Путь к PDF файлу
        :param start_page: Номер первой страницы для обработки (начиная с 1)
        :param end_page: Номер последней страницы для обработки (None = до конца)
        :param max_pages: Максимальное количество страниц для обработки
        :return: DataFrame с результатами парсинга
        """
        try:
            import pdfplumber
        except ImportError:
            raise RuntimeError("❌ БИБЛИОТЕКА PDFPLUMBER НЕ УСТАНОВЛЕНА! Выполните: pip install pdfplumber")
        
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"❌ ФАЙЛ НЕ НАЙДЕН: {file_path}")
        
        self._log("🚀" * 50)
        self._log(f"🚀 ЗАПУСК ПАРСИНГА С ВЫБОРОМ СТРАНИЦ: {os.path.basename(file_path)}")
        self._log(f"📁 Полный путь: {file_path}")
        
        try:
            all_tables = []
            total_pages_processed = 0
            total_pages_skipped = 0
            
            with pdfplumber.open(file_path) as pdf:
                total_pages = len(pdf.pages)
                self._log(f"📄 ОБНАРУЖЕНО СТРАНИЦ В PDF: {total_pages}")
                
                # Корректируем диапазон страниц
                if start_page < 1:
                    start_page = 1
                    self._log(f"⚠️  start_page исправлен на 1 (минимальное значение)")
                
                if end_page is None:
                    end_page = total_pages
                elif end_page > total_pages:
                    end_page = total_pages
                    self._log(f"⚠️  end_page исправлен на {total_pages} (максимум в файле)")
                
                self._log(f"📄 ДИАПАЗОН ОБРАБОТКИ: страницы с {start_page} по {end_page}")
                
                # Применяем ограничение max_pages
                pages_in_range = end_page - start_page + 1
                if max_pages and max_pages > 0 and pages_in_range > max_pages:
                    end_page = start_page + max_pages - 1
                    self._log(f"⚡ ОГРАНИЧЕНИЕ max_pages: обработаем страницы с {start_page} по {end_page}")
                
                for page_num in range(start_page, end_page + 1):
                    page = pdf.pages[page_num - 1]
                    
                    # 🔥 ВЫЗЫВАЕМ ОБРАТНЫЙ ВЫЗОВ ПРОГРЕССА (если задан)
                    if self.progress_callback:
                        self.progress_callback(page_num - start_page + 1, end_page - start_page + 1)
                    
                    # 🔥 БЫСТРАЯ ПРОВЕРКА: СТОИТ ЛИ ОБРАБАТЫВАТЬ ЭТУ СТРАНИЦУ?
                    if not self._should_process_page(page, page_num):
                        total_pages_skipped += 1
                        continue
                    
                    self._log(f"\n📖 {'='*60}")
                    self._log(f"📖 ОБРАБОТКА СТРАНИЦЫ {page_num}/{end_page} (всего в PDF: {total_pages})")
                    self._log(f"📖 {'='*60}")
                    
                    page_tables = self._extract_tables_universal(page, page_num)
                    if page_tables:
                        all_tables.extend(page_tables)
                        total_pages_processed += 1
                    
                    # Анализ текста только если есть таблицы
                    if page_tables:
                        self._extract_and_analyze_text(page, page_num)
            
            # Сводка по обработке
            self._log(f"\n📊 {'='*60}")
            self._log(f"📊 СВОДКА ПО ПАРСИНГУ С ВЫБОРОМ СТРАНИЦ:")
            self._log(f"📊 Всего страниц в PDF: {total_pages}")
            self._log(f"📊 Запрошенный диапазон: {start_page}-{end_page}")
            self._log(f"📊 Обработано страниц: {total_pages_processed}")
            self._log(f"📊 Пропущено страниц: {total_pages_skipped}")
            self._log(f"📊 Найдено таблиц: {len(all_tables)}")
            self._log(f"📊 {'='*60}")
            
            if all_tables:
                # Выбираем только лучшие таблицы (без дублирования страниц)
                best_tables = []
                pages_processed = set()
                for table in all_tables:
                    page = table['_source_page'].iloc[0] if '_source_page' in table.columns else 0
                    if page not in pages_processed:
                        best_tables.append(table)
                        pages_processed.add(page)
                
                self._log(f"📊 Выбрано {len(best_tables)} лучших таблиц из {len(all_tables)}")
                result_df = self._merge_all_tables(best_tables)
            else:
                result_df = pd.DataFrame()
            
            result_df = self._replace_na_values(result_df)
            self._analyze_final_result(result_df, file_path)
            
            if not result_df.empty:
                self._log(f"✅ УСПЕХ! СОЗДАН DATAFRAME: {result_df.shape}")
                # Извлекаем радиаторы из результата
                radiators = self.extract_radiators_from_dataframe(result_df)
                self._log(f"✅ Извлечено {len(radiators)} позиций радиаторов")
                # Показываем примеры найденных радиаторов
                if radiators:
                    self._log("📋 Примеры найденных радиаторов:")
                    for i, rad in enumerate(radiators[:5]):
                        self._log(f"   {i+1}. {rad['name']} - {rad['quantity']} шт. (стр. {rad['source_page']})")
            else:
                self._log("⚠️ ВНИМАНИЕ: В PDF НЕ НАЙДЕНО ТАБЛИЧНЫХ ДАННЫХ")
            
            return result_df
            
        except Exception as e:
            error_msg = f"❌ КРИТИЧЕСКАЯ ОШИБКА ПАРСИНГА {file_path}:\n{str(e)}\n{traceback.format_exc()}"
            self._log(error_msg, "ERROR")
            raise RuntimeError(error_msg)

    def _clean_table_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        original_shape = df.shape
        self._log(f"🧹 Начало очистки DataFrame: {original_shape}", "DEBUG")
        df = df.astype(str)
        df = df.apply(lambda x: x.str.strip())
        df = df.replace({
            '': '', 'nan': '', 'None': '', '<NA>': '', 'NaT': '',
            'NULL': '', 'null': '', 'NaN': '', 'N/A': '', 'n/a': ''
        })
        mask_rows = df.astype(str).apply(lambda x: x.str.strip() != '').any(axis=1)
        df = df[mask_rows]
        mask_cols = df.astype(str).apply(lambda x: x.str.strip() != '').any(axis=0)
        df = df.loc[:, mask_cols]
        if not df.empty:
            df = df.reset_index(drop=True)
            new_columns = [f"Col_{i}" for i in range(len(df.columns))]
            df.columns = new_columns
        self._log(f"✅ Очистка завершена: {original_shape} -> {df.shape}", "SUCCESS")
        return df

    def _extract_and_analyze_text(self, page, page_num: int):
        try:
            text = page.extract_text()
            if text:
                lines = text.split('\n')
                self._log(f"📝 Текст страницы {page_num}: {len(lines)} строк")
                keywords = ['радиатор', 'радиаторный', 'K-PROF', 'VK-PROF', 'Buderus', 'тепло', 'отопление']
                found_keywords = []
                for line in lines[:10]:
                    for keyword in keywords:
                        if keyword.lower() in line.lower():
                            found_keywords.append(keyword)
                if found_keywords:
                    self._log(f"🔑 Найдены ключевые слова: {list(set(found_keywords))}", "SUCCESS")
                for i, line in enumerate(lines[:3]):
                    if line.strip():
                        self._log(f"   📄 Строка {i+1}: {line[:100]}...", "DEBUG")
        except Exception as e:
            self._log(f"⚠️ Ошибка анализа текста: {e}", "DEBUG")

    def _merge_all_tables(self, all_tables: List[pd.DataFrame]) -> pd.DataFrame:
        if not all_tables:
            return pd.DataFrame()
        if len(all_tables) == 1:
            return all_tables[0]
        self._log(f"\n🔗 ОБЪЕДИНЕНИЕ {len(all_tables)} ТАБЛИЦ...")
        try:
            result = pd.concat(all_tables, ignore_index=True, sort=False)
            self._log(f"✅ Простое объединение успешно: {result.shape}", "SUCCESS")
            result = self._final_cleanup(result)
            return result
        except Exception as e:
            self._log(f"❌ Ошибка объединения: {e}", "ERROR")
            try:
                result = all_tables[0]
                for i, table in enumerate(all_tables[1:], 1):
                    try:
                        result = pd.concat([result, table], ignore_index=True)
                        self._log(f"✅ Успешно объединена таблица {i+1}", "DEBUG")
                    except Exception as e2:
                        self._log(f"❌ Ошибка объединения таблицы {i+1}: {e2}", "DEBUG")
                        continue
                return result
            except:
                return all_tables[0] if all_tables else pd.DataFrame()

    def _final_cleanup(self, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        original_shape = df.shape
        mask = df.astype(str).apply(lambda x: x.str.strip() != '').any(axis=1)
        df = df[mask]
        mask_cols = df.astype(str).apply(lambda x: x.str.strip() != '').any(axis=0)
        df = df.loc[:, mask_cols]
        df = df.reset_index(drop=True)
        self._log(f"✅ Финальная очистка завершена: {original_shape} -> {df.shape}", "SUCCESS")
        return df

    def _replace_na_values(self, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        self._log(f"\n🛡️  ЗАЩИТА ОТ PD.NA В DATAFRAME: {df.shape}")
        df = df.fillna('')
        na_patterns = ['nan', 'None', 'NoneType', '<NA>', 'NaT', 'NULL', 'null', 'NaN', 'N/A', 'n/a']
        for pattern in na_patterns:
            count = (df == pattern).sum().sum()
            if count > 0:
                self._log(f"   🔄 Заменяю '{pattern}': {count} значений")
        df = df.replace(na_patterns, '')
        for col in df.columns:
            df[col] = df[col].astype(str).str.strip()
        self._log(f"✅ Защита от pd.NA применена успешно", "SUCCESS")
        return df

    def _analyze_final_result(self, df: pd.DataFrame, file_path: str):
        self._log(f"\n📊 {'='*60}")
        self._log(f"📊 ДЕТАЛЬНЫЙ АНАЛИЗ ФИНАЛЬНОГО РЕЗУЛЬТАТА")
        self._log(f"📊 {'='*60}")
        if df.empty:
            self._log("❌ DataFrame пуст - анализ невозможен")
            return
        self._log(f"📏 РАЗМЕР: {df.shape}")
        self._log(f"🔢 Строк: {len(df)}, Колонок: {len(df.columns)}")
        for col in df.columns:
            non_empty = (df[col].str.strip() != '').sum()
            unique_count = df[col].nunique()
            sample_values = df[col].head(3).tolist()
            self._log(f"   {col}: {non_empty}/{len(df)} заполнено, {unique_count} уникальных")
            self._log(f"     Примеры: {sample_values}")
        radiator_keywords = ['K-PROF', 'VK-PROF', 'радиатор', 'Buderus', 'радиаторный']
        for keyword in radiator_keywords:
            count = df.astype(str).apply(lambda x: x.str.contains(keyword, case=False, na=False)).sum().sum()
            if count > 0:
                self._log(f"   ✅ '{keyword}': найдено {count} упоминаний", "SUCCESS")
            else:
                self._log(f"   ❌ '{keyword}': не найдено", "DEBUG")
        if '_source_page' in df.columns:
            pages_used = df['_source_page'].nunique()
            self._log(f"📄 ИСПОЛЬЗОВАНО СТРАНИЦ: {pages_used}")
        self.analysis_results[file_path] = {
            'shape': df.shape,
            'columns': list(df.columns),
            'total_rows': len(df),
            'non_empty_rows': (df.astype(str).apply(lambda x: x.str.strip() != '')).any(axis=1).sum(),
            'timestamp': datetime.now().isoformat()
        }

    def auto_detect_column_mapping(self, df: pd.DataFrame) -> Dict[str, str]:
        self._log(f"\n🔍 АВТОМАТИЧЕСКОЕ ОПРЕДЕЛЕНИЕ КОЛОНОК:")
        mapping = {}
        column_patterns = {
            'наименование': ['наименование', 'name', 'описание', 'description', 'характеристика'],
            'тип': ['тип', 'марка', 'type', 'model'],
            'код': ['код', 'артикул', 'code', 'article'],
            'количество': ['количество', 'кол-во', 'count', 'quantity'],
            'единица': ['единица', 'ед', 'unit'],
            'масса': ['масса', 'weight', 'вес']
        }
        for col in df.columns:
            col_lower = str(col).lower()
            self._log(f"   Анализ колонки '{col}': {col_lower}")
            for field_name, patterns in column_patterns.items():
                if any(pattern in col_lower for pattern in patterns):
                    mapping[col] = field_name
                    self._log(f"     ✅ Сопоставлено с '{field_name}'", "SUCCESS")
                    break
            else:
                self._log(f"     ❌ Не распознана", "DEBUG")
        self._log(f"📋 ИТОГО сопоставлено: {len(mapping)} колонок")
        return mapping

    def batch_process_directory(self, directory_path: str = "."):
        self._log(f"\n📂 ПАКЕТНАЯ ОБРАБОТКА ДИРЕКТОРИИ: {directory_path}")
        if not os.path.exists(directory_path):
            self._log(f"❌ Директория не существует: {directory_path}", "ERROR")
            return
        pdf_files = glob.glob(os.path.join(directory_path, "*.pdf"))
        self._log(f"📄 Найдено PDF файлов: {len(pdf_files)}")
        if not pdf_files:
            self._log("❌ PDF файлы не найдены", "ERROR")
            return
        results = {}
        for pdf_file in pdf_files:
            try:
                self._log(f"\n{'='*80}")
                self._log(f"🔄 ОБРАБОТКА ФАЙЛА: {os.path.basename(pdf_file)}")
                self._log(f"{'='*80}")
                df = self.parse_to_dataframe(pdf_file)
                if not df.empty:
                    results[pdf_file] = {
                        'status': 'success',
                        'shape': df.shape
                    }
                else:
                    results[pdf_file] = {
                        'status': 'empty',
                        'shape': (0, 0)
                    }
            except Exception as e:
                self._log(f"❌ Ошибка обработки файла {pdf_file}: {e}", "ERROR")
                results[pdf_file] = {
                    'status': 'error',
                    'error': str(e)
                }
        success_count = sum(1 for r in results.values() if r['status'] == 'success')
        empty_count = sum(1 for r in results.values() if r['status'] == 'empty')
        error_count = sum(1 for r in results.values() if r['status'] == 'error')
        self._log(f"\n📊 СВОДНЫЙ ОТЧЕТ ПО ПАКЕТНОЙ ОБРАБОТКЕ:")
        self._log(f"✅ Успешно: {success_count} файлов")
        self._log(f"⚠️  Пустые: {empty_count} файлов") 
        self._log(f"❌ Ошибки: {error_count} файлов")
        return results

    def parse_optimized(self, file_path: str, 
                    start_page: int = 1, 
                    end_page: Optional[int] = None,
                    max_pages: Optional[int] = None,
                    pages: Optional[List[int]] = None) -> pd.DataFrame:
        """
        Оптимизированный парсинг с поддержкой выбора страниц
        :param file_path: Путь к PDF файлу
        :param start_page: Номер первой страницы для обработки (начиная с 1)
        :param end_page: Номер последней страницы для обработки (None = до конца)
        :param max_pages: Максимальное количество страниц для обработки
        :param pages: Список конкретных страниц для обработки (номера с 1)
        :return: DataFrame с результатами парсинга
        """
        try:
            import pdfplumber
        except ImportError:
            raise RuntimeError("❌ БИБЛИОТЕКА PDFPLUMBER НЕ УСТАНОВЛЕНА!")
        
        self._log("🚀 ЗАПУСК ОПТИМИЗИРОВАННОГО ПАРСИНГА")
        self._log(f"📁 Файл: {os.path.basename(file_path)}")
        
        # Логируем параметры
        if start_page != 1:
            self._log(f"📄 Начальная страница: {start_page}")
        if end_page:
            self._log(f"📄 Конечная страница: {end_page}")
        if max_pages:
            self._log(f"⚡ Ограничение: не более {max_pages} страниц")
            
        all_tables = []
        try:
            with pdfplumber.open(file_path) as pdf:
                total_pages_in_pdf = len(pdf.pages)
                self._log(f"📄 Найдено страниц: {total_pages_in_pdf}")
                
                # Корректируем диапазон страниц
                if start_page < 1:
                    start_page = 1
                
                if end_page is None:
                    end_page = total_pages_in_pdf
                elif end_page > total_pages_in_pdf:
                    end_page = total_pages_in_pdf
                
                # Применяем ограничение max_pages
                pages_in_range = end_page - start_page + 1
                if max_pages and max_pages > 0 and pages_in_range > max_pages:
                    end_page = start_page + max_pages - 1
                
                self._log(f"📄 Обрабатываем страницы: {start_page}-{end_page}")
                
                for page_num in range(start_page, end_page + 1):
                    page = pdf.pages[page_num - 1]
                    
                    # 🔥 БЫСТРАЯ ПРОВЕРКА СТРАНИЦЫ (добавлено)
                    if not self._should_process_page(page, page_num):
                        continue
                    
                    self._log(f"\n📖 ОБРАБОТКА СТРАНИЦЫ {page_num}/{end_page}")
                    strategies = [
                        {"name": "ТЕКСТ+ТЕКСТ", "params": {"vertical_strategy": "text", "horizontal_strategy": "text", "snap_tolerance": 8}},
                        {"name": "ЛИНИИ+ТЕКСТ", "params": {"vertical_strategy": "lines", "horizontal_strategy": "text", "snap_tolerance": 8}},
                    ]
                    best_table_for_page = None
                    for strategy in strategies:
                        strategy_name = strategy["name"]
                        strategy_params = strategy["params"]
                        self._log(f"🎯 Тестируем стратегию: {strategy_name}")
                        try:
                            tables = page.extract_tables(strategy_params)
                            if tables:
                                for table_idx, table in enumerate(tables):
                                    if table and self._is_valid_table(table):
                                        df = self._table_to_dataframe(table, page_num, strategy_name, table_idx)
                                        if not df.empty:
                                            df = self._fix_ocr_artifacts(df)
                                            if best_table_for_page is None or len(df) > len(best_table_for_page):
                                                best_table_for_page = df
                                                self._log(f"✅ Найдена лучшая таблица: {df.shape}")
                        except Exception as e:
                            self._log(f"❌ Ошибка в стратегии {strategy_name}: {e}", "DEBUG")
                            continue
                    if best_table_for_page is not None:
                        all_tables.append(best_table_for_page)
                        self._log(f"📊 Добавлена таблица со страницы {page_num}: {best_table_for_page.shape}")
                    else:
                        self._log(f"⚠️ На странице {page_num} не найдено валидных таблиц")
            
            self._log(f"\n📊 ВСЕГО НАЙДЕНО ТАБЛИЦ: {len(all_tables)}")
            if not all_tables:
                self._log("❌ Нет таблиц для обработки")
                return pd.DataFrame()
            
            result_df = pd.concat(all_tables, ignore_index=True)
            result_df = self._final_cleanup(result_df)
            result_df = self._replace_na_values(result_df)
            self._analyze_final_result(result_df, file_path)
            
            if result_df.empty:
                self._log("⚠️ ВНИМАНИЕ: В PDF НЕ НАЙДЕНО ТАБЛИЧНЫХ ДАННЫХ")
            else:
                self._log(f"✅ УСПЕХ! СОЗДАН DATAFRAME: {result_df.shape}")
            
            return result_df
            
        except Exception as e:
            error_msg = f"❌ ОШИБКА ПАРСИНГА: {str(e)}\n{traceback.format_exc()}"
            self._log(error_msg, "ERROR")
            raise RuntimeError(error_msg)

    def _fix_ocr_artifacts(self, df: pd.DataFrame) -> pd.DataFrame:
        self._log("🔧 ИСПРАВЛЕНИЕ OCR-АРТЕФАКТОВ...")
        fixed_count = 0
        for col in df.columns:
            if df[col].dtype == 'object':
                for idx in df.index:
                    original_value = str(df.at[idx, col])
                    if original_value and any(original_value[i] == original_value[i+1] for i in range(len(original_value)-1) if original_value[i].isalpha()):
                        fixed_value = self._fix_double_chars(original_value)
                        if fixed_value != original_value:
                            df.at[idx, col] = fixed_value
                            fixed_count += 1
        self._log(f"   🔄 Исправлено {fixed_count} значений с OCR-артефактами")
        return df

    def _fix_double_chars(self, text: str) -> str:
        if not text or len(text) < 2:
            return text
        result = []
        i = 0
        while i < len(text):
            if (i + 1 < len(text) and text[i] == text[i+1] and text[i].isalpha()):
                result.append(text[i])
                i += 2
            else:
                result.append(text[i])
                i += 1
        return ''.join(result)

    def quick_test(self, file_path: str):
        self._log("⚡ БЫСТРЫЙ ТЕСТ ПАРСИНГА")
        import pdfplumber
        with pdfplumber.open(file_path) as pdf:
            page = pdf.pages[0]
            tables = page.extract_tables({"vertical_strategy": "text", "horizontal_strategy": "text"})
            if tables and tables[0]:
                df = pd.DataFrame(tables[0])
                df = df.replace(r'^\s*$', '', regex=True)
                df = df.fillna('')
                df = df.loc[df.astype(bool).any(axis=1)]
                df = df.loc[:, df.astype(bool).any(axis=0)]
                df = self._fix_ocr_artifacts(df)
                self._log(f"⚡ Результат быстрого теста: {df.shape}")
                self._log("📋 Первые 5 строк:")
                for i in range(min(5, len(df))):
                    row_preview = [str(cell)[:30] for cell in df.iloc[i].values if str(cell).strip()]
                    self._log(f"   Строка {i}: {row_preview}")
                return df
        return pd.DataFrame()

    # ============ НОВЫЙ МЕТОД: ДИАЛОГ ВЫБОРА СТРАНИЦ ============
    def show_page_selection_dialog(self, file_path: str) -> Optional[Dict[str, Any]]:
        """
        Показывает диалоговое окно для выбора страниц для парсинга
        
        :param file_path: Путь к PDF файлу
        :return: Словарь с выбранными параметрами или None если отмена
        """
        try:
            import tkinter as tk
            from tkinter import ttk, messagebox
        except ImportError:
            self._log("❌ Tkinter не установлен. Используйте параметры start_page/end_page напрямую", "ERROR")
            return None
        
        try:
            import pdfplumber
        except ImportError:
            self._log("❌ pdfplumber не установлен", "ERROR")
            return None
        
        if not os.path.exists(file_path):
            self._log(f"❌ Файл не найден: {file_path}", "ERROR")
            return None
        
        result = {
            'start_page': 1,
            'end_page': None,
            'max_pages': None,
            'use_lazy_loading': False,
            'method': 'standard'  # 'standard', 'optimized', 'lazy'
        }
        
        # Создаем основное окно
        root = tk.Tk()
        root.title(f"Выбор страниц для парсинга: {os.path.basename(file_path)}")
        root.geometry("700x500")
        
        # Получаем информацию о PDF
        try:
            with pdfplumber.open(file_path) as pdf:
                total_pages = len(pdf.pages)
                # Получаем превью первых 5 страниц
                page_previews = []
                for i in range(min(5, total_pages)):
                    page = pdf.pages[i]
                    text = page.extract_text()
                    if text:
                        preview = text[:150].replace('\n', ' ') + "..." if len(text) > 150 else text
                    else:
                        preview = "[Изображение/чертеж - мало текста]"
                    page_previews.append((i+1, preview))
        except Exception as e:
            self._log(f"❌ Ошибка открытия PDF: {e}", "ERROR")
            messagebox.showerror("Ошибка", f"Не удалось открыть PDF файл:\n{str(e)}")
            root.destroy()
            return None
        
        # Переменные для хранения выбора
        start_var = tk.StringVar(value="1")
        end_var = tk.StringVar(value=str(total_pages))
        max_pages_var = tk.StringVar(value="")
        use_lazy_var = tk.BooleanVar(value=False)
        method_var = tk.StringVar(value="standard")
        
        # Функция для обновления диапазона
        def update_range():
            try:
                start = int(start_var.get())
                end = int(end_var.get())
                max_pages = max_pages_var.get()
                
                if start < 1:
                    start_var.set("1")
                if start > total_pages:
                    start_var.set(str(total_pages))
                
                if end < 1:
                    end_var.set("1")
                if end > total_pages:
                    end_var.set(str(total_pages))
                
                if max_pages:
                    max_val = int(max_pages)
                    if max_val < 1:
                        max_pages_var.set("1")
            except:
                pass
        
        # Функция для выбора всех страниц
        def select_all_pages():
            start_var.set("1")
            end_var.set(str(total_pages))
            max_pages_var.set("")
        
        # Функция для быстрого выбора первых N страниц
        def select_first_n():
            n = min(20, total_pages)
            start_var.set("1")
            end_var.set(str(n))
            max_pages_var.set(str(n))
        
        # Функция для применения выбора
        def apply_selection():
            try:
                result['start_page'] = int(start_var.get())
                result['end_page'] = int(end_var.get())
                
                if max_pages_var.get():
                    result['max_pages'] = int(max_pages_var.get())
                else:
                    result['max_pages'] = None
                
                result['use_lazy_loading'] = use_lazy_var.get()
                result['method'] = method_var.get()
                
                # Проверка валидности
                if result['start_page'] > result['end_page']:
                    messagebox.showerror("Ошибка", "Начальная страница не может быть больше конечной")
                    return
                
                if result['start_page'] < 1 or result['end_page'] > total_pages:
                    messagebox.showerror("Ошибка", f"Диапазон страниц должен быть от 1 до {total_pages}")
                    return
                
                root.destroy()
                
            except ValueError:
                messagebox.showerror("Ошибка", "Пожалуйста, введите корректные числа")
        
        # Функция для отмены
        def cancel_selection():
            nonlocal result
            result = None
            root.destroy()
        
        # Создаем интерфейс
        main_frame = ttk.Frame(root, padding="10")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # Информация о файле
        info_frame = ttk.LabelFrame(main_frame, text="Информация о PDF", padding="10")
        info_frame.grid(row=0, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(0, 10))
        
        ttk.Label(info_frame, text=f"Файл: {os.path.basename(file_path)}", font=('Arial', 10, 'bold')).grid(row=0, column=0, sticky=tk.W)
        ttk.Label(info_frame, text=f"Всего страниц: {total_pages}", font=('Arial', 10)).grid(row=1, column=0, sticky=tk.W)
        
        # Превью страниц
        if page_previews:
            preview_frame = ttk.LabelFrame(main_frame, text="Превью первых страниц", padding="10")
            preview_frame.grid(row=1, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(0, 10))
            
            for i, (page_num, preview) in enumerate(page_previews):
                ttk.Label(preview_frame, text=f"Страница {page_num}:", font=('Arial', 9, 'bold')).grid(row=i, column=0, sticky=tk.W, pady=(5,0))
                preview_text = tk.Text(preview_frame, height=2, width=60, wrap=tk.WORD)
                preview_text.grid(row=i, column=1, sticky=tk.W, pady=(5,0))
                preview_text.insert('1.0', preview)
                preview_text.config(state=tk.DISABLED)
        
        # Выбор диапазона страниц
        range_frame = ttk.LabelFrame(main_frame, text="Выбор страниц для парсинга", padding="10")
        range_frame.grid(row=2, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(0, 10))
        
        ttk.Label(range_frame, text="Начальная страница:").grid(row=0, column=0, sticky=tk.W, pady=5)
        start_spinbox = ttk.Spinbox(range_frame, from_=1, to=total_pages, textvariable=start_var, width=10)
        start_spinbox.grid(row=0, column=1, sticky=tk.W, pady=5, padx=(5, 20))
        
        ttk.Label(range_frame, text="Конечная страница:").grid(row=0, column=2, sticky=tk.W, pady=5)
        end_spinbox = ttk.Spinbox(range_frame, from_=1, to=total_pages, textvariable=end_var, width=10)
        end_spinbox.grid(row=0, column=3, sticky=tk.W, pady=5)
        
        ttk.Label(range_frame, text="Макс. страниц (опционально):").grid(row=1, column=0, sticky=tk.W, pady=5)
        max_entry = ttk.Entry(range_frame, textvariable=max_pages_var, width=10)
        max_entry.grid(row=1, column=1, sticky=tk.W, pady=5, padx=(5, 20))
        
        # Быстрые кнопки выбора
        button_frame = ttk.Frame(range_frame)
        button_frame.grid(row=2, column=0, columnspan=4, pady=10)
        
        ttk.Button(button_frame, text="Все страницы", command=select_all_pages, width=15).pack(side=tk.LEFT, padx=2)
        ttk.Button(button_frame, text="Первые 20 страниц", command=select_first_n, width=15).pack(side=tk.LEFT, padx=2)
        
        # Настройки парсинга
        settings_frame = ttk.LabelFrame(main_frame, text="Настройки парсинга", padding="10")
        settings_frame.grid(row=3, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(0, 10))
        
        ttk.Label(settings_frame, text="Метод парсинга:").grid(row=0, column=0, sticky=tk.W, pady=5)
        method_combo = ttk.Combobox(settings_frame, textvariable=method_var, 
                                   values=["standard", "optimized", "lazy"], 
                                   state="readonly", width=15)
        method_combo.grid(row=0, column=1, sticky=tk.W, pady=5, padx=(5, 20))
        
        lazy_check = ttk.Checkbutton(settings_frame, text="Использовать ленивую загрузку (экономит память)", 
                                    variable=use_lazy_var)
        lazy_check.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=5)
        
        # Кнопки действий
        action_frame = ttk.Frame(main_frame)
        action_frame.grid(row=4, column=0, columnspan=2, pady=20)
        
        ttk.Button(action_frame, text="Начать парсинг", command=apply_selection, 
                  style="Accent.TButton").pack(side=tk.LEFT, padx=5)
        ttk.Button(action_frame, text="Отмена", command=cancel_selection).pack(side=tk.LEFT, padx=5)
        
        # Стиль для акцентной кнопки
        style = ttk.Style()
        style.configure("Accent.TButton", foreground="white", background="#0078D7")
        
        # Привязываем события
        start_spinbox.bind('<FocusOut>', lambda e: update_range())
        end_spinbox.bind('<FocusOut>', lambda e: update_range())
        max_entry.bind('<FocusOut>', lambda e: update_range())
        
        # Запускаем главный цикл
        root.mainloop()
        
        return result
    
    # ============ НОВЫЙ МЕТОД: ПАРСИНГ С ДИАЛОГОМ ВЫБОРА ============
    def parse_with_dialog(self, file_path: str) -> pd.DataFrame:
        """
        Основной метод для вызова из GUI - показывает диалог выбора страниц
        
        :param file_path: Путь к PDF файлу
        :return: DataFrame с результатами парсинга
        """
        self._log(f"\n{'='*80}")
        self._log(f"🔄 ЗАПУСК ПАРСИНГА С ДИАЛОГОМ ВЫБОРА СТРАНИЦ")
        self._log(f"📁 Файл: {file_path}")
        self._log(f"{'='*80}")
        
        # Показываем диалог выбора страниц
        selection = self.show_page_selection_dialog(file_path)
        
        if selection is None:
            self._log("❌ Парсинг отменен пользователем")
            return pd.DataFrame()
        
        self._log(f"📋 ВЫБРАННЫЕ ПАРАМЕТРЫ:")
        self._log(f"   Начальная страница: {selection['start_page']}")
        self._log(f"   Конечная страница: {selection['end_page']}")
        self._log(f"   Макс. страниц: {selection['max_pages']}")
        self._log(f"   Метод: {selection['method']}")
        self._log(f"   Ленивая загрузка: {selection['use_lazy_loading']}")
        
        # Выбираем метод парсинга в зависимости от выбора
        if selection['method'] == 'lazy' or selection['use_lazy_loading']:
            self._log("⚡ Используем метод с ленивой загрузкой")
            return self.parse_with_lazy_loading(
                file_path,
                start_page=selection['start_page'],
                end_page=selection['end_page'],
                max_pages=selection['max_pages']
            )
        elif selection['method'] == 'optimized':
            self._log("⚡ Используем оптимизированный метод")
            return self.parse_optimized(
                file_path,
                start_page=selection['start_page'],
                end_page=selection['end_page'],
                max_pages=selection['max_pages']
            )
        else:
            self._log("⚡ Используем стандартный метод")
            return self.parse_to_dataframe_with_range(
                file_path,
                start_page=selection['start_page'],
                end_page=selection['end_page'],
                max_pages=selection['max_pages']
            )

    # ============ НОВЫЙ МЕТОД: УМНЫЙ ПАРСИНГ С АВТОВЫБОРОМ ============
    def smart_parse(self, file_path: str, show_dialog: bool = True) -> pd.DataFrame:
        """
        Умный парсинг: показывает диалог выбора или использует настройки по умолчанию
        
        :param file_path: Путь к PDF файлу
        :param show_dialog: Показывать ли диалог выбора страниц
        :return: DataFrame с результатами парсинга
        """
        if show_dialog:
            return self.parse_with_dialog(file_path)
        else:
            # Используем настройки по умолчанию
            self._log("⚡ Используем парсинг по умолчанию (первые 50 страниц)")
            return self.parse_to_dataframe(file_path, max_pages=50)
    
    # ============ НОВЫЙ МЕТОД: БЫСТРЫЙ ПАРСИНГ ТОЛЬКО С ТАБЛИЦАМИ ============
    def quick_parse_only_tables(self, file_path: str) -> pd.DataFrame:
        """
        Быстрый парсинг только страниц с таблицами (автоматический выбор)
        
        :param file_path: Путь к PDF файлу
        :return: DataFrame с результатами парсинга
        """
        self._log("⚡ ЗАПУСК БЫСТРОГО ПАРСИНГА ТОЛЬКО СТРАНИЦ С ТАБЛИЦАМИ")
        
        try:
            import pdfplumber
        except ImportError:
            raise RuntimeError("❌ БИБЛИОТЕКА PDFPLUMBER НЕ УСТАНОВЛЕНА!")
        
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"❌ ФАЙЛ НЕ НАЙДЕН: {file_path}")
        
        all_tables = []
        pages_with_tables = []
        
        try:
            with pdfplumber.open(file_path) as pdf:
                total_pages = len(pdf.pages)
                self._log(f"📄 Всего страниц: {total_pages}")
                self._log("🔍 Автоматически ищу страницы с таблицами...")
                
                # Сначала находим все страницы с таблицами
                for page_num in range(1, total_pages + 1):
                    page = pdf.pages[page_num - 1]
                    
                    if self._should_process_page(page, page_num):
                        pages_with_tables.append(page_num)
                
                self._log(f"✅ Найдено страниц с таблицами: {len(pages_with_tables)}")
                
                if not pages_with_tables:
                    self._log("❌ Не найдено страниц с таблицами радиаторов")
                    return pd.DataFrame()
                
                # Обрабатываем только страницы с таблицами
                for i, page_num in enumerate(pages_with_tables):
                    page = pdf.pages[page_num - 1]
                    
                    if self.progress_callback:
                        self.progress_callback(i + 1, len(pages_with_tables))
                    
                    self._log(f"📖 Обрабатываю страницу с таблицей {i+1}/{len(pages_with_tables)}: стр. {page_num}")
                    
                    page_tables = self._extract_tables_universal(page, page_num)
                    if page_tables:
                        all_tables.extend(page_tables)
                
                self._log(f"📊 Найдено таблиц: {len(all_tables)}")
                
                if all_tables:
                    result_df = self._merge_all_tables(all_tables)
                    result_df = self._replace_na_values(result_df)
                    self._analyze_final_result(result_df, file_path)
                    return result_df
                else:
                    return pd.DataFrame()
                    
        except Exception as e:
            error_msg = f"❌ ОШИБКА БЫСТРОГО ПАРСИНГА: {str(e)}\n{traceback.format_exc()}"
            self._log(error_msg, "ERROR")
            raise RuntimeError(error_msg)

    # ============ НОВЫЙ КЛАСС ДЛЯ ЛЕНИВОЙ ЗАГРУЗКИ ============
    class LazyPDFReader:
        """Ленивый загрузчик PDF - загружает страницы только при обращении"""
        def __init__(self, file_path: str):
            self.file_path = file_path
            self._pdf = None
            self._total_pages = None
        
        def __enter__(self):
            return self
        
        def __exit__(self, exc_type, exc_val, exc_tb):
            if self._pdf:
                self._pdf.close()
        
        @property
        def total_pages(self) -> int:
            if self._total_pages is None:
                import pdfplumber
                with pdfplumber.open(self.file_path) as temp_pdf:
                    self._total_pages = len(temp_pdf.pages)
            return self._total_pages
        
        def get_page(self, page_num: int):
            """Получить страницу по номеру (начиная с 1)"""
            if page_num < 1 or page_num > self.total_pages:
                raise IndexError(f"Страница {page_num} вне диапазона 1-{self.total_pages}")
            
            if self._pdf is None:
                import pdfplumber
                self._pdf = pdfplumber.open(self.file_path)
            
            return self._pdf.pages[page_num - 1]
        
        def close(self):
            """Закрыть PDF файл"""
            if self._pdf:
                self._pdf.close()
                self._pdf = None

    # ============ НОВЫЙ МЕТОД: ПАРСИНГ С ЛЕНИВОЙ ЗАГРУЗКОЙ ============
    def parse_with_lazy_loading(self, file_path: str, 
                                start_page: int = 1, 
                                end_page: Optional[int] = None,
                                max_pages: Optional[int] = None) -> pd.DataFrame:
        """
        Парсинг с ленивой загрузкой страниц - экономит память
        
        :param file_path: Путь к PDF файлу
        :param start_page: Номер первой страницы (начиная с 1)
        :param end_page: Номер последней страницы (None = до конца)
        :param max_pages: Максимальное количество страниц
        :return: DataFrame с результатами парсинга
        """
        try:
            import pdfplumber
        except ImportError:
            raise RuntimeError("❌ БИБЛИОТЕКА PDFPLUMBER НЕ УСТАНОВЛЕНА! Выполните: pip install pdfplumber")
        
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"❌ ФАЙЛ НЕ НАЙДЕН: {file_path}")
        
        self._log("🚀" * 50)
        self._log(f"🚀 ЗАПУСК ПАРСИНГА С ЛЕНИВОЙ ЗАГРУЗКОЙ: {os.path.basename(file_path)}")
        self._log(f"📁 Полный путь: {file_path}")
        
        try:
            all_tables = []
            total_pages_processed = 0
            total_pages_skipped = 0
            
            with self.LazyPDFReader(file_path) as lazy_pdf:
                total_pages = lazy_pdf.total_pages
                self._log(f"📄 ОБНАРУЖЕНО СТРАНИЦ В PDF: {total_pages}")
                
                # Корректируем диапазон страниц
                if start_page < 1:
                    start_page = 1
                
                if end_page is None:
                    end_page = total_pages
                elif end_page > total_pages:
                    end_page = total_pages
                
                # Применяем ограничение max_pages
                pages_in_range = end_page - start_page + 1
                if max_pages and max_pages > 0 and pages_in_range > max_pages:
                    end_page = start_page + max_pages - 1
                
                self._log(f"📄 ДИАПАЗОН ОБРАБОТКИ: страницы {start_page}-{end_page}")
                
                for page_num in range(start_page, end_page + 1):
                    # 🔥 ВЫЗЫВАЕМ ОБРАТНЫЙ ВЫЗОВ ПРОГРЕССА (если задан)
                    if self.progress_callback:
                        self.progress_callback(page_num - start_page + 1, end_page - start_page + 1)
                    
                    # 🔥 ЛЕНИВАЯ ЗАГРУЗКА: страница загружается только здесь
                    page = lazy_pdf.get_page(page_num)
                    
                    # 🔥 БЫСТРАЯ ПРОВЕРКА: СТОИТ ЛИ ОБРАБАТЫВАТЬ ЭТУ СТРАНИЦУ?
                    if not self._should_process_page(page, page_num):
                        total_pages_skipped += 1
                        # Освобождаем память
                        del page
                        continue
                    
                    self._log(f"\n📖 {'='*60}")
                    self._log(f"📖 ОБРАБОТКА СТРАНИЦЫ {page_num}/{end_page} (ленивая загрузка)")
                    self._log(f"📖 {'='*60}")
                    
                    page_tables = self._extract_tables_universal(page, page_num)
                    if page_tables:
                        all_tables.extend(page_tables)
                        total_pages_processed += 1
                    
                    # Анализ текста только если есть таблицы
                    if page_tables:
                        self._extract_and_analyze_text(page, page_num)
                    
                    # Освобождаем память после обработки страницы
                    del page
                    import gc
                    gc.collect()
            
            # Сводка по обработке
            self._log(f"\n📊 {'='*60}")
            self._log(f"📊 СВОДКА ПО ПАРСИНГУ (ленивая загрузка):")
            self._log(f"📊 Всего страниц в PDF: {total_pages}")
            self._log(f"📊 Диапазон обработки: {start_page}-{end_page}")
            self._log(f"📊 Обработано страниц: {total_pages_processed}")
            self._log(f"📊 Пропущено страниц: {total_pages_skipped}")
            self._log(f"📊 Найдено таблиц: {len(all_tables)}")
            self._log(f"📊 {'='*60}")
            
            if all_tables:
                # Выбираем только лучшие таблицы (без дублирования страниц)
                best_tables = []
                pages_processed = set()
                for table in all_tables:
                    page = table['_source_page'].iloc[0] if '_source_page' in table.columns else 0
                    if page not in pages_processed:
                        best_tables.append(table)
                        pages_processed.add(page)
                
                self._log(f"📊 Выбрано {len(best_tables)} лучших таблиц из {len(all_tables)}")
                result_df = self._merge_all_tables(best_tables)
            else:
                result_df = pd.DataFrame()
            
            result_df = self._replace_na_values(result_df)
            self._analyze_final_result(result_df, file_path)
            
            if not result_df.empty:
                self._log(f"✅ УСПЕХ! СОЗДАН DATAFRAME: {result_df.shape}")
                # Извлекаем радиаторы из результата
                radiators = self.extract_radiators_from_dataframe(result_df)
                self._log(f"✅ Извлечено {len(radiators)} позиций радиаторов")
            else:
                self._log("⚠️ ВНИМАНИЕ: В PDF НЕ НАЙДЕНО ТАБЛИЧНЫХ ДАННЫХ")
            
            return result_df
            
        except Exception as e:
            error_msg = f"❌ ОШИБКА ПАРСИНГА С ЛЕНИВОЙ ЗАГРУЗКОЙ {file_path}:\n{str(e)}\n{traceback.format_exc()}"
            self._log(error_msg, "ERROR")
            raise RuntimeError(error_msg)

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

class PdfPageSelector:

    """
    Окно для выбора страниц PDF с миниатюрами и ручным вводом диапазонов
    """
    
    def __init__(self, parent, total_pages: int, pdf_path: str, 
                 title: str = "Выбор страниц PDF", initial_selection: List[int] = None):
        """
        Инициализация окна выбора страниц
        
        Args:
            parent: родительское окно
            total_pages: общее количество страниц в PDF
            pdf_path: путь к PDF файлу
            title: заголовок окна
            initial_selection: начальный выбор страниц (по умолчанию пустой)
        """
        self.parent = parent
        self.total_pages = total_pages
        self.pdf_path = pdf_path
        self.title = title
        self.initial_selection = initial_selection or []
        
        # Результат
        self.result = {"pages": None, "confirmed": False}
        
        # Выбранные страницы
        self.selected_pages: Set[int] = set(self.initial_selection)
        
        # Миниатюры
        self.thumbnail_images: Dict[int, Any] = {}  # page_num -> PhotoImage
        self.thumbnail_widgets: Dict[int, Dict[str, Any]] = {}  # page_num -> widget_dict
        
        # Окно
        self.dialog = None
        self.thumbnail_progress_label = None
        
        # ID привязки событий для последующей очистки
        self.mousewheel_id = None
        
        # Элементы интерфейса
        self.range_entry = None
        self.range_var = None
        self.stats_label = None
        self.canvas = None
        self.thumbnails_frame = None
        
        # Таймер для автоматического применения
        self._apply_timer = None
    
    def show(self) -> Optional[List[int]]:
        """
        Показывает диалог выбора страниц
        
        Returns:
            List[int] или None: список выбранных страниц или None если отмена
        """
        self._create_dialog()
        self._initialize_dialog()
        self.dialog.wait_window()
        
        # Очистка ресурсов
        self._cleanup()
        
        if self.result["confirmed"]:
            print(f"[INFO] Выбрано {len(self.result['pages'])} страниц для обработки")
            return self.result["pages"]
        return None
    
    def _create_dialog(self):
        """Создает диалоговое окно"""
        self.dialog = tk.Toplevel(self.parent)
        self.dialog.title(f"{self.title} (всего: {self.total_pages})")
        
        # Делаем дочерним окном
        self.dialog.transient(self.parent)
        
        # Устанавливаем окно на весь экран, но не перекрывая панель задач
        self._set_fullscreen_geometry()
        
        # Делаем окно модальным
        self.dialog.grab_set()
        self.dialog.focus_set()
    
    def _set_fullscreen_geometry(self):
        """Устанавливает окно на весь экран, но не перекрывая панель задач"""
        screen_width = self.dialog.winfo_screenwidth()
        screen_height = self.dialog.winfo_screenheight()
        
        # Предполагаем высоту панели задач около 40px + 30px для подъема кнопок
        taskbar_height = 70
        dialog_height = screen_height - taskbar_height
        
        # Центрируем по горизонтали
        dialog_width = screen_width
        x = 0
        y = 0  # Начинаем от верхнего края
        
        self.dialog.geometry(f"{dialog_width}x{dialog_height}+{x}+{y}")
        
        # Устанавливаем минимальный размер
        self.dialog.minsize(1000, 600)
    
    def _create_widgets(self):
        """Создает все виджеты окна"""
        # Главный фрейм
        main_frame = ttk.Frame(self.dialog)
        main_frame.pack(fill="both", expand=True, padx=20, pady=20)
        
        # Верхняя часть - заголовок и инструкция
        top_frame = ttk.Frame(main_frame)
        top_frame.pack(fill="x", pady=(0, 15))
        
        ttk.Label(top_frame, text=f"PDF содержит {self.total_pages} страниц", 
                  font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 8))
        
        instruction_text = (
            "Выберите страницы с таблицами (клик по миниатюре или ввод диапазона). "
            "Чертежи, схемы и приложения пропускайте."
        )
        ttk.Label(top_frame, text=instruction_text,
                  wraplength=1400, font=("Segoe UI", 10)).pack(anchor="w", pady=(0, 15))
        
        # Фрейм для ручного ввода диапазона
        input_frame = ttk.Frame(main_frame)
        input_frame.pack(fill="x", pady=(0, 15))
        
        ttk.Label(input_frame, text="Введите диапазон страниц:", 
                  font=("Segoe UI", 10)).pack(side="left", padx=(0, 10))
        
        # Поле для ручного ввода с StringVar для отслеживания изменений
        self.range_var = tk.StringVar()
        self.range_entry = ttk.Entry(input_frame, textvariable=self.range_var, 
                                     width=50, font=("Segoe UI", 10))
        self.range_entry.pack(side="left", padx=(0, 10))
        
        # Автоматическое применение при:
        # 1. Нажатии Enter
        self.range_entry.bind("<Return>", lambda e: self._apply_range_from_entry())
        
        # 2. Потере фокуса (пользователь закончил ввод)
        self.range_entry.bind("<FocusOut>", lambda e: self._apply_range_from_entry())
        
        # 3. Через 1 секунду после остановки ввода
        def on_text_change(*args):
            # Отменяем предыдущий таймер
            if self._apply_timer:
                self.dialog.after_cancel(self._apply_timer)
            
            # Устанавливаем новый таймер
            self._apply_timer = self.dialog.after(1000, self._apply_range_from_entry)
        
        # Отслеживаем изменения текста
        self.range_var.trace("w", on_text_change)
        
        # Пример формата
        format_label = ttk.Label(input_frame, 
                                 text="Формат: 1-5, 7, 10-15",
                                 font=("Segoe UI", 9), foreground="gray")
        format_label.pack(side="left", padx=(20, 0))
        
        # Средняя часть - фрейм с миниатюрами
        preview_container = ttk.Frame(main_frame)
        preview_container.pack(fill="both", expand=True, pady=(0, 15))
        
        # Заголовок для секции миниатюр
        preview_header_frame = ttk.Frame(preview_container)
        preview_header_frame.pack(fill="x", pady=(0, 10))
        
        preview_header = ttk.Label(preview_header_frame, text="Миниатюры страниц", 
                                   font=("Segoe UI", 10, "bold"))
        preview_header.pack(side="left")
        
        # Область для информации о прогрессе
        self.thumbnail_progress_label = ttk.Label(preview_header_frame, text="", 
                                                  font=("Segoe UI", 9))
        self.thumbnail_progress_label.pack(side="right", padx=(0, 10))
        
        # Пустой фрейм для заполнения пространства
        ttk.Frame(preview_header_frame).pack(side="left", expand=True, fill="x")
        
        # Фрейм для миниатюр с бордюром
        preview_frame = ttk.Frame(preview_container, relief="solid", borderwidth=1)
        preview_frame.pack(fill="both", expand=True, padx=0, pady=0)
        
        # Canvas для миниатюр с прокруткой
        canvas_frame = ttk.Frame(preview_frame)
        canvas_frame.pack(fill="both", expand=True, padx=10, pady=10)
        
        self.canvas = tk.Canvas(canvas_frame, bg="#f0f0f0", highlightthickness=0)
        vsb = ttk.Scrollbar(canvas_frame, orient="vertical", command=self.canvas.yview)
        hsb = ttk.Scrollbar(canvas_frame, orient="horizontal", command=self.canvas.xview)
        
        self.canvas.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        
        # Размещаем элементы
        self.canvas.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        
        canvas_frame.grid_rowconfigure(0, weight=1)
        canvas_frame.grid_columnconfigure(0, weight=1)
        
        # Внутренний фрейм для миниатюр
        self.thumbnails_frame = ttk.Frame(self.canvas)
        self.canvas.create_window((0, 0), window=self.thumbnails_frame, anchor="nw")
        
        # Нижняя часть - статистика и кнопки (поднимаем на 30px выше)
        bottom_frame = ttk.Frame(main_frame)
        bottom_frame.pack(side="bottom", fill="x", pady=(30, 30))  # Увеличили нижний отступ
        
        # Разделитель
        ttk.Separator(bottom_frame, orient="horizontal").pack(fill="x", pady=(0, 15))
        
        # Статистика
        stats_frame = ttk.Frame(bottom_frame)
        stats_frame.pack(fill="x", pady=(0, 15))
        
        self.stats_label = ttk.Label(stats_frame, 
                                     text=f"Выбрано страниц: 0 из {self.total_pages}",
                                     font=("Segoe UI", 10, "bold"))
        self.stats_label.pack()
        
        # Кнопки действий
        button_frame = ttk.Frame(bottom_frame)
        button_frame.pack(fill="x", pady=(0, 5))
        
        # Создаем кнопки
        self._create_action_buttons(button_frame)
        
        # Настраиваем вес строк/колонок
        main_frame.columnconfigure(0, weight=1)
        main_frame.rowconfigure(0, weight=0)  # Верхняя часть
        main_frame.rowconfigure(1, weight=1)  # Средняя часть (растягивается)
        main_frame.rowconfigure(2, weight=0)  # Нижняя часть
        
        # Обработка Enter/Escape
        self.dialog.bind('<Return>', lambda e: self._confirm_selection())
        self.dialog.bind('<Escape>', lambda e: self._cancel())
        
        # Обработчик закрытия окна
        self.dialog.protocol("WM_DELETE_WINDOW", self._cancel)
    
    def _create_action_buttons(self, parent_frame):
        """Создает кнопки действий"""
        # 1. Выбрать все
        btn_select_all = ttk.Button(parent_frame, text="Выбрать все", 
                                    command=self._select_all, width=18)
        btn_select_all.pack(side="left", padx=(40, 10), expand=True)
        
        # 2. Очистить все
        btn_clear_all = ttk.Button(parent_frame, text="Очистить все", 
                                   command=self._clear_all, width=18)
        btn_clear_all.pack(side="left", padx=10, expand=True)
        
        # 3. Обработать выбранные
        btn_process = ttk.Button(parent_frame, text="Обработать выбранные", 
                                 command=self._confirm_selection, width=22)
        btn_process.pack(side="left", padx=10, expand=True)
        
        # 4. Отмена
        btn_cancel = ttk.Button(parent_frame, text="Отмена", 
                                command=self._cancel, width=18)
        btn_cancel.pack(side="left", padx=(10, 40), expand=True)
    
    def _initialize_dialog(self):
        """Инициализирует диалог с загрузкой миниатюр"""
        # Сначала создаем все виджеты
        self._create_widgets()
        
        # Показываем сообщение о загрузке
        loading_label = ttk.Label(self.dialog, text="Загрузка миниатюр...", 
                                  font=("Segoe UI", 12, "bold"))
        loading_label.place(relx=0.5, rely=0.5, anchor="center")
        self.dialog.update()
        
        # Загружаем миниатюры в отдельном потоке
        self._load_thumbnails_async(loading_label)
    
    def _load_thumbnails_async(self, loading_label):
        """Загружает миниатюры в отдельном потоке"""
        result_queue = queue.Queue()
        
        def thumbnail_worker():
            try:
                success = self._load_thumbnails()
                result_queue.put(("success", success))
            except Exception as e:
                result_queue.put(("error", str(e)))
        
        def check_result():
            try:
                status, data = result_queue.get_nowait()
                
                # Убираем сообщение о загрузке
                loading_label.destroy()
                
                if status == "success":
                    print(f"[INFO] Загружено {len(self.thumbnail_images)} миниатюр")
                    # Инициализируем отображение (ничего не выбираем по умолчанию)
                    self._create_thumbnail_widgets()
                    
                    # Настраиваем прокрутку колесиком мыши
                    self._setup_mousewheel_scroll()
                    
                    # Обновляем canvas
                    self.dialog.after(100, lambda: self.canvas.config(
                        scrollregion=self.canvas.bbox("all")))
                    
                    # Устанавливаем фокус на диалог
                    self.dialog.after(200, lambda: self.dialog.focus_set())
                else:
                    print(f"[ERROR] Ошибка загрузки миниатюр: {data}")
                    # Заполняем заглушками
                    for page_num in range(1, self.total_pages + 1):
                        self.thumbnail_images[page_num] = None
                    self._create_thumbnail_widgets()
                    
            except queue.Empty:
                self.dialog.after(100, check_result)
        
        # Запускаем поток
        thread = threading.Thread(target=thumbnail_worker, daemon=True)
        thread.start()
        
        # Запускаем проверку результата
        self.dialog.after(100, check_result)
    
    def _load_thumbnails(self) -> bool:
        """Загружает миниатюры страниц PDF"""
        if not HAS_PDF_LIBS:
            print("[INFO] Используются заглушки для миниатюр")
            return False
        
        # Создаем прогресс-бар
        progress_dialog = ProgressDialog(
            self.dialog, "Загрузка миниатюр", 
            f"Генерация миниатюр для {self.total_pages} страниц..."
        )
        
        try:
            # Открываем PDF
            pdf_document = fitz.open(self.pdf_path)
            
            for page_num in range(1, self.total_pages + 1):
                try:
                    # Обновляем прогресс
                    percent = int((page_num / self.total_pages) * 100)
                    progress_dialog.update(
                        percent,
                        f"Страница {page_num} из {self.total_pages}"
                    )
                    
                    # Обновляем информацию в интерфейсе
                    self.thumbnail_progress_label.config(
                        text=f"Загружено: {page_num}/{self.total_pages} страниц"
                    )
                    self.dialog.update_idletasks()
                    
                    # Получаем страницу (0-based индекс)
                    page = pdf_document[page_num - 1]
                    
                    # Рендерим страницу в изображение с низким разрешением
                    pix = page.get_pixmap(matrix=fitz.Matrix(0.25, 0.25))
                    
                    # Конвертируем в PIL Image
                    img_data = pix.tobytes("ppm")
                    img_pil = Image.open(BytesIO(img_data))
                    
                    # Изменяем размер для миниатюры
                    thumb_width = 140
                    thumb_height = 180
                    img_pil.thumbnail((thumb_width, thumb_height), Image.Resampling.LANCZOS)
                    
                    # Конвертируем в PhotoImage для Tkinter
                    photo_img = ImageTk.PhotoImage(img_pil)
                    self.thumbnail_images[page_num] = photo_img
                    
                except Exception as e:
                    print(f"[ERROR] Ошибка загрузки миниатюры страницы {page_num}: {e}")
                    self.thumbnail_images[page_num] = None
            
            pdf_document.close()
            progress_dialog.close()
            
            # Очищаем метку прогресса после завершения
            self.thumbnail_progress_label.config(text="")
            return True
            
        except Exception as e:
            print(f"[ERROR] Ошибка загрузки миниатюр: {e}")
            if progress_dialog:
                progress_dialog.close()
            self.thumbnail_progress_label.config(text="Ошибка загрузки")
            return False
    
    def _setup_mousewheel_scroll(self):
        """Настраивает прокрутку колесиком мыши"""
        def on_mousewheel(event):
            if self.canvas and self.canvas.winfo_exists():
                self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        
        # Привязываем событие
        self.mousewheel_id = self.canvas.bind_all("<MouseWheel>", on_mousewheel)
    
    def _create_thumbnail_widgets(self):
        """Создает все виджеты миниатюр один раз (без мигания)"""
        # Рассчитываем количество колонок
        cols = 10  # Увеличиваем количество колонок для полноэкранного режима
        
        for i, page_num in enumerate(range(1, self.total_pages + 1)):
            # Создаем виджет миниатюры
            thumb_data = self._create_single_thumbnail(page_num)
            
            # Размещаем в сетке
            row = i // cols
            col = i % cols
            thumb_data["frame"].grid(row=row, column=col, padx=10, pady=10, sticky="nw")
            
            # Сохраняем все элементы виджета
            self.thumbnail_widgets[page_num] = thumb_data
        
        # Обновляем размер canvas
        self.thumbnails_frame.update_idletasks()
        self.canvas.config(scrollregion=self.canvas.bbox("all"))
        
        # Обновляем статистику
        self._update_stats()
    
    def _create_single_thumbnail(self, page_num):
        """Создает один виджет миниатюры страницы и возвращает все его элементы"""
        is_selected = page_num in self.selected_pages
        
        # Основной фрейм
        thumb_frame = ttk.Frame(self.thumbnails_frame, relief="solid", borderwidth=2)
        
        # Номер страницы
        page_label = ttk.Label(thumb_frame, text=f"Страница {page_num}", 
                               font=("Segoe UI", 9, "bold"))
        page_label.pack(pady=(8, 0))
        
        # Область миниатюры (Canvas)
        thumb_canvas = tk.Canvas(thumb_frame, width=140, height=180,
                                 bg="white", highlightthickness=0)
        thumb_canvas.pack(pady=8)
        
        # Загружаем миниатюру или создаем заглушку
        if page_num in self.thumbnail_images and self.thumbnail_images[page_num] is not None:
            # Реальная миниатюра
            photo_img = self.thumbnail_images[page_num]
            thumb_canvas.create_image(70, 90, image=photo_img)
            
            # Сохраняем ссылку на изображение
            thumb_canvas.image = photo_img
        else:
            # Заглушка с цветом в зависимости от типа контента
            if page_num % 3 == 0:
                bg_color = "#ffe6e6"  # Светло-красный для чертежей
                thumb_text = "📐 Чертеж"
            elif page_num % 4 == 0:
                bg_color = "#fff0e6"  # Светло-оранжевый для приложений
                thumb_text = "📋 Приложение"
            else:
                bg_color = "#e6ffe6"  # Светло-зеленый для таблиц
                thumb_text = "📊 Таблица"
            
            thumb_canvas.config(bg=bg_color)
            thumb_canvas.create_text(70, 60, text=thumb_text, 
                                     font=("Segoe UI", 10, "bold"), fill="#333333")
            thumb_canvas.create_text(70, 90, text=f"Страница {page_num}", 
                                     font=("Segoe UI", 9), fill="#666666")
        
        # Индикатор выбора (прямоугольник и галочка)
        selection_rect = thumb_canvas.create_rectangle(5, 5, 135, 175, 
                                                      outline="#cccccc", width=1)
        checkmark = thumb_canvas.create_text(130, 20, text="", 
                                           font=("Segoe UI", 14, "bold"), fill="#0066cc")
        
        # Статус
        status_text = "⏸ Пропустить" if not is_selected else "✅ Выбрана для обработки"
        status_label = ttk.Label(thumb_frame, text=status_text, 
                                 font=("Segoe UI", 9))
        status_label.pack(pady=(0, 8))
        
        # Обработчик клика
        def on_click(event, p=page_num):
            self._toggle_page_selection_smooth(p)
        
        thumb_frame.bind("<Button-1>", on_click)
        thumb_canvas.bind("<Button-1>", on_click)
        page_label.bind("<Button-1>", on_click)
        status_label.bind("<Button-1>", on_click)
        
        # Обновляем визуальное состояние
        self._update_thumbnail_visual(thumb_canvas, selection_rect, checkmark, status_label, is_selected)
        
        # Возвращаем все элементы виджета
        return {
            "frame": thumb_frame,
            "canvas": thumb_canvas,
            "selection_rect": selection_rect,
            "checkmark": checkmark,
            "status_label": status_label,
            "page_num": page_num
        }
    
    def _update_thumbnail_visual(self, canvas, selection_rect, checkmark, status_label, is_selected):
        """Обновляет визуальное состояние одной миниатюры (без пересоздания)"""
        if is_selected:
            canvas.itemconfig(selection_rect, outline="#0066cc", width=3)
            canvas.itemconfig(checkmark, text="✓")
            status_label.config(text="✅ Выбрана\nдля обработки")
        else:
            canvas.itemconfig(selection_rect, outline="#cccccc", width=1)
            canvas.itemconfig(checkmark, text="")
            status_label.config(text="⏸ Пропустить")
    
    def _toggle_page_selection_smooth(self, page_num):
        """Переключает выбор страницы без мигания"""
        if page_num in self.selected_pages:
            self.selected_pages.remove(page_num)
        else:
            self.selected_pages.add(page_num)
        
        # Обновляем только визуальное состояние этой миниатюры
        if page_num in self.thumbnail_widgets:
            thumb_data = self.thumbnail_widgets[page_num]
            is_selected = page_num in self.selected_pages
            self._update_thumbnail_visual(
                thumb_data["canvas"],
                thumb_data["selection_rect"],
                thumb_data["checkmark"],
                thumb_data["status_label"],
                is_selected
            )
        
        # Обновляем статистику и поле ввода
        self._update_stats()
        self._update_range_entry()
    
    def _toggle_page_selection(self, page_num):
        """Алиас для обратной совместимости"""
        self._toggle_page_selection_smooth(page_num)
    
    def _update_stats(self):
        """Обновляет статистику выбора"""
        if self.stats_label:
            self.stats_label.config(
                text=f"Выбрано страниц: {len(self.selected_pages)} из {self.total_pages}"
            )
    
    def _update_range_entry(self):
        """Обновляет поле ввода на основе выбранных страниц"""
        if not self.range_entry:
            return
        
        if not self.selected_pages:
            self.range_entry.delete(0, tk.END)
            return
        
        # Сортируем страницы
        sorted_pages = sorted(list(self.selected_pages))
        
        # Формируем диапазоны
        ranges = []
        start = sorted_pages[0]
        end = start
        
        for page in sorted_pages[1:]:
            if page == end + 1:
                end = page
            else:
                if start == end:
                    ranges.append(str(start))
                else:
                    ranges.append(f"{start}-{end}")
                start = page
                end = page
        
        # Добавляем последний диапазон
        if start == end:
            ranges.append(str(start))
        else:
            ranges.append(f"{start}-{end}")
        
        # Обновляем поле ввода
        self.range_entry.delete(0, tk.END)
        self.range_entry.insert(0, ", ".join(ranges))
    
    def _apply_range_from_entry(self):
        """Применяет диапазон из поля ввода (автоматически)"""
        if not self.range_entry:
            return
        
        # Отменяем таймер, если он активен
        if self._apply_timer:
            self.dialog.after_cancel(self._apply_timer)
            self._apply_timer = None
        
        range_str = self.range_entry.get().strip()
        
        # Если поле пустое - очищаем выбор
        if not range_str:
            self._clear_all()
            return
        
        # Парсим диапазон
        pages = self._parse_page_range(range_str)
        
        if pages is None:
            # Некорректный формат - просто игнорируем
            return
        
        # Устанавливаем выбранные страницы
        new_selection = set(pages)
        
        # Если выбор не изменился - ничего не делаем
        if new_selection == self.selected_pages:
            return
        
        self.selected_pages = new_selection
        
        # Обновляем все миниатюры (но без пересоздания)
        for page_num, thumb_data in self.thumbnail_widgets.items():
            is_selected = page_num in self.selected_pages
            self._update_thumbnail_visual(
                thumb_data["canvas"],
                thumb_data["selection_rect"],
                thumb_data["checkmark"],
                thumb_data["status_label"],
                is_selected
            )
        
        # Обновляем статистику
        self._update_stats()
    
    def _parse_page_range(self, range_str: str) -> Optional[List[int]]:
        """
        Парсит строку диапазона страниц (например: "1-5, 7, 9-12")
        
        Returns:
            List[int] или None: список номеров страниц или None при ошибке
        """
        pages = []
        parts = range_str.split(',')
        
        for part in parts:
            part = part.strip()
            if not part:
                continue
                
            if '-' in part:
                # Диапазон
                try:
                    start, end = part.split('-')
                    start = int(start.strip())
                    end = int(end.strip())
                    
                    if 1 <= start <= self.total_pages and 1 <= end <= self.total_pages and start <= end:
                        pages.extend(range(start, end + 1))
                    else:
                        return None
                except (ValueError, TypeError):
                    return None
            else:
                # Одиночная страница
                try:
                    page = int(part)
                    if 1 <= page <= self.total_pages:
                        pages.append(page)
                    else:
                        return None
                except (ValueError, TypeError):
                    return None
        
        # Удаляем дубликаты и сортируем
        return sorted(list(set(pages)))
    
    def _select_all(self):
        """Выбрать все страницы"""
        self.selected_pages = set(range(1, self.total_pages + 1))
        
        # Обновляем все миниатюры
        for page_num, thumb_data in self.thumbnail_widgets.items():
            self._update_thumbnail_visual(
                thumb_data["canvas"],
                thumb_data["selection_rect"],
                thumb_data["checkmark"],
                thumb_data["status_label"],
                True
            )
        
        self._update_stats()
        self._update_range_entry()
    
    def _clear_all(self):
        """Очистить все выборы"""
        self.selected_pages.clear()
        
        # Обновляем все миниатюры
        for page_num, thumb_data in self.thumbnail_widgets.items():
            self._update_thumbnail_visual(
                thumb_data["canvas"],
                thumb_data["selection_rect"],
                thumb_data["checkmark"],
                thumb_data["status_label"],
                False
            )
        
        self._update_stats()
        self._update_range_entry()
    
    def _confirm_selection(self):
        """Обработать выбранные страницы"""
        if not self.selected_pages:
            # Показываем только это одно предупреждение
            from tkinter import messagebox
            messagebox.showwarning(
                "Предупреждение", 
                "Вы не выбрали ни одной страницы для обработки.\n"
                "Нажмите на миниатюры таблиц, введите диапазон или нажмите 'Выбрать все'."
            )
            return
        
        self.result["pages"] = sorted(list(self.selected_pages))
        self.result["confirmed"] = True
        self.dialog.destroy()
    
    def _cancel(self):
        """Отмена выбора"""
        self.result["confirmed"] = False
        self.dialog.destroy()
    
    def _cleanup(self):
        """Очистка ресурсов"""
        # Очищаем миниатюры из памяти
        self.thumbnail_images.clear()
        self.thumbnail_widgets.clear()
        
        # Отменяем таймер, если он активен
        if self._apply_timer:
            self.dialog.after_cancel(self._apply_timer)
            self._apply_timer = None
        
        # Удаляем привязку события прокрутки
        if self.mousewheel_id and self.canvas:
            try:
                self.canvas.unbind_all("<MouseWheel>")
            except:
                pass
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

class CorrespondenceManager:
    """
    Менеджер таблицы соответствия для подбора аналогов METEOR
    """
    
    def __init__(self, parent, matrix_callback: Callable, select_analog_callback: Callable, on_table_created_callback: Optional[Callable] = None):
        """
        Инициализация менеджера
        
        Args:
            parent: родительское окно
            matrix_callback: callback для переноса в матрицу
            select_analog_callback: callback для выбора аналога
            on_table_created_callback: callback, вызываемый после создания таблицы (для применения паттернов)
        """
        self.parent = parent
        self.matrix_callback = matrix_callback
        self.select_analog_callback = select_analog_callback
        self.on_table_created_callback = on_table_created_callback  # Новый параметр
        
        # Данные
        self._original_correspondence_df = None
        self._filtered_correspondence_df = None
        self._saved_correspondence_data = None
        
        # Окно
        self._correspondence_window = None
        self._correspondence_tree = None
        self._instruction_panel = None
        self._instruction_visible = False
        
    def show_correspondence_table(self, correspondence_df: pd.DataFrame) -> None:
        """Показывает таблицу соответствия - только радиаторов"""
        self._original_correspondence_df = correspondence_df.copy()
        
        # Фильтруем данные
        filtered_df = self._filter_radiators(correspondence_df)
        if filtered_df is None or len(filtered_df) == 0:
            messagebox.showinfo("Информация", "Нет радиаторов для отображения в таблице соответствия")
            return
            
        self._filtered_correspondence_df = filtered_df
        self._create_correspondence_window(filtered_df)
        
    def get_correspondence_data(self) -> Optional[pd.DataFrame]:
        """Возвращает данные таблицы соответствия как DataFrame"""
        if self._saved_correspondence_data is not None:
            return self._saved_correspondence_data.copy()
        elif self._filtered_correspondence_df is not None:
            return self._filtered_correspondence_df.copy()
        else:
            return None
            
    def _filter_radiators(self, correspondence_df: pd.DataFrame) -> Optional[pd.DataFrame]:
        """Фильтрует данные - оставляет только радиаторы"""
        # Оставляем только строки с найденными аналогами или ожидающие подбора
        filtered_df = correspondence_df[
            (correspondence_df["Артикул LaggarTT"] != "") | 
            (correspondence_df["Источник"] == "Ожидает ручного подбора")
        ]
        
        def is_radiator_row(row):
            try:
                name = str(row["Наименование"]).lower()
                
                # 🔥 НОВОЕ: если название начинается с "Артикул:" — это прямой импорт артикулов
                if name.startswith("артикул:"):
                    return True
                
                # ЯВНО ИСКЛЮЧАЕМ не-радиаторы
                exclusion_keywords = [
                    'арматура', 'фитинг', 'муфта', 'переходник', 
                    "Ридан", 'PE-Xa', 'сшитого полиэтилена', "RLV",
                    'полотенцесушитель', 'работы', 
                    'гидравлическое', 'пусконаладочные', 'электрический'
                ]
                
                if any(keyword in name for keyword in exclusion_keywords):
                    return False
                
                # Ключевые слова радиаторов
                radiator_keywords = [
                    'радиатор', 'radiator', 'vc', 'vk', 'cv', 'oc', 'ov',
                    'k-profil', 'classic', 'prado', 'compact', 'ventil',
                    'тип', 'type', 'evra', 'purmo', 'royal', 'thermo', 'oasis'
                ]
                
                # Проверяем форматы названий
                has_radiator_format = (
                    bool(re.search(r'(cv|vc|oc|ov)\s*\d+\s*\d+x\d+', name)) or
                    bool(re.search(r'\d+[\-\s\/x]+\d+[\-\s\/x]+\d+', name)) or
                    ('тип' in name and any(char.isdigit() for char in name))
                )
                
                has_radiator_keyword = any(keyword in name for keyword in radiator_keywords)
                
                return has_radiator_keyword or has_radiator_format
            except Exception as e:
                print(f"[ERROR] Ошибка в фильтрации строки: {e}")
                return False
        
        # Применяем фильтр
        final_df = filtered_df[filtered_df.apply(is_radiator_row, axis=1)]
        
        print(f"[INFO] В таблицу соответствия включено {len(final_df)} радиаторов (отфильтровано {len(correspondence_df) - len(final_df)} не-радиаторов)")
        return final_df
        
    def _create_correspondence_window(self, final_df: pd.DataFrame) -> None:
        """Создает окно таблицы соответствия"""
        # Создаем окно во весь экран
        self._correspondence_window = tk.Toplevel(self.parent)
        self._correspondence_window.title("Мастер подбора аналогов LaggarTT")
        
        # Полноэкранный режим
        screen_width = self._correspondence_window.winfo_screenwidth()
        screen_height = self._correspondence_window.winfo_screenheight()
        self._correspondence_window.geometry(f"{screen_width}x{screen_height}+0+0")
        self._correspondence_window.state('zoomed')
        self._correspondence_window.configure(bg='#f5f5f5')
        
        # Обработчик закрытия окна (крестик)
        self._correspondence_window.protocol("WM_DELETE_WINDOW", self._on_window_close)
        
        # === ВЕРХНЯЯ ИНФОРМАЦИОННАЯ ПАНЕЛЬ ===
        self._create_header_panel(final_df)
        
        # === ОСНОВНОЙ КОНТЕЙНЕР С ТАБЛИЦЕЙ ===
        main_container = ttk.Frame(self._correspondence_window)
        main_container.pack(fill="both", expand=True, padx=20, pady=(0, 20))
        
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
        self._create_data_table(table_frame, final_df)
        
        # === ПАНЕЛЬ УПРАВЛЕНИЯ ===
        self._create_control_panel(final_df)
        
        # Фокус на таблицу
        self._correspondence_tree.focus_set()
        
        # Автоматически выбираем первую строку
        self._correspondence_window.after(100, self._select_first_row)
        
    def _create_header_panel(self, final_df: pd.DataFrame) -> None:
        """Создает верхнюю информационную панель"""
        header_frame = ttk.Frame(self._correspondence_window, style='TFrame')
        header_frame.pack(fill="x", padx=20, pady=20)
        
        # Заголовок
        title_label = ttk.Label(
            header_frame,
            text="🔍 ШАГ 2: ПРОВЕРКА И УТОЧНЕНИЕ АНАЛОГОВ",
            font=("Segoe UI", 16, "bold"),
            foreground="#2c3e50",
            background="#f5f5f5"
        )
        title_label.pack(anchor="w", pady=(0, 12))
        
        # Описание процесса
        desc_label = ttk.Label(
            header_frame,
            text="Программа обработала вашу спецификацию. Вот что получилось:",
            font=("Segoe UI", 11),
            foreground="#34495e",
            background="#f5f5f5"
        )
        desc_label.pack(anchor="w", pady=(0, 12))
        
        # Статистика
        auto_matched = len(final_df[final_df["Артикул LaggarTT"] != ""])
        manual_needed = len(final_df) - auto_matched
        
        stats_frame = ttk.Frame(header_frame, style='TFrame')
        stats_frame.pack(fill="x", pady=(0, 12))
        
        # Статистика в виде цветных карточек
        stats_data = [
            ("✅ Автоматически подобрано:", auto_matched, "#27ae60"),
            ("⏳ Ожидает ручного выбора:", manual_needed, "#f39c12"),
            ("📋 Всего строк с радиаторами:", len(final_df), "#3498db")
        ]
        
        for text, count, color in stats_data:
            stat_card = ttk.Frame(stats_frame, relief="solid", borderwidth=1)
            stat_card.pack(side="left", padx=(0, 20))
            
            ttk.Label(
                stat_card,
                text=text,
                font=("Segoe UI", 10, "bold"),
                foreground=color,
                background="white",
                padding=(10, 6)
            ).pack(side="left")
            
            ttk.Label(
                stat_card,
                text=str(count),
                font=("Segoe UI", 10, "bold"),
                foreground="white",
                background=color,
                padding=(10, 6)
            ).pack(side="left")
        
        # Краткая инструкция что делать дальше (без цветовой индикации)
        instruction_text = """Что делать дальше:
    1. Просмотрите таблицу ниже и сравните правильность автоматического подбора
    2. Для любой строки можно выбрать/изменить аналог - выделите строку и нажмите "Выбрать аналог LaggarTT"
    3. Для удаления строки из таблицы - нажмите правой кнопкой мыши по строке
    4. После того как убедитесь, что все аналоги подобраны верно нажмите "Перенести в матрицу" """
        
        instruction_label = ttk.Label(
            header_frame,
            text=instruction_text,
            font=("Segoe UI", 10),
            foreground="#2c3e50",
            justify="left"
        )
        instruction_label.pack(anchor="w")
        
    def _create_data_table(self, parent_frame: ttk.Frame, final_df: pd.DataFrame) -> None:
        """Создает таблицу с данными, заменяя \n на пробелы для отображения полного текста"""
        table_container = ttk.Frame(parent_frame)
        table_container.pack(fill="both", expand=True)
        
        style = ttk.Style()
        style.configure("Correspondence.Treeview", rowheight=25, font=("Segoe UI", 9))
        style.configure("Correspondence.Treeview.Heading", font=("Segoe UI", 9, "bold"))

        columns = ("Наименование", "Кол-во", "Наименование LaggarTT", "Артикул LaggarTT", "Источник")
        self._correspondence_tree = ttk.Treeview(
            table_container,
            columns=columns,
            show="headings",
            height=18,
            selectmode="extended",
            style="Correspondence.Treeview"
        )

        # Настраиваем столбцы
        column_configs = {
            "Наименование": {"width": 500, "anchor": "w"},
            "Кол-во": {"width": 100, "anchor": "center"},
            "Наименование LaggarTT": {"width": 400, "anchor": "w"},
            "Артикул LaggarTT": {"width": 150, "anchor": "center"},
            "Источник": {"width": 300, "anchor": "w"}
        }

        for col in columns:
            self._correspondence_tree.heading(col, text=col)
            config = column_configs.get(col, {"width": 100, "anchor": "w"})
            self._correspondence_tree.column(col, width=config["width"], anchor=config["anchor"])

        # Заполняем таблицу с обработкой переносов и NaN
        for index, row in final_df.iterrows():
            # Преобразуем каждое значение в строку и заменяем \n на пробел
            def safe_str(val):
                if pd.isna(val) or val is None:
                    return " "
                return str(val).replace('\r', ' ').replace('\n', ' ').strip()

            values = (
                safe_str(row["Наименование"]),
                safe_str(row["Кол-во"]),
                safe_str(row["Наименование LaggarTT"]),
                safe_str(row["Артикул LaggarTT"]),
                safe_str(row["Источник"])
            )

            item_id = self._correspondence_tree.insert("", "end", values=values)
            
            # Получаем уверенность и цвет для этой строки
            source_text = safe_str(row["Источник"])
            confidence, bg_color = self._get_confidence_from_source(source_text)
            
            # Создаём уникальный тег для этой строки
            tag_name = f"row_{index}_confidence_{confidence}"
            
            # Настраиваем цвет фона для тега
            self._correspondence_tree.tag_configure(tag_name, background=bg_color)
            
            # Применяем тег к строке
            self._correspondence_tree.item(item_id, tags=(tag_name,))

        # Скроллбары
        v_scrollbar = ttk.Scrollbar(table_container, orient="vertical", command=self._correspondence_tree.yview)
        h_scrollbar = ttk.Scrollbar(table_container, orient="horizontal", command=self._correspondence_tree.xview)
        self._correspondence_tree.configure(yscrollcommand=v_scrollbar.set, xscrollcommand=h_scrollbar.set)

        self._correspondence_tree.grid(row=0, column=0, sticky="nsew")
        v_scrollbar.grid(row=0, column=1, sticky="ns")
        h_scrollbar.grid(row=1, column=0, sticky="ew")
        table_container.grid_rowconfigure(0, weight=1)
        table_container.grid_columnconfigure(0, weight=1)

        # 🔥 КРИТИЧЕСКОЕ ИСПРАВЛЕНИЕ: создаём контекстное меню ДО привязки событий
        self._create_context_menu()

        # Обработчики событий
        self._correspondence_tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self._correspondence_tree.bind("<Button-3>", self._show_context_menu)
        self._correspondence_tree.bind("<Delete>", self._on_delete_key)
        self._correspondence_tree.bind("<Control-a>", self._select_all)
        self._correspondence_tree.bind("<Control-A>", self._select_all)
        
        # ========== 🔥 НОВОЕ: Вызываем callback после создания таблицы ==========
        if self.on_table_created_callback:
            # Используем after, чтобы дать tkinter время на отрисовку таблицы
            self._correspondence_window.after(100, lambda: self.on_table_created_callback(self))

    def _update_row_color(self, item_id, source_text: str):
        """
        Обновляет цвет строки при изменении источника подбора
        
        Args:
            item_id: ID строки в Treeview
            source_text: Новый текст источника
        """
        try:
            confidence, bg_color = self._get_confidence_from_source(source_text)
            tag_name = f"row_{item_id}_confidence_{confidence}"
            self._correspondence_tree.tag_configure(tag_name, background=bg_color)
            self._correspondence_tree.item(item_id, tags=(tag_name,))
        except Exception as e:
            print(f"[ERROR] Ошибка обновления цвета строки: {e}")
        
    def _create_control_panel(self, final_df: pd.DataFrame) -> None:
        """Создает панель управления: строка выбора — на всю ширину, выше кнопок"""
        # === 1. СТРОКА ВЫБРАННОГО РАДИАТОРА — ОТДЕЛЬНЫЙ ФРЕЙМ, НА ВСЮ ШИРИНУ ===
        status_frame = ttk.Frame(self._correspondence_window)
        status_frame.pack(fill="x", padx=20, pady=(0, 10))

        self.selection_info = ttk.Label(
            status_frame,
            text="Выделите строку для просмотра деталей... ",
            font=("Segoe UI", 10),
            foreground="#7f8c8d",
            background="#f5f5f5",
            anchor="w",
            wraplength=0  # ← отключаем перенос — текст растягивается на всю ширину
        )
        self.selection_info.pack(fill="x")  # ← КЛЮЧЕВОЙ МОМЕНТ: fill="x", а не side="left"

        # === 2. ПАНЕЛЬ КНОПОК — ОТДЕЛЬНЫЙ ФРЕЙМ, НИЖЕ ===
        button_container = ttk.Frame(self._correspondence_window)
        button_container.pack(fill="x", padx=20, pady=(0, 20))

        # Кнопки выравниваем вправо через фрейм с весом
        right_buttons_frame = ttk.Frame(button_container)
        right_buttons_frame.pack(side="right")

        # Кнопка "Выбрать аналог LaggarTT"
        self.select_analog_btn = ttk.Button(
            right_buttons_frame,
            text="Выбрать аналог LaggarTT",
            command=lambda: self.select_analog_callback(self._correspondence_tree, final_df),
            width=25,
            state="normal"
        )
        self.select_analog_btn.pack(side="left", padx=(0, 10))

        # Кнопка "Перенести в матрицу"
        ttk.Button(
            right_buttons_frame,
            text="Перенести в матрицу",
            command=lambda: self._transfer_all_to_matrix(self._correspondence_tree, final_df),
            width=20
        ).pack(side="left", padx=10)

        # Кнопка "Закрыть"
        ttk.Button(
            right_buttons_frame,
            text="Закрыть",
            command=self._on_window_close,
            width=15
        ).pack(side="left", padx=10)
        
    def _create_context_menu(self) -> None:
        """Создает контекстное меню"""
        self.context_menu = tk.Menu(self._correspondence_tree, tearoff=0)
        self.context_menu.add_command(label="🗑️ Удалить выделенные строки", command=self._delete_selected_rows)
        self.context_menu.add_separator()
        self.context_menu.add_command(label="📋 Выделить все (Ctrl+A)", command=self._select_all)
        
    def _transfer_all_to_matrix(self, tree, correspondence_df) -> None:
        """Переносит все подобранные аналоги в матрицу и закрывает окно"""
        all_items = tree.get_children()
        transferred_count = 0
        
        # СОХРАНЯЕМ ДАННЫЕ ДЛЯ ТАБЛИЦЫ СООТВЕТСТВИЯ
        correspondence_data = []
        
        for item in all_items:
            values = list(tree.item(item, "values"))
            if len(values) < 5:
                continue
                
            original_name = values[0]
            
            try:
                qty_str = values[1] if len(values) > 1 else "0"
                qty = self._parse_quantity(qty_str) if qty_str and str(qty_str).strip() else 0
            except (ValueError, TypeError):
                qty = 0
                
            meteor_art = values[3] if len(values) > 3 else ""
            meteor_name = values[2] if len(values) > 2 else ""
            source = values[4] if len(values) > 4 else ""
            
            # СОБИРАЕМ ДАННЫЕ ДЛЯ ТАБЛИЦЫ СООТВЕТСТВИЯ
            correspondence_data.append({
                'Оригинальное наименование': original_name,
                'Количество': qty,
                'Наименование LaggarTT': meteor_name,
                'Артикул LaggarTT': meteor_art,
                'Источник подбора': source
            })
            
            if not meteor_art or not str(meteor_art).strip() or qty <= 0:
                continue
                
            transferred_count += 1
        
        # СОХРАНЯЕМ ДАННЫЕ ДЛЯ ТАБЛИЦЫ СООТВЕТСТВИЯ
        if correspondence_data:
            self._saved_correspondence_data = pd.DataFrame(correspondence_data)
        
        # ВЫЗЫВАЕМ CALLBACK ДЛЯ ПЕРЕНОСА В МАТРИЦУ
        if self.matrix_callback:
            transfer_data = {
                'correspondence_data': correspondence_data,
                'transferred_count': transferred_count,
                'saved_correspondence_data': self._saved_correspondence_data,
                'final_df': correspondence_df
            }
            self.matrix_callback(transfer_data)
        
        # ЗАКРЫВАЕМ ОКНО
        if self._correspondence_window:
            self._correspondence_window.destroy()
        self._correspondence_window = None
        self._correspondence_tree = None
        
    def _parse_quantity(self, qty_str: str) -> int:
        """Парсит количество из строки"""
        try:
            return int(float(str(qty_str).strip()))
        except (ValueError, TypeError):
            return 0
            
    def _create_instruction_content(self) -> None:
        """Создает содержимое панели инструкции"""
        # Очищаем панель
        for widget in self._instruction_panel.winfo_children():
            widget.destroy()
        
        # Заголовок инструкции
        title_label = ttk.Label(
            self._instruction_panel,
            text="📚 ИНСТРУКЦИЯ ПО РАБОТЕ",
            font=("Segoe UI", 12, "bold"),
            foreground="#2c3e50",
            background="#f9f9f9"
        )
        title_label.pack(anchor="w", pady=(15, 10), padx=15)
        
        # Содержимое инструкции
        instruction_content = """
    Это окно предназначено для сопоставления 
    радиаторов конкурентов с аналогами METEOR.

    🎨 ЦВЕТОВАЯ ИНДИКАЦИЯ СТРОК:

    🟢 ЗЕЛЁНЫЙ (80-100%) — надёжный подбор
    • Авто (по артикулу METEOR) — 100%
    • Автоматический подбор (увер.95%) — 95%
    • Выбрано вручную — 100%

    🟡 ЖЁЛТЫЙ (56-79%) — средняя уверенность
    • Автоматический подбор (распознано) — 75%
    • Авто (специфичный) — 65%
    • Авто (Лидея) — 70%

    🔴 КРАСНЫЙ (25-55%) — низкая уверенность
    • Авто (универсальный) — 50%
    • Авто (шаблон) — 45%

    ⚪ СЕРЫЙ/БЕЛЫЙ (<25%) — подбор не выполнен
    • Ожидает ручного подбора

    🛠️ ОСНОВНЫЕ ДЕЙСТВИЯ:

    1. ВЫБОР АНАЛОГА:
    - Выделите строку в таблице
    - Нажмите кнопку "Выбрать аналог LaggarTT"
    - В открывшемся окне выберите аналог радиатора конкурента

    2. УДАЛЕНИЕ СТРОК:
    - Выделите одну или несколько строк 
    - Нажмите Delete или правый клик → "Удалить строки"
    - Используйте для удаления некорректных записей

    3. ЗАВЕРШЕНИЕ РАБОТЫ:
    - После подбора всех аналогов нажмите 
    "Перенести в матрицу"
    - Данные будут перенесены в основную программу

    💡 ПОДСКАЗКИ:

    • Для выделения нескольких строк используйте:
    - Ctrl+клик - отдельные строки
    - Shift+клик - диапазон строк
    - Ctrl+A - выделить всё

    • Цвет строки показывает уверенность подбора:
    - Чем зеленее — тем надёжнее
    - Чем краснее — тем больше нужно проверить
    """
        
        instruction_text = tk.Text(
            self._instruction_panel,
            wrap="word",
            font=("Segoe UI", 9),
            background="#f9f9f9",
            relief="flat",
            padx=15,
            pady=10,
            height=45
        )
        instruction_text.insert("1.0", instruction_content)
        instruction_text.config(state="disabled")
        instruction_text.pack(fill="both", expand=True, padx=5, pady=5)
        
        # Кнопка скрытия инструкции
        close_btn = ttk.Button(
            self._instruction_panel,
            text="📚 Скрыть инструкцию",
            command=self._toggle_instruction,
            width=25
        )
        close_btn.pack(pady=10)

    def _get_confidence_from_source(self, source: str) -> tuple:
        """
        Извлекает уверенность из строки источника и возвращает (процент, цвет)
        
        Args:
            source: Строка из столбца "Источник"
            
        Returns:
            (confidence, color) где confidence от 0 до 100, color - код цвета для фона
        """
        if not source or pd.isna(source):
            return 0, "#f5f5f5"  # Серый/белый фон
        
        source_str = str(source).strip().lower()
        
        # ========== ПРОВЕРКА НА ВРУЧНОЙ ВЫБОР (100%) ==========
        if any(keyword in source_str for keyword in ['выбрано вручную', 'вручную (обучено)', 'выбрано вручную (обучено)']):
            return 100, "#99ff99"  # Ярко-зелёный
        
        # ========== ПОИСК ЯВНОГО ПРОЦЕНТА В СКОБКАХ ==========
        percent_match = re.search(r'увер\.(\d+)%', source_str)
        if percent_match:
            try:
                confidence = int(percent_match.group(1))
                return self._get_color_by_confidence(confidence)
            except ValueError:
                pass
        
        # ========== ТЕКСТОВЫЕ МЕТКИ ==========
        confidence_map = {
            # 100% - идеальный подбор
            'по артикулу meteor': 100,
            'по артикулу laggartt': 100,
            'авто (по артикулу meteor)': 100,
            
            # 95% - очень высокая уверенность
            'автоматический подбор (увер.95%)': 95,
            'автоматический подбор (увер.94%)': 94,
            'автоматический подбор (увер.93%)': 93,
            'автоматический подбор (увер.92%)': 92,
            'автоматический подбор (увер.91%)': 91,
            'автоматический подбор (увер.90%)': 90,
            
            # 85% - высокая уверенность (обучено)
            'автоматический подбор (обучено)': 85,
            'авто (обучено)': 85,
            
            # 80% - похожий на обученный
            'авто (похожий на обученный)': 80,
            
            # 75% - распознано
            'автоматический подбор (распознано)': 75,
            
            # 70% - Лидея
            'авто (лидея)': 70,
            'автоматический подбор (лидея)': 70,
            
            # 65% - специфичный паттерн
            'авто (специфичный)': 65,
            
            # 60% - общий автоматический
            'автоматический подбор': 60,
            'авто (автоматический)': 60,
            
            # 50% - универсальный паттерн
            'авто (универсальный)': 50,
            'универсальный паттерн': 50,
            
            # 45% - обычный шаблон
            'авто (шаблон)': 45,
            'шаблон': 45,
            
            # 40% - конвертированный паттерн
            'авто (конвертированный)': 40,
            'converted': 40,
            
            # 35% - низкая уверенность
            'низкая уверенность': 35,
            'auto (low)': 35,
            
            # 30% - очень низкая
            'очень низкая уверенность': 30,
            
            # 25% - минимальная
            'минимальная уверенность': 25,
        }
        
        for key, confidence in confidence_map.items():
            if key in source_str:
                return self._get_color_by_confidence(confidence)
        
        # ========== ПОИСК ЧИСЕЛ В ТЕКСТЕ (например "увер.75%") ==========
        numbers = re.findall(r'\b(\d{1,3})\b', source_str)
        for num in numbers:
            try:
                conf = int(num)
                if 0 <= conf <= 100:
                    return self._get_color_by_confidence(conf)
            except ValueError:
                pass
        
        # По умолчанию - низкая уверенность
        return 0, "#f5f5f5"  # Серый/белый фон

    def _get_color_by_confidence(self, confidence: int) -> tuple:
        """
        Возвращает цвет фона для строки на основе процента уверенности
        
        Args:
            confidence: Процент уверенности от 0 до 100
            
        Returns:
            (confidence, color_code) где confidence - исходный процент, color_code - код цвета
        """
        # Ограничиваем диапазон
        confidence = max(0, min(100, confidence))
        
        # Зелёная зона (80-100%) - чем выше процент, тем насыщеннее зелёный
        if confidence >= 96:
            return confidence, "#99ff99"  # Ярко-зелёный
        elif confidence >= 90:
            return confidence, "#b3ffb3"  # Светло-зелёный
        elif confidence >= 85:
            return confidence, "#ccffcc"  # Светло-зелёный светлее
        elif confidence >= 80:
            return confidence, "#e6ffe6"  # Очень светло-зелёный
        
        # Жёлтая зона (56-79%) - чем выше процент, тем ближе к зелёному
        elif confidence >= 76:
            return confidence, "#ffe680"  # Жёлтый
        elif confidence >= 70:
            return confidence, "#fff0b3"  # Светло-жёлтый
        elif confidence >= 60:
            return confidence, "#fff9e6"  # Очень светло-жёлтый
        elif confidence >= 56:
            return confidence, "#fff9e6"  # Очень светло-жёлтый
        
        # Красная зона (25-55%) - чем ниже процент, тем насыщеннее красный
        elif confidence >= 50:
            return confidence, "#ffe6e6"  # Очень светло-красный
        elif confidence >= 40:
            return confidence, "#ffcccc"  # Светло-красный
        elif confidence >= 30:
            return confidence, "#ffb3b3"  # Красный
        elif confidence >= 25:
            return confidence, "#ff9999"  # Ярко-красный
        
        # Серая зона (<25%) - подбор не выполнен
        else:
            return confidence, "#f5f5f5"  # Светло-серый

    def _toggle_instruction(self) -> None:
        """Показывает/скрывает панель инструкции"""
        if not hasattr(self, '_instruction_panel') or not self._instruction_panel.winfo_exists():
            return
        
        if self._instruction_visible:
            self._instruction_panel.place(x=2000, y=0, relheight=1)
            self._toggle_instruction_btn.config(text="📚 Показать инструкцию")
            self._instruction_visible = False
        else:
            main_container = self._instruction_panel.master
            container_width = main_container.winfo_width()
            self._instruction_panel.place(x=container_width-400, y=0, relheight=1)
            self._toggle_instruction_btn.config(text="📚 Скрыть инструкцию")
            self._instruction_visible = True

    def _on_tree_select(self, event) -> None:
        """Обработчик выбора строки в таблице"""
        selected_items = self._correspondence_tree.selection()
        
        if selected_items:
            if len(selected_items) == 1:
                item = selected_items[0]
                values = self._correspondence_tree.item(item, "values")
                name = values[0] if len(values) > 0 else ""
                source = values[4] if len(values) > 4 else ""
                
                # УБРАТЬ ОБРЕЗКУ! Показываем полное название
                self.selection_info.config(
                    text=f"Выделено: {name}"
                )
            else:
                self.selection_info.config(text=f"Выделено строк: {len(selected_items)}")
        else:
            self.selection_info.config(text="Выделите строку для просмотра деталей...")

    def _on_delete_key(self, event) -> None:
        """Обработчик нажатия клавиши Delete"""
        self._delete_selected_rows()
        return "break"

    def _select_all(self, event=None) -> None:
        """Выделяет все строки в таблице"""
        all_items = self._correspondence_tree.get_children()
        if all_items:
            self._correspondence_tree.selection_set(all_items)
        return "break"

    def _show_context_menu(self, event) -> None:
        """Показывает контекстное меню"""
        item = self._correspondence_tree.identify_row(event.y)
        if item:
            # Если кликнули по строке, которая не выделена - выделяем ее
            if item not in self._correspondence_tree.selection():
                self._correspondence_tree.selection_set(item)
            try:
                self.context_menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.context_menu.grab_release()

    def _delete_selected_rows(self) -> None:
        """Удаляет выбранные строки"""
        selected_items = self._correspondence_tree.selection()
        if selected_items:
            if len(selected_items) == 1:
                message = f"Удалить строку?"
            else:
                message = f"Удалить {len(selected_items)} строк?"
            
            if messagebox.askyesno("Подтверждение", message):
                for item in selected_items:
                    self._correspondence_tree.delete(item)
                
                remaining = len(self._correspondence_tree.get_children())
                self.selection_info.config(text=f"Удалено: {len(selected_items)} строк. Осталось: {remaining}")

    def _select_first_row(self) -> None:
        """Выбирает первую строку в таблице"""
        items = self._correspondence_tree.get_children()
        if items:
            self._correspondence_tree.selection_set(items[0])
            self._correspondence_tree.focus(items[0])

    def _on_window_close(self) -> None:
        """Обработчик закрытия окна (крестик или кнопка Закрыть)"""
        # Сохраняем данные...
        if self._correspondence_tree:
            all_items = self._correspondence_tree.get_children()
            correspondence_data = []
            for item in all_items:
                values = self._correspondence_tree.item(item, "values")
                if len(values) < 5:
                    continue
                original_name = values[0]
                try:
                    qty_str = values[1] if len(values) > 1 else "0"
                    qty = self._parse_quantity(qty_str) if qty_str and str(qty_str).strip() else 0
                except (ValueError, TypeError):
                    qty = 0
                meteor_art = values[3] if len(values) > 3 else ""
                meteor_name = values[2] if len(values) > 2 else ""
                source = values[4] if len(values) > 4 else ""
                correspondence_data.append({
                    'Оригинальное наименование': original_name,
                    'Количество': qty,
                    'Наименование LaggarTT': meteor_name,
                    'Артикул LaggarTT': meteor_art,
                    'Источник подбора': source
                })
            if correspondence_data:
                self._saved_correspondence_data = pd.DataFrame(correspondence_data)

        # Закрываем окно
        if self._correspondence_window:
            self._correspondence_window.destroy()
            self._correspondence_window = None
            self._correspondence_tree = None

        # 🔥 Вызываем callback с флагом закрытия пользователем
        if self.matrix_callback:
            self.matrix_callback({
                'correspondence_data': correspondence_data,
                'transferred_count': 0,
                'saved_correspondence_data': self._saved_correspondence_data,
                'final_df': None,
                'closed_by_user': True  # <-- важный флаг
            })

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
        Упрощенная настройка геометрии - гарантирует видимость окна
        """
        # 1. Сначала полностью скрываем окно
        self.root.withdraw()
        # 2. Устанавливаем иконку
        try:
            icon_path = self.app.resource_path("icon.ico")
            self.root.iconbitmap(icon_path)
        except Exception as e:
            print(f"Не удалось установить иконку: {e}")
        # 3. Ждем полного создания интерфейса
        self.root.update_idletasks()
        # 4. Получаем размеры
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        # 5. Рассчитываем размеры окна
        main_frame = self.root.winfo_children()[0]
        required_width = main_frame.winfo_reqwidth()
        required_height = main_frame.winfo_reqheight()
        # Устанавливаем ширину окна равной ширине экрана
        window_width = screen_width
        # Вычисляем высоту окна (добавляем немного для рамок)
        window_height = required_height + 10
        # Ограничиваем максимальную высоту
        max_height = int(screen_height * 0.8)
        if window_height > max_height:
            window_height = max_height
        # 6. Вычисляем позицию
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
        # 7. Устанавливаем геометрию
        self.root.geometry(f"{window_width}x{window_height}+{x}+{y}")
        # 8. Минимальные и максимальные размеры
        self.root.minsize(required_width, required_height)
        self.root.maxsize(screen_width, screen_height)
        # 9. Показываем окно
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
        # Убираем expand=True, чтобы фрейм не растягивался
        main_frame.pack(fill="both", padx=2, pady=2)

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
        Создает контейнер для матрицы радиаторов
        """
        self.app.matrix_container = ttk.Frame(parent)
        # Убираем expand=True
        self.app.matrix_container.pack(fill="x", padx=2, pady=2)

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

class SpecGenerator:
    def __init__(self, main_app):
        """
        Инициализация генератора спецификаций
        
        Args:
            main_app: ссылка на главное приложение для доступа к данным
        """
        self.main_app = main_app
        self.sheets = main_app.sheets
        self.brackets_df = main_app.brackets_df
        self.entry_values = main_app.entry_values
        self.entries = main_app.entries

    def prepare_spec_data(self):
        """
        Подготавливает данные для спецификации
        Возвращает DataFrame с отсортированными данными
        """
        # Сохраняем значение из текущей активной ячейки (если есть)
        if self.main_app.root.focus_get() in self.entries.values():
            for (key, entry) in self.entries.items():
                if entry == self.main_app.root.focus_get():
                    value = entry.get()
                    if value:
                        self.entry_values[key] = value
                    else:
                        self.entry_values.pop(key, None)
                    break
        
        spec_data = []
        radiator_data = []
        bracket_data = []
        brackets_temp = {}
        
        # Получаем ссылку на единый DataFrame радиаторов
        radiators_df = self.main_app.radiators_df
        
        # Обработка радиаторов
        for (key, value) in self.entry_values.items():
            if not value:
                continue
                
            # key может быть (sheet_name, art) или (f"{conn} {type}", art)
            if isinstance(key, tuple) and len(key) == 2:
                sheet_or_conn, art = key
            else:
                continue
                
            # Ищем радиатор по артикулу в едином DataFrame
            mask = radiators_df['Артикул'].astype(str).str.strip() == str(art).strip()
            product_rows = radiators_df[mask]
            
            if product_rows.empty:
                continue
                
            product = product_rows.iloc[0]
            
            try:
                # Получаем значение из entry_values (может быть "1+3")
                raw_value = value
                # Вычисляем сумму только при формировании спецификации
                qty_radiator = self.parse_quantity(raw_value)
                if qty_radiator <= 0:
                    continue
                    
                # Получаем параметры из продукта
                price = float(product['Цена, руб'])
                
                # Получаем скидку из переменной интерфейса
                discount = float(self.main_app.radiator_discount_var.get()) if self.main_app.radiator_discount_var.get() else 0.0
                discounted_price = round(price * (1 - discount / 100), 2)
                total = round(discounted_price * qty_radiator, 2)
                
                # Извлекаем параметры для сортировки из наименования
                name = str(product['Наименование'])
                
                # Извлекаем высоту и длину
                height = 500
                length = 1000
                radiator_type = "10"
                connection_type = "VK"
                
                # Парсим наименование
                parts = name.split('/')
                if len(parts) >= 3:
                    try:
                        # Последняя часть - длина
                        length_part = parts[-1].strip()
                        import re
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
                    except:
                        pass
                
                # Определяем Вид подключения для сортировки
                if 'VK' in name:
                    connection_type = "VK"
                elif 'K-' in name or 'K-Profil' in name:
                    connection_type = "K"
                elif ' la' in name or name.endswith(' la'):
                    connection_type = "VK"
                else:
                    connection_type = "VK"  # По умолчанию
                
                radiator_data.append({
                    "№": len(radiator_data) + 1,
                    "Артикул": str(product['Артикул']).strip(),
                    "Наименование": str(product['Наименование']),
                    "Мощность, Вт": float(product.get('Мощность, Вт', 0)),
                    "Цена, руб (с НДС)": float(price),
                    "Скидка, %": float(discount),
                    "Цена со скидкой, руб (с НДС)": float(discounted_price),
                    "Кол-во": int(qty_radiator),
                    "Сумма, руб (с НДС)": float(total),
                    "ConnectionType": connection_type,  # Для группировки VK/K
                    "RadiatorType": int(radiator_type),  # Тип радиатора (10, 11, 20 и т.д.)
                    "Height": height,  # Высота для сортировки
                    "Length": length  # Длина для сортировки
                })
                
                # Обработка кронштейнов (только если не добавлены в предпросмотре)
                if self.main_app.bracket_var.get() != "Без кронштейнов" and not hasattr(self.main_app, 'preview_brackets_added'):
                    brackets = self.calculate_brackets(
                        radiator_type=radiator_type,
                        length=length,
                        height=height,
                        bracket_type=self.main_app.bracket_var.get(),
                        qty_radiator=qty_radiator
                    )
                    for art_bracket, qty_bracket in brackets:
                        mask_bracket = self.brackets_df['Артикул'] == art_bracket
                        bracket_info = self.brackets_df.loc[mask_bracket]
                        if bracket_info.empty:
                            continue
                        key = art_bracket.strip()
                        if key not in brackets_temp:
                            brackets_temp[key] = {
                                "Артикул": art_bracket,
                                "Наименование": str(bracket_info.iloc[0]['Наименование']),
                                "Цена, руб (с НДС)": float(bracket_info.iloc[0]['Цена, руб']),
                                "Кол-во": 0,
                                "Сумма, руб (с НДС)": 0.0
                            }
                        price_bracket = float(bracket_info.iloc[0]['Цена, руб'])
                        # Получаем скидку на кронштейны из переменной интерфейса
                        discount_bracket = float(self.main_app.bracket_discount_var.get()) if self.main_app.bracket_discount_var.get() else 0.0
                        discounted_price_bracket = round(price_bracket * (1 - discount_bracket / 100), 2)
                        qty_total = qty_bracket
                        brackets_temp[key]["Кол-во"] += int(qty_total)
                        brackets_temp[key]["Сумма, руб (с НДС)"] += round(discounted_price_bracket * qty_total, 2)
                        
            except Exception as e:
                import traceback
                print(f"[ERROR] Ошибка в данных радиатора {product.get('Артикул', '')}: {str(e)}")
                traceback.print_exc()
                messagebox.showerror("Ошибка", f"Ошибка в данных радиатора: {str(e)}")
                return None
        
        # Формирование данных кронштейнов
        if brackets_temp:
            for b in brackets_temp.values():
                bracket_discount = float(self.main_app.bracket_discount_var.get()) if self.main_app.bracket_discount_var.get() else 0.0
                price_with_discount = round(float(b["Цена, руб (с НДС)"]) * (1 - bracket_discount / 100), 2)
                bracket_data.append({
                    "№": len(radiator_data) + len(bracket_data) + 1,
                    "Артикул": str(b["Артикул"]),
                    "Наименование": str(b["Наименование"]),
                    "Мощность, Вт": 0.0,
                    "Цена, руб (с НДС)": float(b["Цена, руб (с НДС)"]),
                    "Скидка, %": float(bracket_discount),
                    "Цена со скидкой, руб (с НДС)": float(price_with_discount),
                    "Кол-во": int(b["Кол-во"]),
                    "Сумма, руб (с НДС)": float(b["Сумма, руб (с НДС)"]),
                    "ConnectionType": "Bracket"  # Для кронштейнов
                })
        
        # Если нет данных, возвращаем None
        if not radiator_data and not bracket_data:
            messagebox.showwarning("Пусто", "Нет данных для формирования спецификации")
            return None
        
        # Сортировка радиаторов
        if radiator_data:
            radiator_data_sorted = sorted(
                radiator_data, 
                key=lambda x: (
                    0 if x["ConnectionType"] == "VK" else 1,  # Сначала VK, потом K
                    x["RadiatorType"],  # Затем по типу радиатора (10, 11, 20...)
                    x["Height"],  # Затем по высоте
                    x["Length"]  # Затем по длине
                )
            )
            
            # Обновляем номера после сортировки
            for i, item in enumerate(radiator_data_sorted, 1):
                item["№"] = i
        else:
            radiator_data_sorted = []
        
        # Объединение данных (отсортированные радиаторы + кронштейны)
        combined_data = radiator_data_sorted + bracket_data
        
        # Создание DataFrame (удаляем временные поля для сортировки)
        df = pd.DataFrame(
            combined_data,
            columns=[
                "№", "Артикул", "Наименование", "Мощность, Вт",
                "Цена, руб (с НДС)", "Скидка, %",
                "Цена со скидкой, руб (с НДС)", "Кол-во",
                "Сумма, руб (с НДС)"
            ]
        )
        return df

    def save_excel_spec(self, spec_data, path, correspondence_data=None):
        """Сохраняет спецификацию в Excel с сортировкой по типоразмеру"""
        # Создаем книгу и лист
        wb = Workbook()
        ws = wb.active
        ws.title = "Спецификация"
        
        # Стили оформления
        header_font = Font(name='Calibri', size=11, bold=True)
        data_font = Font(name='Calibri', size=11)
        bold_font = Font(name='Calibri', size=11, bold=True)
        alignment_center = Alignment(horizontal='center', vertical='center')
        alignment_left = Alignment(horizontal='left', vertical='center')
        thin_border = Border(
            left=Side(style='thin'), 
            right=Side(style='thin'),
            top=Side(style='thin'), 
            bottom=Side(style='thin')
        )
        # Стиль для денежных значений (2 знака после запятой)
        money_style = numbers.FORMAT_NUMBER_COMMA_SEPARATED1
        
        # Заголовки столбцов
        headers = [
            "№", "Артикул", "Наименование", "Мощность, Вт",
            "Цена, руб (с НДС)", "Скидка, %", 
            "Цена со скидкой, руб (с НДС)", "Кол-во", 
            "Сумма, руб (с НДС)"
        ]
        ws.append(headers)
        
        # Применяем стили к заголовкам
        for col in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col)
            cell.font = header_font
            cell.alignment = alignment_center
            cell.border = thin_border
        
        # Разделяем радиаторы и кронштейны
        radiator_data = []
        bracket_data = []
        for _, row in spec_data.iterrows():
            if "Кронштейн" in str(row["Наименование"]):
                bracket_data.append(row)
            else:
                radiator_data.append(row)
        
        # Функция для извлечения параметров сортировки из наименования
        def get_sort_key(row):
            name = str(row["Наименование"])
            # Определяем тип подключения
            connection_type = 0 if "VK" in name else 1  # Сначала VK, потом K
            # Извлекаем тип радиатора (10, 11, 20 и т.д.)
            radiator_type = 0
            if "тип 10" in name: radiator_type = 10
            elif "тип 11" in name: radiator_type = 11
            elif "тип 20" in name: radiator_type = 20
            elif "тип 21" in name: radiator_type = 21
            elif "тип 22" in name: radiator_type = 22
            elif "тип 30" in name: radiator_type = 30
            elif "тип 33" in name: radiator_type = 33
            # Извлекаем высоту и длину
            parts = name.split('/')
            height = int(parts[-2].replace('мм', '').strip())
            length = int(parts[-1].replace('мм', '').strip().split()[0])
            return (connection_type, radiator_type, height, length)
        
        # Сортировка радиаторов
        radiator_data_sorted = sorted(radiator_data, key=get_sort_key)
        
        # Объединение данных (отсортированные радиаторы + кронштейны)
        combined_data = radiator_data_sorted + bracket_data
        
        # Заполняем Excel
        for i, row in enumerate(combined_data, 2):  # Начинаем с 2 строки
            # Для кронштейнов заменяем 0 на пустую строку в столбце мощности
            power_value = "" if "Кронштейн" in str(row["Наименование"]) else row["Мощность, Вт"]
            ws.append([
                i-1,  # №
                str(row["Артикул"]),  # Артикул как строка
                row["Наименование"],
                power_value,
                float(row['Цена, руб (с НДС)']),
                float(row['Скидка, %']),
                float(row['Цена со скидкой, руб (с НДС)']),
                int(row['Кол-во']),
                float(row['Сумма, руб (с НДС)'])
            ])
            
            # Форматируем строки данных
            for col in range(1, len(headers) + 1):
                cell = ws.cell(row=i, column=col)
                cell.font = data_font
                cell.border = thin_border
                # Устанавливаем числовые форматы
                if col in [5, 7, 9]:  # Столбцы с ценами и суммами
                    cell.number_format = money_style
                    cell.alignment = alignment_center
                elif col == 4:  # Столбец "Мощность, Вт" - центрируем
                    cell.alignment = alignment_center
                elif col in [1, 6, 8]:  # Другие числовые столбцы
                    cell.alignment = alignment_center
                else:
                    cell.alignment = alignment_left
        
        # Добавляем итоговую строку
        total_row = len(combined_data) + 2
        total_sum = spec_data["Сумма, руб (с НДС)"].sum()
        total_qty_radiators = sum(spec_data.query("Наименование.str.contains('Радиатор')")["Кол-во"].apply(self.parse_quantity))
        total_qty_brackets = sum(spec_data.query("Наименование.str.contains('Кронштейн')")["Кол-во"].apply(self.parse_quantity))
        ws.append(["Итого", "", "", "", "", "", "", f"{total_qty_radiators}/{total_qty_brackets}", total_sum])
        
        # Форматируем итоговую строку
        for col in range(1, len(headers) + 1):
            cell = ws.cell(row=total_row, column=col)
            cell.font = bold_font
            cell.border = thin_border
            cell.alignment = alignment_center
            if col in [5, 7, 9]:  # Форматируем денежные столбцы
                cell.number_format = money_style
        
        # Добавляем вес и объем
        total_weight, total_volume = self.calculate_total_weight_and_volume(spec_data)
        
        # Пустая строка
        ws.append([])
        
        # Строка с весом
        ws.append([f"Суммарный вес радиаторов без учета упаковки и кронштейнов- {total_weight} кг."])
        ws.merge_cells(start_row=total_row + 2, start_column=1, end_row=total_row + 2, end_column=9)
        cell = ws.cell(row=total_row + 2, column=1)
        cell.font = Font(name='Calibri', size=11)
        cell.alignment = alignment_left
        
        # Строка с объемом
        ws.append([f"Суммарный объем радиаторов без учета упаковки и кронштейнов- {total_volume} м3."])
        ws.merge_cells(start_row=total_row + 3, start_column=1, end_row=total_row + 3, end_column=9)
        cell = ws.cell(row=total_row + 3, column=1)
        cell.font = Font(name='Calibri', size=11)
        cell.alignment = alignment_left
        
        # Пустая строка перед фразой
        ws.append([])
        # Фраза с заглавной буквы, используя заголовок главного окна
        program_name = self.main_app.root.title()  # <-- вызов как функции!
        ws.append([f"Подготовлено в программе - {program_name}"])
        ws.merge_cells(start_row=total_row + 5, start_column=1, end_row=total_row + 5, end_column=9)
        cell = ws.cell(row=total_row + 5, column=1)
        # Применяем курсив и темно-серый цвет
        cell.font = Font(name='Calibri', size=11, italic=True, color="595959")
        cell.alignment = alignment_left

        # Настраиваем ширину столбцов для основного листа
        column_widths = {
            'A': 5,    # №
            'B': 12,   # Артикул
            'C': 60,   # Наименование
            'D': 15,   # Мощность
            'E': 20,   # Цена
            'F': 10,   # Скидка
            'G': 30,   # Цена со скидкой
            'H': 10,   # Кол-во
            'I': 20    # Сумма
        }
        for col, width in column_widths.items():
            ws.column_dimensions[col].width = width
        
        # Добавляем лист с таблицей соответствия, если есть данные
        if correspondence_data is not None and not correspondence_data.empty:
            ws_corr = wb.create_sheet("Таблица соответствия")
            
            # ========== ИЗМЕНЕНИЕ: ПРЕОБРАЗУЕМ ДАННЫЕ ==========
            processed_data = []
            for _, row in correspondence_data.iterrows():
                # Получаем артикул LaggarTT
                meteor_art = str(row.get('Артикул LaggarTT', '')).strip()
                
                # Ищем мощность по артикулу в sheets
                power_value = ""
                if meteor_art:
                    power_value = self._find_power_by_article(meteor_art)
                
                # Создаем новую строку с мощностью вместо источника
                processed_data.append({
                    'Оригинальное наименование': row.get('Оригинальное наименование', ''),
                    'Количество': row.get('Количество', 0),
                    'Наименование LaggarTT': row.get('Наименование LaggarTT', ''),
                    'Артикул LaggarTT': meteor_art,
                    'Мощность, Вт': power_value  # <-- вместо Источник подбора
                })
            
            # Заголовки для таблицы соответствия
            corr_headers = [
                'Оригинальное наименование', 
                'Количество', 
                'Наименование LaggarTT', 
                'Артикул LaggarTT', 
                'Мощность, Вт'  # <-- изменили заголовок
            ]
            ws_corr.append(corr_headers)
            
            # Применяем стили к заголовкам
            for col in range(1, len(corr_headers) + 1):
                cell = ws_corr.cell(row=1, column=col)
                cell.font = header_font
                cell.alignment = alignment_center
                cell.border = thin_border
            
            # Заполняем данные
            for i, row_data in enumerate(processed_data, 2):  # Начинаем с 2 строки
                ws_corr.append([
                    row_data['Оригинальное наименование'],
                    row_data['Количество'],
                    row_data['Наименование LaggarTT'],
                    row_data['Артикул LaggarTT'],
                    row_data['Мощность, Вт']
                ])
                
                # Форматируем строки данных
                for col in range(1, len(corr_headers) + 1):
                    cell = ws_corr.cell(row=i, column=col)
                    cell.font = data_font
                    cell.border = thin_border
                    # Центрируем только столбцы "Количество" и "Мощность, Вт"
                    if col in [2, 5]:  # Количество и Мощность, Вт
                        cell.alignment = alignment_center
                    else:
                        cell.alignment = alignment_left
            
            # Автоподбор ширины столбцов для листа соответствия
            for col_idx, column_name in enumerate(corr_headers, 1):
                max_length = len(str(column_name))  # Начинаем с длины заголовка
                column_letter = get_column_letter(col_idx)
                # Ищем максимальную длину содержимого в столбце
                for row in ws_corr.iter_rows(min_col=col_idx, max_col=col_idx):
                    for cell in row:
                        try:
                            cell_length = len(str(cell.value))
                            if cell_length > max_length:
                                max_length = cell_length
                        except:
                            pass
                # Устанавливаем ширину с небольшим запасом
                adjusted_width = (max_length + 2) * 1.2
                ws_corr.column_dimensions[column_letter].width = adjusted_width
        
        # Сохраняем файл
        wb.save(path)

    def generate_spec(self, file_type="excel", tree=None):
        """Генерирует итоговую спецификацию"""
        # Получаем текущие данные спецификации
        if hasattr(self.main_app, '_current_spec_data') and self.main_app._current_spec_data is not None:
            spec_data = self.main_app._current_spec_data
        else:
            # Иначе готовим данные как обычно
            spec_data = self.prepare_spec_data()
            
        if spec_data is None or spec_data.empty:
            messagebox.showwarning("Пусто", "Нет данных для сохранения")
            return
            
        if file_type == "excel":
            try:
                file_name = "Расчёт стоимости.xlsx"
                temp_dir = tempfile.gettempdir()
                
                # Генерируем уникальное имя файла, если файл уже существует
                counter = 1
                base_name = "Расчёт стоимости"
                file_path = os.path.join(temp_dir, f"{base_name}.xlsx")
                while os.path.exists(file_path):
                    file_path = os.path.join(temp_dir, f"{base_name}_{counter}.xlsx")
                    counter += 1
                    if counter > 100000000000:  # Защита от бесконечного цикла
                        raise Exception("Не удалось создать уникальное имя файла")

                # Получаем данные таблицы соответствия
                correspondence_data = None
                if hasattr(self.main_app, 'get_correspondence_data_as_df'):
                    correspondence_data = self.main_app.get_correspondence_data_as_df()

                # Сохраняем спецификацию с (возможно) таблицей соответствия
                self.save_excel_spec(spec_data, file_path, correspondence_data)

                # Попытка открыть файл с обработкой возможных ошибок
                try:
                    self.main_app.open_file_default_app(file_path)
                except Exception as open_error:
                    # Если не удалось открыть, предлагаем пользователю открыть вручную
                    if messagebox.askyesno(
                        "Ошибка открытия",
                        f"Не удалось автоматически открыть файл: {str(open_error)}\n"
                        f"Файл сохранен по пути: {file_path}\n\n"
                        "Хотите открыть его вручную?"):
                        try:
                            os.startfile(os.path.dirname(file_path))
                        except:
                            messagebox.showinfo(
                                "Информация",
                                f"Файл сохранен по пути: {file_path}\n"
                                "Откройте его вручную."
                            )
                            
            except Exception as e:
                messagebox.showerror("Ошибка", f"Ошибка при создании Excel: {str(e)}")
                import traceback
                traceback.print_exc()
                
        elif file_type == "csv":
            file_path = tk.filedialog.asksaveasfilename(
                defaultextension=".csv",
                filetypes=[("CSV Files", "*.csv")],
                title="Сохранить как CSV"
            )
            if not file_path:
                return
            try:
                df = pd.DataFrame({
                    "Артикул": spec_data["Артикул"],
                    "Кол-во": spec_data["Кол-во"]
                })
                df.to_csv(file_path, index=False, sep=';', encoding='utf-8-sig')
                messagebox.showinfo("Успех", f"CSV сохранен:\n{file_path}")
            except Exception as e:
                messagebox.showerror("Ошибка", f"Ошибка сохранения CSV:\n{str(e)}")

    def calculate_total_weight_and_volume(self, spec_data):
        """
        Рассчитывает общий вес и объем радиаторов (без учета кронштейнов)
        """
        total_weight = 0.0
        total_volume = 0.0
        # Перебираем все строки в спецификации
        for index, row in spec_data.iterrows():
            # Пропускаем строку "Итого" и кронштейны
            if row["№"] == "Итого" or "Кронштейн" in str(row["Наименование"]):
                continue
            # Получаем артикул и количество
            art = str(row["Артикул"]).strip()
            qty = int(row["Кол-во"])
            # Ищем радиатор в едином DataFrame
            mask = self.main_app.radiators_df['Артикул'].astype(str).str.strip() == art
            product = self.main_app.radiators_df[mask]
            if not product.empty:
                # Суммируем вес и объем
                total_weight += float(product.iloc[0]["Вес, кг"]) * qty
                total_volume += float(product.iloc[0]["Объем, м3"]) * qty
        # Округляем значения как в образце
        return round(total_weight, 1), round(total_volume, 3)

    def calculate_totals(self, spec_data):
        """Рассчитывает общие вес и объем (альтернативная версия)"""
        total_weight = 0.0
        total_volume = 0.0
        for _, row in spec_data.iterrows():
            art = str(row['Артикул']).strip()
            qty = int(row['Кол-во'])
            mask = self.main_app.radiators_df['Артикул'].astype(str).str.strip() == art
            product = self.main_app.radiators_df[mask]
            if not product.empty:
                total_weight += float(product.iloc[0]['Вес, кг']) * qty
                total_volume += float(product.iloc[0]['Объем, м3']) * qty
        return float(total_weight), float(total_volume)

    def format_power(self, power_w):
        """
        Форматирует мощность с автоматическим выбором единиц измерения
        """
        try:
            power_w = float(power_w)
            if power_w >= 1_000_000:
                power_value = power_w / 1_000_000
                return f"{round(power_value, 3)} МВт"
            elif power_w >= 1_000:
                power_value = power_w / 1_000
                return f"{round(power_value, 3)} кВт"
            else:
                return f"{round(power_w, 2)} Вт"
        except (ValueError, TypeError):
            return f"{power_w} Вт"

    def format_weight(self, weight_kg):
        """Форматирует вес с автоматическим выбором единиц измерения"""
        if weight_kg >= 1000:
            return f"{weight_kg / 1000:.3f} т"
        else:
            return f"{weight_kg:.3f} кг"

    def parse_quantity(self, value):
        """
        Преобразует значение в целое число (количество радиаторов).
        Берёт ТОЛЬКО ПЕРВОЕ ЦЕЛОЕ ЧИСЛО в ячейке.
        """
        if not value or pd.isna(value) or value == "":
            return 0
        
        str_value = str(value).strip()
        
        # ========== 1. ОБРАБОТКА СЛОЖЕНИЯ (1+2) ==========
        if '+' in str_value:
            parts = str_value.split('+')
            total = 0
            for part in parts:
                part = part.strip()
                if not part:
                    continue
                first_int = self._extract_first_integer(part)
                if first_int > 0:
                    total += first_int
            return total
        
        # ========== 2. ОБРАБОТКА ОДИНОЧНОГО ЗНАЧЕНИЯ ==========
        return self._extract_first_integer(str_value)
    
    def _extract_first_integer(self, text: str) -> int:
        """
        Извлекает ПЕРВОЕ ЦЕЛОЕ ЧИСЛО из строки.
        """
        if not text:
            return 0
        
        # Ищем первое число
        match = re.search(r'(\d+[.,]?\d*)', text)
        if not match:
            return 0
        
        number_str = match.group(1)
        
        # Заменяем запятую на точку
        number_str = number_str.replace(',', '.')
        
        try:
            float_val = float(number_str)
            
            # Проверяем, является ли число целым
            if abs(float_val - round(float_val)) < 0.0001:
                result = int(round(float_val))
                return result
            else:
                return 0
        except (ValueError, TypeError):
            return 0

    def calculate_brackets(self, radiator_type, length, height, bracket_type, qty_radiator=1):
        """
        Рассчитывает необходимые кронштейны для радиатора
        с учётом матрицы подбора (хардкод)
        
        Args:
            radiator_type: тип радиатора (10, 11, 20, 21, 22, 30, 33)
            length: длина радиатора в мм
            height: высота радиатора в мм
            bracket_type: тип кронштейнов ("Настенные кронштейны" или "Напольные кронштейны")
            qty_radiator: количество радиаторов
            
        Returns:
            список кортежей (артикул, количество)
        """
        brackets = []
        
        # Приводим к нужному формату
        rad_type = str(radiator_type).strip()
        
        # ========== НАСТЕННЫЕ КРОНШТЕЙНЫ ==========
        if bracket_type == "Настенные кронштейны":
            
            # ----- Тип 10 -----
            if rad_type == "10":
                # Определяем артикул по высоте
                art_map = {
                    300: "К15Н.3100",
                    400: "К15Н.4100",
                    500: "К15Н.5100",
                    600: "К15Н.6100",
                    900: "К15Н.9100"
                }
                
                if height in art_map:
                    art = art_map[height]
                    # Определяем количество по длине
                    if 400 <= length <= 1600:
                        qty = 2
                    elif 1700 <= length <= 2500:
                        qty = 3
                    elif 2600 <= length <= 3000:
                        qty = 4
                    else:
                        qty = 0
                    
                    if qty > 0:
                        brackets.append((art, qty * qty_radiator))
            
            # ----- Тип 11 -----
            elif rad_type == "11":
                # Всегда левый и правый кронштейны
                brackets.append(("К9.2L", 2 * qty_radiator))
                brackets.append(("К9.2R", 2 * qty_radiator))
                
                # Дополнительный средний кронштейн для длинных радиаторов (1700-3000)
                if 1700 <= length <= 3000:
                    brackets.append(("К9.3-40", 1 * qty_radiator))
            
            # ----- Типы 20, 30 -----
            elif rad_type in ["20", "30"]:
                # Определяем артикул по высоте
                art_map = {
                    300: "К15Н.3",
                    400: "К15Н.4",
                    500: "К15Н.5",
                    600: "К15Н.6",
                    900: "К15Н.9"
                }
                
                if height in art_map:
                    art = art_map[height]
                    # Определяем количество по длине
                    if 400 <= length <= 1600:
                        qty = 2
                    elif 1700 <= length <= 2500:
                        qty = 3
                    elif 2600 <= length <= 3000:
                        qty = 4
                    else:
                        qty = 0
                    
                    if qty > 0:
                        brackets.append((art, qty * qty_radiator))
            
            # ----- Типы 21, 22, 33 -----
            elif rad_type in ["21", "22", "33"]:
                # Определяем артикул по высоте
                art_map = {
                    300: "К15.4300",
                    400: "К15.4400",
                    500: "К15.4500",
                    600: "К15.4600",
                    900: "К15.4900"
                }
                
                if height in art_map:
                    art = art_map[height]
                    # Определяем количество по длине
                    if 400 <= length <= 1600:
                        qty = 2
                    elif 1700 <= length <= 2500:
                        qty = 3
                    elif 2600 <= length <= 3000:
                        qty = 4
                    else:
                        qty = 0
                    
                    if qty > 0:
                        brackets.append((art, qty * qty_radiator))
        
        # ========== НАПОЛЬНЫЕ КРОНШТЕЙНЫ ==========
        elif bracket_type == "Напольные кронштейны":
            
            # ----- Тип 10 -----
            if rad_type == "10":
                # Определяем основной артикул по высоте
                if height in [300, 400]:
                    main_art = "КНС470"
                elif height in [500, 600, 900]:
                    main_art = "КНС4100"
                else:
                    main_art = None
                
                if main_art:
                    # Всегда 2 основных кронштейна
                    brackets.append((main_art, 2 * qty_radiator))
                    
                    # Дополнительный кронштейн для длинных радиаторов (1700-3000)
                    if 1700 <= length <= 3000:
                        brackets.append(("КНС430", 1 * qty_radiator))
            
            # ----- Тип 11 -----
            elif rad_type == "11":
                # Определяем основной артикул по высоте
                if height in [300, 400]:
                    main_art = "КНС450"
                elif height in [500, 600]:
                    main_art = "КНС470"
                elif height == 900:
                    main_art = "КНС4100"
                else:
                    main_art = None
                
                if main_art:
                    # Всегда 2 основных кронштейна
                    brackets.append((main_art, 2 * qty_radiator))
                    
                    # Дополнительный кронштейн для длинных радиаторов (1700-3000)
                    if 1700 <= length <= 3000:
                        brackets.append(("КНС430", 1 * qty_radiator))
            
            # ----- Тип 21 -----
            elif rad_type == "21":
                # Определяем артикул по высоте
                if height in [300, 400]:
                    art = "КНС650"
                elif height in [500, 600]:
                    art = "КНС670"
                elif height == 900:
                    art = "КНС6100"
                else:
                    art = None
                
                if art:
                    # Определяем количество по длине
                    if 400 <= length <= 1100:
                        qty = 2
                    elif 1200 <= length <= 1600:
                        qty = 3
                    elif 1700 <= length <= 2400:
                        qty = 4
                    elif 2500 <= length <= 3000:
                        qty = 5
                    else:
                        qty = 0
                    
                    if qty > 0:
                        brackets.append((art, qty * qty_radiator))
            
            # ----- Типы 20, 22, 30, 33 -----
            elif rad_type in ["20", "22", "30", "33"]:
                # Определяем артикул по высоте
                if height in [300, 400]:
                    art = "КНС550"
                elif height in [500, 600]:
                    art = "КНС570"
                elif height == 900:
                    art = "КНС5100"
                else:
                    art = None
                
                if art:
                    # Определяем количество по длине
                    if 400 <= length <= 1100:
                        qty = 2
                    elif 1100 <= length <= 1600:
                        qty = 3
                    elif 1700 <= length <= 2400:
                        qty = 4
                    elif 2500 <= length <= 3000:
                        qty = 5
                    else:
                        qty = 0
                    
                    if qty > 0:
                        brackets.append((art, qty * qty_radiator))
        
        return brackets

    def calculate_total_power(self, spec_data):
        """Рассчитывает суммарную мощность (Вт) с учетом количества"""
        total_power = 0.0
        for index, row in spec_data.iterrows():
            # Пропуск итоговой строки
            if row["№"] == "Итого":
                continue
            # Получение значений из строки
            power_str = str(row["Мощность, Вт"]).strip()
            qty = row["Кол-во"]
            try:
                # Конвертация мощности в число
                power = float(power_str) if power_str not in ['', 'nan', 'None'] else 0.0
                # Расчет и суммирование
                if power >= 0 and qty >= 0:
                    total_power += power * qty
                else:
                    print(f"Некорректные значения в строке {index}: мощность={power}, количество={qty}")
            except ValueError:
                print(f"Ошибка конвертации мощности в строке {index}: '{power_str}'")
            except TypeError:
                print(f"Неправильный тип данных в строке {index}")
        return round(total_power, 2)

    def _find_power_by_article(self, article):
        """Находит мощность радиатора по артикулу в едином DataFrame"""
        if not article or not hasattr(self.main_app, 'radiators_df'):
            return ""
        
        article_str = str(article).strip()
        
        # Ищем в едином DataFrame
        mask = self.main_app.radiators_df['Артикул'].astype(str).str.strip() == article_str
        product = self.main_app.radiators_df[mask]
        
        if not product.empty:
            # Получаем мощность
            if 'Мощность, Вт' in product.columns:
                power = product.iloc[0]['Мощность, Вт']
            elif 'Мощность' in product.columns:
                power = product.iloc[0]['Мощность']
            else:
                return ""
            
            # Форматируем значение
            try:
                if pd.isna(power):
                    return ""
                return float(power)
            except (ValueError, TypeError):
                return str(power) if not pd.isna(power) else ""
        
        return ""  # Не найдено

    def copy_column(self, spec_data, column_name):
        """Копирует данные столбца в буфер обмена, исключая итоговую строку"""
        try:
            # Фильтрация данных (исключаем строку "Итого")
            filtered_data = spec_data[spec_data["№"] != "Итого"]
            # Проверка наличия столбца
            if column_name not in filtered_data.columns:
                raise ValueError(f"Столбец {column_name} не найден")
            # Преобразование данных в строки
            data_to_copy = filtered_data[column_name].astype(str)
            # Удаление пробелов и пустых значений
            cleaned_data = data_to_copy.str.strip().replace('nan', '')
            # Копирование в буфер через переносы строк
            pyperclip.copy('\n'.join(cleaned_data))
        except KeyError as ke:
            print(f"Ошибка ключа: {str(ke)}")
        except ValueError as ve:
            print(f"Ошибка значения: {str(ve)}")
        except Exception as e:
            print(f"Общая ошибка копирования: {str(e)}")

    def copy_articul_column(self, spec_data):
        """Копирование только столбца 'Артикул' (без итоговой строки)"""
        try:
            filtered_data = spec_data[spec_data["№"] != "Итого"]
            articuls = filtered_data["Артикул"].astype(str)
            cleaned_articuls = articuls.str.strip().replace('nan', '')
            pyperclip.copy('\n'.join(cleaned_articuls))
            # Переводим окно предпросмотра на задний план и активируем главное окно
            if hasattr(self.main_app, '_preview_window') and self.main_app._preview_window.winfo_exists():
                self.main_app._preview_window.lower()
                self.main_app.root.attributes('-topmost', True)
                self.main_app.root.focus_force()
                self.main_app.root.attributes('-topmost', False)
        except Exception as e:
            print(f"Ошибка копирования артикулов: {str(e)}")

    def copy_quantity_column(self, spec_data):
        """Копирование только столбца 'Кол-во' (без итоговой строки)"""
        try:
            filtered_data = spec_data[spec_data["№"] != "Итого"]
            quantities = filtered_data["Кол-во"].astype(str)
            cleaned_quantities = quantities.str.strip().replace('nan', '')
            pyperclip.copy('\n'.join(cleaned_quantities))
            # Переводим окно предпросмотра на задний план и активируем главное окно
            if hasattr(self.main_app, '_preview_window') and self.main_app._preview_window.winfo_exists():
                self.main_app._preview_window.lower()
                self.main_app.root.attributes('-topmost', True)
                self.main_app.root.focus_force()
                self.main_app.root.attributes('-topmost', False)
        except Exception as e:
            print(f"Ошибка копирования количества: {str(e)}")

    def update_footer_labels(self, spec_data):
        """
        Возвращает словарь с текстами итоговых меток.
        Не влияет на UI напрямую.
        """
        total_power = self.calculate_total_power(spec_data)
        total_weight, total_volume = self.calculate_totals(spec_data)
        return {
            "power": self.format_power(total_power),
            "weight": self.format_weight(total_weight),
            "volume": f"{total_volume:.5f} м³"
        }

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
        if getattr(sys, 'frozen', False):
            # Работаем из EXE
            base_path = os.path.dirname(sys.executable)
        else:
            # Работаем из скрипта
            base_path = os.path.dirname(__file__)
        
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
                    progress = self.ProgressDialog(self.root, "Загрузка PDF", "Начинаю анализ PDF-файла...")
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
                        progress = self.ProgressDialog(self.root, "Обработка PDF", 
                                                    f"Обработка {len(pages_to_process)} страниц...")
                    else:
                        # Обрабатываем все страницы (мало страниц)
                        pages_to_process = None
                        # Создаем прогресс-бар
                        progress = self.ProgressDialog(self.root, "Загрузка PDF", "Начинаю анализ PDF-файла...")
                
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
            if getattr(sys, 'frozen', False):
                base_path = os.path.dirname(sys.executable)
            else:
                base_path = os.path.dirname(__file__)
            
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
            if getattr(sys, 'frozen', False):
                base_path = os.path.dirname(sys.executable)
            else:
                base_path = os.path.dirname(__file__)
            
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
    
    class ProgressDialog:
        def __init__(self, parent, title="Загрузка...", message="Пожалуйста, подождите..."):
            self.dialog = tk.Toplevel(parent)
            self.dialog.title(title)
            self.dialog.resizable(False, False)
            self.dialog.transient(parent)
            self.dialog.grab_set()

            # Центрируем на экране
            screen_width = parent.winfo_screenwidth()
            screen_height = parent.winfo_screenheight()
            x = (screen_width - 400) // 2
            y = (screen_height - 120) // 2
            self.dialog.geometry(f"400x120+{x}+{y}")

            self.label = ttk.Label(self.dialog, text=message, wraplength=380)
            self.label.pack(pady=10)

            self.progress = ttk.Progressbar(self.dialog, mode='determinate', length=360)
            self.progress.pack(padx=20, pady=(0, 10))

            self.dialog.protocol("WM_DELETE_WINDOW", lambda: None)
            self.dialog.update_idletasks()

        def update(self, percent: int, message: str):
            self.progress['value'] = percent
            self.label.config(text=message)
            self.dialog.update_idletasks()

        def close(self):
            self.dialog.destroy()


# ==============================================================================
# ТОЧКА ВХОДА В ПРИЛОЖЕНИЕ
# ==============================================================================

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