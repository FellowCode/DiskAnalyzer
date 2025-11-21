import os
import sys
import json
import sqlite3
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Callable, Optional
import tempfile
import re
import traceback
from datetime import datetime
from .plugin_base import PluginBase, ALL_SCAN_TYPES


class BrowserHistoryPlugin(PluginBase):
    """Плагин для поиска и извлечения истории браузеров в указанных путях."""
    def __init__(self) -> None:
        self._last_error: Optional[str] = None
    
    # Известные браузеры и пути к их профилям
    BROWSER_PATTERNS = {
        'Chrome': {
            'windows': [
                r'AppData\Local\Google\Chrome\User Data',
                r'AppData\Local\Chromium\User Data',
            ],
            'mac': [
                '~/Library/Application Support/Google/Chrome',
                '~/Library/Application Support/Chromium',
            ],
            'linux': [
                '~/.config/google-chrome',
                '~/.config/chromium',
            ],
            'db_files': ['History', 'Bookmarks'],
            'table_name': 'urls'
        },
        'Firefox': {
            'windows': [
                r'AppData\Roaming\Mozilla\Firefox\Profiles',
            ],
            'mac': [
                '~/Library/Application Support/Firefox/Profiles',
            ],
            'linux': [
                '~/.mozilla/firefox',
            ],
            'db_files': ['places.sqlite'],
            'table_name': 'moz_historyvisits'
        },
        'Edge': {
            'windows': [
                r'AppData\Local\Microsoft\Edge\User Data',
            ],
            'mac': [
                '~/Library/Application Support/Microsoft Edge',
            ],
            'linux': [
                '~/.config/microsoft-edge',
            ],
            'db_files': ['History'],
            'table_name': 'urls'
        },
        'Opera': {
            'windows': [
                r'AppData\Roaming\Opera Software\Opera Stable',
            ],
            'mac': [
                '~/Library/Application Support/Opera',
            ],
            'linux': [
                '~/.config/opera',
            ],
            'db_files': ['History'],
            'table_name': 'urls'
        },
        'Brave': {
            'windows': [
                r'AppData\Local\BraveSoftware\Brave-Browser\User Data',
            ],
            'mac': [
                '~/Library/Application Support/BraveSoftware/Brave-Browser',
            ],
            'linux': [
                '~/.config/BraveSoftware/Brave-Browser',
            ],
            'db_files': ['History'],
            'table_name': 'urls'
        },
    }
    
    @property
    def name(self) -> str:
        return "browser_history"
    
    @property
    def verbose_name(self) -> str:
        return "История"
    
    @property
    def tab_icon(self) -> str:
        return "history"
    
    @property
    def allowed_scan_types(self) -> Iterable[str]:
        return ALL_SCAN_TYPES
    
    def get_results_content(self, data: Any, page: Optional[Any] = None):
        """Возвращает Flet UI для отображения истории браузеров в виде таблицы."""
        try:
            import flet as ft
        except ImportError:
            return None

        entries = data
        error_message = self._last_error
        if isinstance(data, dict):
            error_message = error_message or data.get("error")
            entries = data.get("items", [])

        if error_message:
            return ft.Column([
                ft.Text("Плагин истории", size=16, weight=ft.FontWeight.BOLD),
                ft.Text("Сканирование завершилось с ошибкой", size=12),
                ft.Text(str(error_message), size=12, color=ft.Colors.RED, selectable=True),
            ])

        if not entries or not isinstance(entries, list):
            return ft.Text("Нет результатов", size=14)

        if len(entries) == 0:
            return ft.Text("История браузеров не найдена", size=14)
        
        # Создаем контейнер с таблицей
        column = ft.Column(scroll="auto")
        
        # Информация о количестве записей
        column.controls.append(
            ft.Text(f"Найдено записей истории: {len(entries)}", size=14, weight=ft.FontWeight.BOLD)
        )
        column.controls.append(ft.Divider())
        
        # Заголовок таблицы
        header_row = ft.Row([
            ft.Text("Browser", weight=ft.FontWeight.BOLD, size=11, expand=2),
            ft.Text("URL", weight=ft.FontWeight.BOLD, size=11, expand=4),
            ft.Text("Title", weight=ft.FontWeight.BOLD, size=11, expand=3),
            ft.Text("Visits", weight=ft.FontWeight.BOLD, size=11, expand=1, text_align=ft.TextAlign.CENTER),
            ft.Text("Last Visit", weight=ft.FontWeight.BOLD, size=11, expand=2),
        ])
        column.controls.append(header_row)
        column.controls.append(ft.Divider(height=1))
        
        # Добавляем строки данных (максимум 20 для производительности)
        for item in entries[:20]:
            try:
                url = item.get('url', '')
                # Обрезаем очень длинные URL
                if len(url) > 150:
                    url_display = url[:150] + "..."
                else:
                    url_display = url
                
                title = item.get('title', '')
                if len(title) > 80:
                    title_display = title[:80] + "..."
                else:
                    title_display = title
                
                row = ft.Row([
                    ft.Text(item.get('browser', 'Unknown'), size=10, expand=2, selectable=True),
                    ft.Text(url_display, size=10, expand=4, selectable=True),
                    ft.Text(title_display, size=10, expand=3, selectable=True),
                    ft.Text(str(item.get('visit_count', 0)), size=10, expand=1, text_align=ft.TextAlign.CENTER),
                    ft.Text(item.get('visit_date', ''), size=10, expand=2, selectable=True),
                ])
                column.controls.append(row)
            except Exception as e:
                print(f"Error adding row: {e}")
        
        # Показываем если есть еще записи
        if len(entries) > 20:
            column.controls.append(
            ft.Text(f"... и ещё {len(entries) - 20} записей", size=10, color=ft.Colors.GREY_500)
            )
        
        return column
    
    def scan(self, search_paths: Iterable[str], progress_callback: Callable[[str, int], None] | None = None) -> Any:
        """Сканирует браузеры в указанных корневых путях на наличие истории."""

        self._last_error = None
        try:
            return self._scan_internal(search_paths, progress_callback)
        except Exception as exc:
            self._handle_unexpected_error("Сканирование истории", exc, progress_callback)
            return []

    def _scan_internal(
        self,
        search_paths: Iterable[str],
        progress_callback: Callable[[str, int], None] | None,
    ) -> list:
        if progress_callback:
            progress_callback("Инициализация сканирования...", 0)

        all_history_entries = []

        # Конвертируем в список для обработки
        search_paths_list = list(search_paths)

        if progress_callback:
            progress_callback(f"Поиск браузеров в {len(search_paths_list)} путях...", 5)

        # Поиск браузеров во всех переданных корневых путях
        browser_profiles = self._find_browser_profiles(search_paths_list, progress_callback)

        if progress_callback:
            progress_callback(f"Найдено браузеров: {len(browser_profiles)}", 20)

        if not browser_profiles:
            if progress_callback:
                progress_callback("Браузеры не найдены", 100)
            return []

        # Извлекаем историю из найденных браузеров
        total_profiles = len(browser_profiles)

        for i, (browser_name, profile_path) in enumerate(browser_profiles.items()):
            try:
                if progress_callback:
                    # Более плавное заполнение с 20% до 95%
                    progress = 20 + int((i / max(total_profiles, 1)) * 75)
                    progress_callback(f"Извлечение истории {browser_name} ({i + 1}/{total_profiles})...", progress)

                history_entries = self._extract_history(browser_name, profile_path, progress_callback)

                # Добавляем название браузера к каждой записи
                for entry in history_entries:
                    entry['browser'] = self._get_browser_display_name(browser_name)
                    entry['browser_profile'] = profile_path

                all_history_entries.extend(history_entries)

                if progress_callback:
                    total_entries = len(all_history_entries)
                    progress = 20 + int((i / max(total_profiles, 1)) * 75)
                    progress_callback(f"Извлечено записей: {total_entries} из {browser_name}", progress)
            except Exception as e:
                print(f"Error extracting history from {browser_name}: {e}")

        if progress_callback:
            progress_callback(f"Завершено. Найдено {len(all_history_entries)} записей", 100)

        return all_history_entries
    
    def _find_browser_profiles(self, search_paths: list, progress_callback: Optional[Callable] = None) -> dict:
        """Находит профили браузеров в переданных путях."""
        os_key = self._detect_os_key()
        profiles = self._collect_profiles_from_patterns(search_paths, os_key, progress_callback)
        if profiles:
            return profiles
        # Fallback to legacy deep scan if nothing was located via patterns
        return self._legacy_browser_scan(search_paths, progress_callback)

    def _detect_os_key(self) -> str:
        if os.name == 'nt':
            return 'windows'
        if os.name == 'posix':
            return 'mac' if 'darwin' in sys.platform else 'linux'
        return 'windows'

    def _collect_profiles_from_patterns(self, search_paths: list, os_key: str, progress_callback: Optional[Callable]) -> dict:
        browser_profiles: dict[str, str] = {}
        found_count: defaultdict[str, int] = defaultdict(int)
        seen_paths: set[str] = set()

        for search_idx, search_path in enumerate(search_paths):
            base_path = Path(search_path).expanduser()
            if not base_path.exists():
                continue

            if progress_callback:
                progress_callback(f"Проверка известных путей ({search_idx + 1}/{len(search_paths)})...", 5)

            for browser_name, cfg in self.BROWSER_PATTERNS.items():
                candidate_roots = cfg.get(os_key, [])
                if not candidate_roots:
                    continue

                for relative in candidate_roots:
                    abs_path = self._resolve_browser_path(base_path, relative)
                    if not abs_path or not abs_path.exists():
                        continue

                    for profile_dir in self._iter_profile_directories(abs_path, cfg.get('db_files', [])):
                        normalized = os.path.normpath(str(profile_dir))
                        if normalized in seen_paths:
                            continue

                        profile_key = f"{browser_name}_{found_count[browser_name]}"
                        browser_profiles[profile_key] = normalized
                        found_count[browser_name] += 1
                        seen_paths.add(normalized)

                        if progress_callback:
                            progress_callback(f"Найден браузер: {profile_key}", 12)

        return browser_profiles

    def _resolve_browser_path(self, base_path: Path, relative: str) -> Optional[Path]:
        if not relative:
            return base_path

        rel_path = Path(relative).expanduser()
        if rel_path.is_absolute():
            return rel_path

        try:
            return (base_path / rel_path).expanduser()
        except Exception:
            return None

    def _iter_profile_directories(self, root_path: Path, db_files: list[str]):
        def has_required_file(path: Path) -> bool:
            if not db_files:
                return False
            for db_name in db_files:
                if (path / db_name).exists():
                    return True
            return False

        try:
            root_path = Path(root_path)
            if not root_path.exists():
                return

            if has_required_file(root_path):
                yield root_path

            for child in root_path.iterdir():
                if child.is_dir() and has_required_file(child):
                    yield child
        except Exception:
            return

    def _legacy_browser_scan(self, search_paths: list, progress_callback: Optional[Callable]) -> dict:
        browser_profiles = {}
        found_count = {}

        for search_idx, search_path in enumerate(search_paths):
            if not os.path.exists(search_path):
                continue

            if progress_callback:
                progress_callback(f"Глубокое сканирование пути {search_idx + 1}/{len(search_paths)}...", 5)

            for root, dirs, files in os.walk(search_path):
                depth = root[len(search_path):].count(os.sep)
                if depth > 6:
                    dirs.clear()
                    continue

                if 'History' in files:
                    try:
                        table_names = self._get_table_names(os.path.join(root, 'History'))
                        if 'urls' in table_names or not table_names:
                            path_upper = root.upper()
                            if 'CHROME' in path_upper:
                                browser_name = 'Chrome'
                            elif 'EDGE' in path_upper or 'MICROSOFT-EDGE' in path_upper:
                                browser_name = 'Edge'
                            elif 'BRAVE' in path_upper or 'BRAVESOFTWARE' in path_upper:
                                browser_name = 'Brave'
                            elif 'OPERA' in path_upper:
                                browser_name = 'Opera'
                            else:
                                browser_name = 'Chromium-based'

                            counter = found_count.get(browser_name, 0)
                            profile_key = f"{browser_name}_{counter}"
                            browser_profiles[profile_key] = root
                            found_count[browser_name] = counter + 1

                            if progress_callback:
                                progress_callback(f"Найден браузер: {profile_key}", 12)
                    except Exception:
                        pass

                if 'places.sqlite' in files:
                    try:
                        counter = found_count.get('Firefox', 0)
                        profile_key = f"Firefox_{counter}"
                        browser_profiles[profile_key] = root
                        found_count['Firefox'] = counter + 1
                    except Exception:
                        pass

        return browser_profiles
    
    def _get_table_names(self, db_path: str) -> list:
        """Получает список таблиц в БД."""
        try:
            # Используем timeout для БД, которая может быть заблокирована
            conn = sqlite3.connect(db_path, timeout=2)
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tables = [row[0] for row in cursor.fetchall()]
            conn.close()
            return tables
        except Exception as e:
            if "database is locked" not in str(e):
                print(f"Error reading tables from {db_path}: {e}")
            return []
    
    
    def _get_browser_display_name(self, profile_key: str) -> str:
        """Извлекает название браузера из ключа профиля."""
        # profile_key формата: "Chrome_0", "Firefox_1", и т.д.
        browser_name = profile_key.rsplit('_', 1)[0]
        return browser_name
    
    def _extract_history(self, browser_name: str, profile_path: str, progress_callback: Optional[Callable] = None) -> list:
        """Извлекает историю из профиля браузера."""
        history_entries = []
        
        try:
            if progress_callback:
                progress_callback(f"Подготовка {browser_name}...", 0)
            
            if 'Chrome' in browser_name or 'Chromium' in browser_name or 'Edge' in browser_name or 'Brave' in browser_name:
                history_entries = self._extract_chrome_history(profile_path, progress_callback)
            elif 'Firefox' in browser_name:
                history_entries = self._extract_firefox_history(profile_path, progress_callback)
            elif 'Opera' in browser_name:
                history_entries = self._extract_opera_history(profile_path, progress_callback)
            
            if progress_callback and history_entries:
                progress_callback(f"Извлечено {len(history_entries)} записей из {browser_name}", 100)
        except Exception as e:
            print(f"Error extracting history: {e}")
        
        return history_entries
    
    def _extract_chrome_history(self, profile_path: str, progress_callback: Optional[Callable] = None) -> list:
        """Извлекает историю из Chrome/Chromium/Edge/Brave."""
        history_entries = []
        
        history_db = os.path.join(profile_path, 'History')
        if not os.path.exists(history_db):
            print(f"History DB not found at: {history_db}")
            return history_entries
        
        try:
            if progress_callback:
                progress_callback("Копирование БД браузера...", 10)
            
            # Делаем копию БД, так как она может быть заблокирована
            with tempfile.NamedTemporaryFile(delete=False, suffix='.db') as tmp:
                tmp_path = tmp.name
            shutil.copy2(history_db, tmp_path)
            
            if progress_callback:
                progress_callback("Открытие БД...", 20)
            
            conn = sqlite3.connect(tmp_path, timeout=5)
            cursor = conn.cursor()
            
            # Chrome хранит время в микросекундах с 1601 года
            # Преобразуем в Unix timestamp
            try:
                if progress_callback:
                    progress_callback("Чтение таблицы истории...", 30)
                
                # Проверяем, есть ли колонки в таблице
                cursor.execute("PRAGMA table_info(urls)")
                columns = [row[1] for row in cursor.fetchall()]
                
                # Составляем запрос в зависимости от доступных колонок
                if 'url' in columns and 'last_visit_time' in columns:
                    query = '''
                        SELECT url, title, visit_count, last_visit_time 
                        FROM urls 
                        WHERE url IS NOT NULL AND url != ''
                        ORDER BY last_visit_time DESC 
                        LIMIT 500
                    '''
                elif 'url' in columns:
                    query = '''
                        SELECT url, title, visit_count, 0 as last_visit_time
                        FROM urls 
                        WHERE url IS NOT NULL AND url != ''
                        LIMIT 500
                    '''
                else:
                    print(f"Expected columns not found in urls table")
                    conn.close()
                    if os.path.exists(tmp_path):
                        os.unlink(tmp_path)
                    return history_entries
                
                if progress_callback:
                    progress_callback("Выполнение запроса...", 40)
                
                cursor.execute(query)
                rows = cursor.fetchall()
                total_rows = len(rows)
                
                for idx, row in enumerate(rows):
                    try:
                        url, title, visit_count, last_visit_time = row
                        # Преобразуем время Chrome в обычный формат
                        timestamp = self._convert_chrome_timestamp(last_visit_time)
                        history_entries.append({
                            'url': url,
                            'title': title or '',
                            'visit_count': visit_count or 0,
                            'last_visit': timestamp,
                            'visit_date': timestamp,
                        })
                        
                        # Обновляем прогресс каждые 50 записей
                        if progress_callback and idx % 50 == 0:
                            progress = 40 + int((idx / max(total_rows, 1)) * 50)
                            progress_callback(f"Обработано {idx}/{total_rows} записей...", progress)
                    except Exception as e:
                        print(f"Error processing entry: {e}")
                
                if progress_callback:
                    progress_callback(f"Завершено: {len(history_entries)} записей", 100)
            except sqlite3.OperationalError as e:
                if "database is locked" not in str(e):
                    print(f"SQL Error in Chrome history: {e}")
                try:
                    cursor.execute("SELECT * FROM urls LIMIT 1")
                    print(f"URLs table accessible")
                except Exception as e2:
                    print(f"Cannot access urls table: {e2}")
            
            conn.close()
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except Exception as e:
            if "database is locked" not in str(e):
                print(f"Error extracting Chrome history: {e}")
            import traceback
            traceback.print_exc()
        
        return history_entries
    
    def _extract_firefox_history(self, profile_path: str, progress_callback: Optional[Callable] = None) -> list:
        """Извлекает историю из Firefox."""
        history_entries = []
        
        places_db = os.path.join(profile_path, 'places.sqlite')
        if not os.path.exists(places_db):
            print(f"Firefox DB not found at: {places_db}")
            return history_entries
        
        try:
            if progress_callback:
                progress_callback("Копирование БД Firefox...", 10)
            
            # Делаем копию БД
            with tempfile.NamedTemporaryFile(delete=False, suffix='.db') as tmp:
                tmp_path = tmp.name
            shutil.copy2(places_db, tmp_path)
            
            if progress_callback:
                progress_callback("Открытие БД...", 20)
            
            conn = sqlite3.connect(tmp_path, timeout=5)
            cursor = conn.cursor()
            
            try:
                if progress_callback:
                    progress_callback("Чтение таблицы истории Firefox...", 30)
                
                cursor.execute('''
                    SELECT moz_places.url, moz_places.title, 
                           COUNT(moz_historyvisits.id) as visit_count,
                           MAX(moz_historyvisits.visit_date) as last_visit
                    FROM moz_places
                    LEFT JOIN moz_historyvisits ON moz_places.id = moz_historyvisits.place_id
                    WHERE moz_places.url IS NOT NULL AND moz_places.url != ''
                    GROUP BY moz_places.id
                    ORDER BY last_visit DESC
                    LIMIT 500
                ''')
                
                if progress_callback:
                    progress_callback("Выполнение запроса...", 40)
                
                rows = cursor.fetchall()
                total_rows = len(rows)
                
                for idx, row in enumerate(rows):
                    try:
                        url, title, visit_count, last_visit = row
                        # Firefox хранит время в микросекундах
                        timestamp = self._convert_firefox_timestamp(last_visit) if last_visit else "Unknown"
                        history_entries.append({
                            'url': url,
                            'title': title or '',
                            'visit_count': visit_count or 0,
                            'last_visit': timestamp,
                            'visit_date': timestamp,
                        })
                        
                        # Обновляем прогресс каждые 50 записей
                        if progress_callback and idx % 50 == 0:
                            progress = 40 + int((idx / max(total_rows, 1)) * 50)
                            progress_callback(f"Обработано {idx}/{total_rows} записей...", progress)
                    except Exception as e:
                        print(f"Error processing Firefox entry: {e}")
                
                if progress_callback:
                    progress_callback(f"Завершено: {len(history_entries)} записей", 100)
            except sqlite3.OperationalError as e:
                if "database is locked" not in str(e):
                    print(f"SQL Error in Firefox history: {e}")
            
            conn.close()
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except Exception as e:
            if "database is locked" not in str(e):
                print(f"Error extracting Firefox history: {e}")
            import traceback
            traceback.print_exc()
        
        return history_entries
    
    def _extract_opera_history(self, profile_path: str, progress_callback: Optional[Callable] = None) -> list:
        """Извлекает историю из Opera (похожа на Chrome)."""
        history_entries = []
        
        history_db = os.path.join(profile_path, 'History')
        if not os.path.exists(history_db):
            return history_entries
        
        try:
            if progress_callback:
                progress_callback("Копирование БД Opera...", 10)
            
            # Делаем копию БД
            with tempfile.NamedTemporaryFile(delete=False, suffix='.db') as tmp:
                tmp_path = tmp.name
            shutil.copy2(history_db, tmp_path)
            
            if progress_callback:
                progress_callback("Открытие БД...", 20)
            
            conn = sqlite3.connect(tmp_path, timeout=5)
            cursor = conn.cursor()
            
            try:
                if progress_callback:
                    progress_callback("Чтение таблицы истории Opera...", 30)
                
                cursor.execute('''
                    SELECT url, title, visit_count, last_visit_time 
                    FROM urls 
                    WHERE url IS NOT NULL AND url != ''
                    ORDER BY last_visit_time DESC 
                    LIMIT 500
                ''')
                
                if progress_callback:
                    progress_callback("Выполнение запроса...", 40)
                
                rows = cursor.fetchall()
                total_rows = len(rows)
                
                for idx, row in enumerate(rows):
                    try:
                        url, title, visit_count, last_visit_time = row
                        timestamp = self._convert_chrome_timestamp(last_visit_time)
                        history_entries.append({
                            'url': url,
                            'title': title or '',
                            'visit_count': visit_count or 0,
                            'last_visit': timestamp,
                            'visit_date': timestamp,
                        })
                        
                        # Обновляем прогресс каждые 50 записей
                        if progress_callback and idx % 50 == 0:
                            progress = 40 + int((idx / max(total_rows, 1)) * 50)
                            progress_callback(f"Обработано {idx}/{total_rows} записей...", progress)
                    except Exception as e:
                        print(f"Error processing Opera entry: {e}")
                
                if progress_callback:
                    progress_callback(f"Завершено: {len(history_entries)} записей", 100)
            except sqlite3.OperationalError as e:
                if "database is locked" not in str(e):
                    print(f"SQL Error in Opera history: {e}")
            
            conn.close()
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except Exception as e:
            if "database is locked" not in str(e):
                print(f"Error extracting Opera history: {e}")
        
        return history_entries
    
    def _convert_chrome_timestamp(self, chrome_time: int) -> str:
        """Преобразует Chrome timestamp в читаемый формат."""
        try:
            if not chrome_time or chrome_time == 0:
                return "Unknown"
            # Chrome использует микросекунды с 1601 года
            # Windows FILETIME epoch: 1601-01-01, Unix epoch: 1970-01-01
            # Разница: 11644473600 секунд
            EPOCH_DIFF = 11644473600
            unix_timestamp = (chrome_time / 1000000) - EPOCH_DIFF
            dt = datetime.fromtimestamp(unix_timestamp)
            return dt.strftime('%Y-%m-%d %H:%M:%S')
        except Exception:
            return "Unknown"
    
    def _convert_firefox_timestamp(self, firefox_time: int) -> str:
        """Преобразует Firefox timestamp в читаемый формат."""
        try:
            if not firefox_time or firefox_time == 0:
                return "Unknown"
            # Firefox использует микросекунды с Unix epoch
            unix_timestamp = firefox_time / 1000000
            dt = datetime.fromtimestamp(unix_timestamp)
            return dt.strftime('%Y-%m-%d %H:%M:%S')
        except Exception:
            return "Unknown"
    
    def export_to_xlsx(self, wb, data: Any, progress_callback: Callable[[str, int], None] | None = None) -> None:
        """Экспортирует данные истории браузеров в XLSX."""
        if self._last_error:
            return
        try:
            from openpyxl.styles import Font, PatternFill, Alignment
        except ImportError:
            return

        entries = data
        if isinstance(data, dict):
            if data.get("error"):
                return
            entries = data.get("items", [])
        if not entries or not isinstance(entries, list):
            return
        
        # Создаем лист для истории
        ws = wb.create_sheet("Browser History")
        
        # Заголовки колонок
        headers = ['Browser', 'URL', 'Title', 'Visit Count', 'Last Visit']
        ws.append(headers)
        
        # Форматирование заголовков
        header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="left", vertical="center")
        
        # Добавляем данные
        for entry in entries:
            try:
                ws.append([
                    entry.get('browser', 'Unknown'),
                    entry.get('url', ''),
                    entry.get('title', ''),
                    entry.get('visit_count', 0),
                    entry.get('visit_date', entry.get('last_visit', ''))
                ])
            except Exception as e:
                print(f"Error adding entry to XLSX: {e}")
        
        # Автоматическое сжатие колонок
        ws.column_dimensions['A'].width = 15
        ws.column_dimensions['B'].width = 50
        ws.column_dimensions['C'].width = 40
        ws.column_dimensions['D'].width = 12
        ws.column_dimensions['E'].width = 20

    def _handle_unexpected_error(
        self,
        context: str,
        exc: Exception,
        progress_callback: Optional[Callable[[str, int], None]] = None,
    ) -> None:
        message = f"{context}: {exc}"
        self._last_error = message
        print(f"[BrowserHistoryPlugin] {message}")
        traceback.print_exc()
        if progress_callback:
            try:
                progress_callback(message, 100)
            except Exception:
                pass
