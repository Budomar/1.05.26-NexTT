"""
spec_normalizer.py - Модуль для нормализации и распознавания названий радиаторов
Версия: 3.1 (добавлен парсинг Oasis Pro и аналогов PN/PB)
"""

import re
from typing import Dict, Optional, Tuple, List, Any
from itertools import permutations


class ParsedRadiator:
    """Результат парсинга названия радиатора"""
    def __init__(self):
        self.recognized = False
        self.connection = "VK-правое"   # по умолчанию
        self.rad_type = "10"
        self.height = None
        self.length = None
        self.confidence = 0.0           # уверенность в распознавании (0..1)
        self.source = ""                # "lidea", "kermi", "oasis", "universal"
        self.brand = ""
        self.warnings = []
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'recognized': self.recognized,
            'connection': self.connection,
            'type': self.rad_type,
            'height': self.height,
            'length': self.length,
            'confidence': self.confidence,
            'source': self.source,
            'brand': self.brand,
            'warnings': self.warnings
        }


class SpecNormalizer:
    """
    УНИВЕРСАЛЬНЫЙ ВСЕЯДНЫЙ НОРМАЛИЗАТОР названий радиаторов.
    Версия 3.1 - добавлен парсинг форматов PN/PB (Oasis Pro).
    """
    
    VALID_TYPES = {'10', '11', '12', '20', '21', '22', '30', '33'}
    VALID_HEIGHTS = [300, 400, 500, 600, 900]
    VALID_LENGTHS = set(range(400, 3100, 100))
    
    # Маппинг нестандартных высот
    HEIGHT_MAPPING = {
        200: 300, 250: 300, 305: 300, 350: 400,
        450: 500, 505: 500, 550: 600, 650: 600,
        700: 600, 750: 900, 800: 900, 1000: 900,
    }
    
    # Ключевые слова для определения подключения
    LOWER_KEYWORDS = [
        'нижн', 'донное', 'vk', 'vc', 'cv', 'universal', 'ventil',
        'ftv', 'fkv', 'profil-v', 'pn', 'ov', 'valve', 'нижним', 'нижнее',
        'нижний', 'v11', 'v12', 'v21', 'v22', 'v33', 'v20', 'v30',
    ]
    
    SIDE_KEYWORDS = [
        'боков', 'боковое', 'k', 'pb', 'oc', 'fko', 'fto',
        'profil-k', 'classic', 'k-profil', 'compact c',
        'k11', 'k12', 'k21', 'k22', 'k33', 'k20', 'k30',
    ]
    
    LEFT_KEYWORDS = ['лево', 'лев', ' l ', '-l', ' l,', ' la', '-la',
                     'ls', 'left', 'слева', 'левое', 'левой']
    
    RIGHT_KEYWORDS = ['право', 'прав', ' r ', '-r', ' r,', ' ra', '-ra',
                      're', 'right', 'справа', 'правое', 'правой']
    
    KNOWN_BRANDS = ['kermi', 'kermy', 'purmo', 'buderus', 'royal thermo',
                    'royalthermo', 'evra', 'oasis', 'prado', 'korado',
                    'valfex', 'rommer', 'lemax', 'stelrad', 'ferroli',
                    'ruterm', 'forte', 'terma', 'korad', 'hiterm',
                    'vogel', 'radson', 'hitachi', 'lidea']
    
    def __init__(self, debug: bool = False):
        self.debug = debug
    
    def _log(self, message: str):
        if self.debug:
            print(f"[SpecNormalizer] {message}")
    
    # ========================================================================
    # ОСНОВНОЙ МЕТОД
    # ========================================================================
    
    def normalize_and_extract(self, name: str) -> ParsedRadiator:
        """
        Основной метод парсинга. Перебирает все стратегии и возвращает
        лучший результат.
        """
        result = ParsedRadiator()
        if not name or not isinstance(name, str):
            return result
        
        original = name
        processed = self._preprocess(name)
        
        # Стратегия 1: Специализированные парсеры (Oasis Pro PN/PB)
        oasis = self._parse_oasis_pro(processed)
        if oasis and oasis.recognized:
            self._log(f"Распознан Oasis Pro: {oasis.to_dict()}")
            return self._validate_and_fix(oasis, original)
        
        # Стратегия 2: Специализированные парсеры (Лидея)
        lidea = self._parse_lidea(processed)
        if lidea and lidea.recognized:
            return self._validate_and_fix(lidea, original)
        
        # Стратегия 3: Универсальный поиск триплета чисел
        best = self._parse_universal_v2(processed, original)
        if best and best.recognized:
            return self._validate_and_fix(best, original)
        
        # Стратегия 4: Запасной поиск двух чисел
        fallback = self._parse_height_length_only(processed, original)
        if fallback and fallback.recognized:
            return self._validate_and_fix(fallback, original)
        
        return result
    
    # ========================================================================
    # ПРЕДОБРАБОТКА
    # ========================================================================
    
    def _preprocess(self, text: str) -> str:
        """Предобработка текста"""
        if not text:
            return ""
        
        processed = text.lower().strip()
        
        # Заменяем специальные символы
        replacements = [
            ('ё', 'е'), ('—', '-'), ('–', '-'), ('_', ' '), ('\\', '/'),
            ('х', 'x'), ('Х', 'x'), ('×', 'x'),
        ]
        for old, new in replacements:
            processed = processed.replace(old, new)
        
        # ========== НОВОЕ: Нормализуем Kermi форматы ==========
        # FTV 11 500/1200 → FTV 11 500 1200
        # FK0 22 500/1000 → FK0 22 500 1000
        processed = re.sub(r'(\d{3,4})\s*/\s*(\d{3,4})', r'\1 \2', processed)
        
        # ========== НОВОЕ: Нормализуем Oasis Pro форматы ==========
        # PB 22-4-04 → PB 22 4 04
        # PN 33-5-09 → PN 33 5 09
        processed = re.sub(r'\b(pn|pb)\s+(\d{1,2})\s*[\-\s]\s*(\d{1,2})\s*[\-\s]\s*(\d{1,2})\b',
                          r'\1 \2 \3 \4', processed, flags=re.IGNORECASE)
        
        # Удаляем мусорные фразы (но не числа!)
        garbage_phrases = [
            r'радиатор\s+стальной\s+панельный',
            r'радиатор\s+стальной',
            r'стальной\s+панельный\s+радиатор',
            r'панельный\s+радиатор',
            r'радиатор\s+отопления',
            r'радиатор\s+',
            r'\(боковое подключение\)',
            r'\(донное подключение\)',
            r'\(нижнее подключение\)',
            r'с гладкой поверхностью',
            r'подключение справа',
            r'подключение слева',
        ]
        for phrase in garbage_phrases:
            processed = re.sub(phrase, ' ', processed, flags=re.IGNORECASE)
        
        # Нормализуем пробелы
        processed = re.sub(r'\s+', ' ', processed).strip()
        # Заменяем запятые в числах на точки
        processed = re.sub(r'(\d),(\d)', r'\1.\2', processed)
        # Убираем мусорные символы по краям
        processed = processed.strip('.,;:!?()[]{}"\'-')
        
        return processed
    
    # ========================================================================
    # ПАРСИНГ OASIS PRO (PN/PB)
    # ========================================================================
    
    def _parse_oasis_pro(self, text: str) -> Optional[ParsedRadiator]:
        """
        Парсинг формата Oasis Pro:
        «Oasis Pro» PB 22-4-04 (0,75 кВт)
        «Oasis Pro» PN 22-4-10 (1,88 кВт)
        и других с префиксами PN/PB.
        """
        # Ищем общий паттерн для Oasis Pro
        pattern = r'(oasis\s*pro).*?(pn|pb)\s+(\d{1,2})\s*[\-\s]\s*(\d{1,2})\s*[\-\s]\s*(\d{1,2})'
        match = re.search(pattern, text, re.IGNORECASE)
        
        if not match:
            # Пробуем без "Oasis Pro" — просто PN/PB
            pattern = r'\b(pn|pb)\s+(\d{1,2})\s*[\-\s]\s*(\d{1,2})\s*[\-\s]\s*(\d{1,2})\b'
            match = re.search(pattern, text, re.IGNORECASE)
        
        if not match:
            return None
        
        try:
            # Извлекаем группы
            if 'oasis' in text.lower():
                prefix = match.group(2).lower()  # pn или pb
                rad_type = match.group(3)
                height_code = match.group(4)
                length_code = match.group(5)
            else:
                prefix = match.group(1).lower()
                rad_type = match.group(2)
                height_code = match.group(3)
                length_code = match.group(4)
            
            # Определяем подключение: PN = нижнее, PB = боковое
            if prefix == 'pn':
                connection = 'VK-правое'
            elif prefix == 'pb':
                connection = 'K-боковое'
            else:
                return None
            
            # Высота: код → мм (4 → 400, 5 → 500, 6 → 600, 9 → 900)
            height_map = {
                '3': 300, '4': 400, '5': 500, '6': 600, '9': 900,
                '03': 300, '04': 400, '05': 500, '06': 600, '09': 900
            }
            height = height_map.get(height_code)
            if not height:
                try:
                    h = int(height_code) * 100
                    if h in self.VALID_HEIGHTS:
                        height = h
                    else:
                        return None
                except ValueError:
                    return None
            
            # Длина: код → мм (04 → 400, 10 → 1000, 15 → 1500)
            try:
                length = int(length_code) * 100
                if length < 400 or length > 3000:
                    return None
            except ValueError:
                return None
            
            result = ParsedRadiator()
            result.recognized = True
            result.connection = connection
            result.rad_type = rad_type
            result.height = height
            result.length = length
            result.confidence = 0.95
            result.source = "oasis_pro"
            result.brand = "oasis"
            
            self._log(f"Oasis Pro: {prefix} тип={rad_type} выс={height} дл={length}")
            return result
            
        except Exception as e:
            self._log(f"Ошибка парсинга Oasis Pro: {e}")
            return None
    
    # ========================================================================
    # ВАЛИДАЦИЯ И ИСПРАВЛЕНИЕ
    # ========================================================================
    
    def _validate_and_fix(self, result: ParsedRadiator, original: str) -> ParsedRadiator:
        """Проверяет и исправляет результат"""
        original_lower = original.lower()
        
        # Определяем бренд
        for brand in self.KNOWN_BRANDS:
            if brand in original_lower:
                result.brand = brand
                break
        
        # Спецправило Kermi: тип 12 → 21
        if result.brand == 'kermi' and result.rad_type == '12':
            result.rad_type = '21'
            result.warnings.append("Kermi тип 12 преобразован в 21")
        
        # Универсальные типы 20/21/22 с VK-левым → VK-правое
        if result.connection == "VK-левое" and result.rad_type in ('20', '21', '22'):
            result.connection = "VK-правое"
            result.warnings.append(
                f"Тип {result.rad_type} универсальный симметричный, "
                f"переключено с VK-левого на VK-правое"
            )
            self._log(f"VK-левое → VK-правое для универсального типа {result.rad_type}")
        
        # Приводим нестандартную высоту
        if result.height is not None and result.height not in self.VALID_HEIGHTS:
            new_height = self._find_closest_height(result.height)
            if new_height != result.height:
                result.warnings.append(f"Высота {result.height} → {new_height}")
                result.height = new_height
        
        # Проверяем валидность типа
        if result.rad_type not in self.VALID_TYPES:
            result.recognized = False
            result.warnings.append(f"Невалидный тип: {result.rad_type}")
            return result
        
        # Проверяем валидность длины
        if result.length is not None and result.length not in self.VALID_LENGTHS:
            rounded = round(result.length / 100) * 100
            if 400 <= rounded <= 3000:
                result.warnings.append(f"Длина {result.length} → {rounded}")
                result.length = rounded
            else:
                result.recognized = False
                result.warnings.append(f"Невалидная длина: {result.length}")
                return result
        
        return result
    
    def _find_closest_height(self, height: int) -> int:
        """
        Находит ближайшую стандартную высоту.
        Добавлена автокоррекция опечаток: 30→300, 50→500 и т.д.
        """
        # Явный маппинг для опечаток
        typo_mapping = {
            30: 300,
            40: 400,
            50: 500,
            60: 600,
            90: 900,
        }
        
        if height in typo_mapping:
            return typo_mapping[height]
        
        if height in self.HEIGHT_MAPPING:
            return self.HEIGHT_MAPPING[height]
        
        return min(self.VALID_HEIGHTS, key=lambda h: abs(h - height))
    
    # ========================================================================
    # ПАРСИНГ ЛИДЕИ
    # ========================================================================
    
    def _parse_lidea(self, text: str) -> Optional[ParsedRadiator]:
        """Парсинг Лидеи: ЛК 11-504, ЛУ 33-516"""
        pattern = r'(л[кkуy])\s*(\d{2})[\-\s]*(\d{3,5})'
        match = re.search(pattern, text, re.IGNORECASE)
        if not match:
            return None
        
        try:
            conn_code = match.group(1).lower()
            rad_type = match.group(2)
            raw_code = match.group(3)
            
            code_digits = re.sub(r'\D', '', raw_code)
            if not code_digits:
                return None
            
            if len(code_digits) >= 4:
                first_digit = int(code_digits[0])
                last_digits = int(code_digits[1:])
            elif len(code_digits) == 3:
                first_digit = int(code_digits[0])
                last_digits = int(code_digits[1:])
            else:
                return None
            
            height_map = {3: 300, 4: 400, 5: 500, 6: 600, 9: 900}
            height = height_map.get(first_digit)
            if not height:
                return None
            
            length = last_digits * 100
            if length > 3000:
                length = int(code_digits[-2:]) * 100 if len(code_digits) >= 2 else length
            
            if conn_code in ['лк', 'lk']:
                connection = 'K-боковое'
            else:
                connection = 'VK-правое'
            
            result = ParsedRadiator()
            result.recognized = True
            result.connection = connection
            result.rad_type = rad_type
            result.height = height
            result.length = length if 400 <= length <= 3000 else 1000
            result.confidence = 0.85
            result.source = "lidea"
            result.brand = "lidea"
            
            return result
            
        except Exception as e:
            self._log(f"Ошибка парсинга Лидеи: {e}")
            return None
    
    # ========================================================================
    # УНИВЕРСАЛЬНЫЙ ПАРСЕР
    # ========================================================================
    
    def _parse_universal_v2(self, text: str, original: str = None) -> Optional[ParsedRadiator]:
        """Универсальный парсер для любых форматов"""
        numbers = re.findall(r'\b(\d{2,4})\b', text)
        if not numbers or len(numbers) < 2:
            return None
        
        search_text = (original or text).lower()
        best_result = None
        best_score = 0
        candidates = []
        
        if len(numbers) >= 3:
            for perm in permutations(numbers[:6], 3):
                candidates.append(perm)
        elif len(numbers) == 2:
            candidates.append(('10', numbers[0], numbers[1]))
            candidates.append(('22', numbers[0], numbers[1]))
        
        for candidate in candidates:
            p1, p2, p3 = candidate
            result = self._try_match_triplet(p1, p2, p3, search_text)
            if result and result.recognized:
                score = result.confidence
                if score > best_score:
                    best_score = score
                    best_result = result
        
        if best_result:
            return best_result
        
        if len(numbers) >= 2:
            return self._parse_height_length_only(text, original)
        
        return None
    
    def _try_match_triplet(self, a: str, b: str, c: str, search_text: str) -> Optional[ParsedRadiator]:
        """Пытается сопоставить три числа как (тип, высота, длина)"""
        assignments = [
            (a, b, c), (a, c, b), (b, a, c),
            (b, c, a), (c, a, b), (c, b, a),
        ]
        
        for type_str, h_str, l_str in assignments:
            if type_str not in self.VALID_TYPES:
                continue
            
            try:
                height = int(h_str)
                length = int(l_str)
            except ValueError:
                continue
            
            if height not in self.VALID_HEIGHTS and height not in self.HEIGHT_MAPPING:
                continue
            
            if length not in self.VALID_LENGTHS:
                rounded = round(length / 100) * 100
                if 400 <= rounded <= 3000:
                    length = rounded
                else:
                    continue
            
            connection, confidence = self._determine_connection_and_side(search_text)
            
            result = ParsedRadiator()
            result.recognized = True
            result.connection = connection
            result.rad_type = type_str
            result.height = height
            result.length = length
            result.confidence = confidence
            result.source = "universal"
            
            return result
        
        return None
    
    def _parse_height_length_only(self, text: str, original: str = None) -> Optional[ParsedRadiator]:
        """Запасной парсер: высота x длина"""
        search_text = (original or text).lower()
        
        patterns = [
            r'(\d{3,4})\s*[xх]\s*(\d{3,4})',
            r'(\d{3,4})\s*/\s*(\d{3,4})',
            r'(\d{3,4})\s*-\s*(\d{3,4})',
            r'высот[аой]\s*(\d{3,4}).*?длин[аой]\s*(\d{3,4})',
            r'h\s*[=:]\s*(\d{3,4}).*?l\s*[=:]\s*(\d{3,4})',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, search_text, re.IGNORECASE)
            if match:
                try:
                    h1, h2 = int(match.group(1)), int(match.group(2))
                    
                    if h1 in self.VALID_HEIGHTS or h1 in self.HEIGHT_MAPPING:
                        height, length = h1, h2
                    elif h2 in self.VALID_HEIGHTS or h2 in self.HEIGHT_MAPPING:
                        height, length = h2, h1
                    else:
                        if h1 < h2:
                            height, length = h1, h2
                        else:
                            height, length = h2, h1
                    
                    if length < 400 or length > 3000:
                        continue
                    
                    rad_type = self._guess_type_from_context(search_text)
                    connection, confidence = self._determine_connection_and_side(search_text)
                    
                    result = ParsedRadiator()
                    result.recognized = True
                    result.connection = connection
                    result.rad_type = rad_type
                    result.height = height
                    result.length = length
                    result.confidence = confidence * 0.9
                    result.source = "universal_2d"
                    
                    return result
                    
                except (ValueError, IndexError):
                    continue
        
        return None
    
    def _guess_type_from_context(self, text: str) -> str:
        """Угадывает тип радиатора из контекста"""
        type_match = re.search(r'(?:тип|type)\s*(\d{1,2})', text, re.IGNORECASE)
        if type_match:
            t = type_match.group(1)
            if t in self.VALID_TYPES:
                return t
        
        prefix_match = re.search(r'\b([kcvp])\s*(\d{2})\b', text, re.IGNORECASE)
        if prefix_match:
            t = prefix_match.group(2)
            if t in self.VALID_TYPES:
                return t
        
        return '22'
    
    # ========================================================================
    # ОПРЕДЕЛЕНИЕ ПОДКЛЮЧЕНИЯ И СТОРОНЫ
    # ========================================================================
    
    def _determine_connection_and_side(self, text: str) -> Tuple[str, float]:
        """Определяет подключение и сторону по ключевым словам"""
        lower_score = 0
        side_score = 0
        
        for kw in self.LOWER_KEYWORDS:
            if kw in ['k11', 'k12', 'k21', 'k22', 'k33', 'k20', 'k30',
                       'v11', 'v12', 'v21', 'v22', 'v33', 'v20', 'v30']:
                if re.search(r'\b' + kw + r'\b', text):
                    if kw.startswith('v'):
                        lower_score += 3
                    elif kw.startswith('k'):
                        side_score += 3
            elif kw in ['k', 'vk', 'vc', 'cv']:
                if re.search(r'\b' + kw + r'[\-\s]', text) or re.search(r'[\-\s]' + kw + r'\b', text):
                    if kw in ['vk', 'vc', 'cv']:
                        lower_score += 2
                    elif kw == 'k':
                        side_score += 1
            else:
                if kw in text:
                    if kw in self.LOWER_KEYWORDS:
                        lower_score += 1
                    if kw in self.SIDE_KEYWORDS:
                        side_score += 1
        
        for kw in self.SIDE_KEYWORDS:
            if kw not in self.LOWER_KEYWORDS:
                if kw in ['k11', 'k12', 'k21', 'k22', 'k33', 'k20', 'k30']:
                    continue
                if kw in ['k', 'pb', 'oc']:
                    if re.search(r'\b' + kw + r'[\-\s]', text) or re.search(r'[\-\s]' + kw + r'\b', text):
                        side_score += 2
                else:
                    if kw in text:
                        side_score += 1
        
        is_left = False
        is_right = False
        
        for kw in self.LEFT_KEYWORDS:
            if kw.strip() in [' l ', ' la', '-l', '-la']:
                if re.search(kw.replace(' ', r'\s*'), text):
                    is_left = True
                    break
            elif kw in text:
                is_left = True
                break
        
        for kw in self.RIGHT_KEYWORDS:
            if kw.strip() in [' r ', ' ra', '-r', '-ra']:
                if re.search(kw.replace(' ', r'\s*'), text):
                    is_right = True
                    break
            elif kw in text:
                is_right = True
                break
        
        if lower_score > side_score:
            base_connection = "VK"
        elif side_score > lower_score:
            base_connection = "K"
        else:
            base_connection = "VK"
        
        if base_connection == "K":
            connection = "K-боковое"
        else:
            if is_left and not is_right:
                connection = "VK-левое"
            else:
                connection = "VK-правое"
        
        confidence = 0.65
        total_score = lower_score + side_score
        if total_score >= 4:
            confidence += 0.15
        if total_score >= 6:
            confidence += 0.10
        if is_left or is_right:
            confidence += 0.05
        
        for brand in self.KNOWN_BRANDS:
            if brand in text:
                confidence += 0.05
                break
        
        return connection, min(confidence, 1.0)