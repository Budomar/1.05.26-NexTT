"""Шаблоны соответствия названий конкурентов (patterns.json)."""
import json
import os
import re
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional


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

