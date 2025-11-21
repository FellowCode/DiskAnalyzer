import os
import json
import sqlite3
import base64
import shutil
from pathlib import Path
from typing import Any, Iterable, Callable, Optional
import tempfile
import traceback
from .plugin_base import PluginBase, ALL_SCAN_TYPES

try:
    from Crypto.Cipher import AES
    from Crypto.Protocol.KDF import PBKDF2
    CRYPTO_AVAILABLE = True
except ImportError:
    CRYPTO_AVAILABLE = False

try:
    import win32crypt
    WIN32CRYPT_AVAILABLE = True
except ImportError:
    WIN32CRYPT_AVAILABLE = False

class BrowserPasswordPlugin(PluginBase):
    """Плагин для поиска и извлечения паролей из браузеров в указанных путях."""

    def __init__(self) -> None:
        self._last_error: Optional[str] = None
    
    @property
    def name(self) -> str:
        return "browser_passwords"
    
    @property
    def verbose_name(self) -> str:
        return "Пароли"
    
    @property
    def tab_icon(self) -> str:
        return "password"
    
    @property
    def allowed_scan_types(self) -> Iterable[str]:
        return ALL_SCAN_TYPES
    
    def scan(self, search_paths: Iterable[str], progress_callback: Callable[[str, int], None] | None = None) -> Any:
        """Сканирует браузеры в указанных корневых путях на наличие сохраненных паролей."""

        self._last_error = None
        try:
            return self._scan_internal(search_paths, progress_callback)
        except Exception as exc:
            self._handle_unexpected_error("Сканирование паролей", exc, progress_callback)
            return {}

    def _scan_internal(
        self,
        search_paths: Iterable[str],
        progress_callback: Callable[[str, int], None] | None,
    ) -> dict:
        if progress_callback:
            progress_callback("Поиск браузеров...", 0)

        all_browsers_data = {}

        # Собираем все возможные пути к браузерам
        browser_paths = {}

        # Рекурсивно ищем браузеры во всех переданных корневых путях
        search_paths_list = list(search_paths)

        # Добавляем стандартные пути для Windows, но ТОЛЬКО если они находятся внутри
        # запрошенных путей поиска (например, при полном сканировании или выборе диска C:)
        if os.name == 'nt':
            try:
                user_profile = os.environ.get('USERPROFILE')
                if user_profile:
                    local_app_data = os.path.join(user_profile, 'AppData', 'Local')
                    roaming_app_data = os.path.join(user_profile, 'AppData', 'Roaming')

                    standard_locations = [
                        os.path.join(local_app_data, 'Google', 'Chrome', 'User Data'),
                        os.path.join(local_app_data, 'Microsoft', 'Edge', 'User Data'),
                        os.path.join(local_app_data, 'BraveSoftware', 'Brave-Browser', 'User Data'),
                        os.path.join(local_app_data, 'Yandex', 'YandexBrowser', 'User Data'),
                        os.path.join(local_app_data, 'Vivaldi', 'User Data'),
                        os.path.join(roaming_app_data, 'Mozilla', 'Firefox', 'Profiles'),
                        os.path.join(roaming_app_data, 'Opera Software', 'Opera Stable'),
                    ]

                    # Добавляем только существующие пути, которые попадают в область поиска
                    for path in standard_locations:
                        if os.path.exists(path):
                            # Проверяем, находится ли этот путь внутри одного из search_paths
                            is_relevant = False
                            path_abs = os.path.abspath(path).lower()

                            for root in search_paths:
                                root_abs = os.path.abspath(root).lower()
                                # Простая проверка вхождения пути
                                if path_abs.startswith(root_abs):
                                    is_relevant = True
                                    break

                            if is_relevant and path not in search_paths_list:
                                search_paths_list.append(path)
            except Exception:
                pass

        for i, search_path in enumerate(search_paths_list):
            # Обновляем прогресс для каждого пути поиска
            if progress_callback:
                progress = int((i / max(len(search_paths_list), 1)) * 15)
                progress_callback(f"Поиск браузеров в {os.path.basename(search_path)}...", progress)

            if not os.path.exists(search_path):
                continue

            # Рекурсивно обходим все поддиректории с ограничением глубины для производительности
            found_browsers = self._find_browser_paths_recursive(search_path, progress_callback)
            browser_paths.update(found_browsers)

        if progress_callback:
            progress_callback(f"Найдено браузеров: {len(browser_paths)}", 15)

        if not browser_paths:
            if progress_callback:
                progress_callback("Браузеры не найдены", 100)
            return all_browsers_data

        # Сканируем найденные браузеры
        total_browsers = len(browser_paths)

        for i, (browser_key, browser_info) in enumerate(browser_paths.items()):
            if progress_callback:
                # Более плавное заполнение с 15% до 95%
                progress = 15 + int((i / max(total_browsers, 1)) * 80)
                browser_name = browser_info.get('name', 'Browser')
                progress_callback(f"Сканирование {browser_name} ({i + 1}/{total_browsers})...", progress)

            passwords = self._scan_browser_passwords(browser_info, progress_callback)
            if passwords:
                all_browsers_data[browser_key] = {
                    'passwords': passwords,
                    'path': browser_info['path'],
                    'profile': browser_info.get('profile', 'Default'),
                    'browser_type': browser_info['name'],
                    'found_path': browser_info['path']
                }

        if progress_callback:
            progress_callback("Завершено", 100)

        return all_browsers_data
    
    def export_to_xlsx(self, wb, data: Any, progress_callback: Callable[[str, int], None] | None = None) -> None:
        """Экспортирует данные о паролях в Excel."""
        if self._last_error:
            return
        if not data or not isinstance(data, dict):
            return
        try:
            import openpyxl
            from openpyxl.styles import Font
        except ImportError:
            raise NotImplementedError("openpyxl не установлен")
        
        ws = wb.create_sheet(title="Browser Passwords")
        
        # Заголовки
        headers = ["Browser", "Profile Path", "URL", "Username", "Password", "Date Created", "Date Last Used"]
        ws.append(headers)
        
        # Стили для заголовков
        for col in range(1, len(headers) + 1):
            ws.cell(row=1, column=col).font = Font(bold=True)
        
        # Подсчет общего количества записей для прогресса
        total_entries = 0
        for browser_data in data.values():
            if isinstance(browser_data, dict) and 'passwords' in browser_data:
                total_entries += len(browser_data['passwords'])
        
        if total_entries == 0:
            return
        
        current_entry = 0
        last_progress = 0
        
        for browser_name, browser_data in data.items():
            if isinstance(browser_data, dict) and 'passwords' in browser_data:
                profile_path = browser_data.get('path', 'Unknown')
                browser_type = browser_data.get('browser_type', browser_name)
                
                for entry in browser_data['passwords']:
                    current_entry += 1
                    
                    # Вызываем callback только при значительном изменении прогресса
                    if progress_callback:
                        current_progress = int((current_entry / total_entries) * 100)
                        if current_progress >= last_progress + 10 or current_entry == total_entries:
                            progress_callback(f"Экспорт {browser_type}...", current_progress)
                            last_progress = current_progress
                    
                    ws.append([
                        browser_type.capitalize(),
                        profile_path,
                        entry.get("url", ""),
                        entry.get("username", ""),
                        entry.get("password", ""),
                        entry.get("date_created", ""),
                        entry.get("date_last_used", "")
                    ])
        
        # Автоматическая ширина колонок
        for column_cells in ws.columns:
            if column_cells:
                length = max(len(str(cell.value or "")) for cell in column_cells)
                ws.column_dimensions[column_cells[0].column_letter].width = min(length + 2, 50)
    
    def get_results_content(self, data: Any, page: Optional[Any] = None) -> Any:
        """Возвращает UI компонент для отображения результатов в интерфейсе."""
        try:
            import flet as ft
            import traceback

            error_message = self._last_error
            if isinstance(data, dict) and data.get("error"):
                error_message = str(data.get("error"))
            if error_message:
                return ft.Column([
                    ft.Text("Плагин паролей", size=16, weight=ft.FontWeight.BOLD),
                    ft.Text("Сканирование завершилось с ошибкой", size=12),
                    ft.Text(error_message, color=ft.Colors.RED, size=12, selectable=True),
                ])

            # Проверяем что данные есть и содержат браузеры с паролями
            if not data or not isinstance(data, dict):
                return ft.Column([
                    ft.Text("Пароли не найдены", size=16, weight=ft.FontWeight.BOLD),
                    ft.Text("В указанных путях не обнаружено браузеров с сохраненными паролями.")
                ])
            
            # Проверяем есть ли хоть один браузер с паролями
            has_passwords = False
            for browser_data in data.values():
                if isinstance(browser_data, dict) and 'passwords' in browser_data and browser_data['passwords']:
                    has_passwords = True
                    break
            
            if not has_passwords:
                return ft.Column([
                    ft.Text("Пароли не найдены", size=16, weight=ft.FontWeight.BOLD),
                    ft.Text("В указанных путях не обнаружено браузеров с сохраненными паролями.")
                ])
            
            # Статистика по браузерам
            browser_stats = []
            total_passwords = 0
            
            for browser_name, browser_data in data.items():
                if isinstance(browser_data, dict) and 'passwords' in browser_data:
                    password_count = len(browser_data['passwords'])
                    total_passwords += password_count
                    browser_type = browser_data.get('browser_type', browser_name)
                    browser_path = browser_data.get('found_path', browser_data.get('path', ''))
                    browser_stats.append(
                        ft.ListTile(
                            title=ft.Text(browser_type.capitalize(), size=14),
                            subtitle=ft.Text(f"{password_count} паролей", size=12),
                            leading=ft.Icon(ft.Icons.WEB_ASSET, size=20),
                            dense=True,
                            trailing=ft.Container(
                                content=ft.Text(
                                    os.path.basename(browser_path),
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    size=10
                                ),
                                width=100
                            ),
                        )
                    )
            
            # Таблица с паролями (только первые 20 строк)
            password_rows = []
            row_count = 0
            for browser_name, browser_data in data.items():
                if isinstance(browser_data, dict) and 'passwords' in browser_data:
                    browser_type = browser_data.get('browser_type', browser_name)
                    for i, entry in enumerate(browser_data['passwords']):
                        if row_count >= 20:
                            break
                        
                        url = entry.get("url", "")
                        # Очищаем URL для компактности
                        display_url = url.replace("https://", "").replace("http://", "").replace("www.", "")
                        if len(display_url) > 30:
                            display_url = display_url[:27] + "..."

                        password_rows.append(
                            ft.DataRow(
                                cells=[
                                    ft.DataCell(ft.Text(display_url, size=12, tooltip=url)),
                                    ft.DataCell(ft.Text(entry.get("username", ""), size=12, weight=ft.FontWeight.BOLD, selectable=True)),
                                    ft.DataCell(ft.Text(entry.get("password", ""), size=12, color=ft.Colors.BLUE, selectable=True)),
                                ]
                            )
                        )
                        row_count += 1
                if row_count >= 20:
                    break
            
            return ft.Container(
                expand=True,
                content=ft.Column(
                    scroll=ft.ScrollMode.AUTO,
                    controls=[
                        # Статистика
                        ft.Card(
                            content=ft.Container(
                                content=ft.Column([
                                    ft.ListTile(
                                        title=ft.Text(
                                            "Обнаруженные пароли",
                                            size=16,
                                            weight=ft.FontWeight.BOLD
                                        ),
                                        subtitle=ft.Text(f"Всего найдено: {total_passwords} паролей в {len(browser_stats)} браузерах", size=12),
                                        dense=True,
                                    ),
                                    ft.Divider(height=10),
                                    *browser_stats
                                ], spacing=0),
                                padding=10,
                            )
                        ),
                        
                        # Детальная таблица
                        ft.Card(
                            content=ft.Container(
                                content=ft.Column([
                                    ft.ListTile(
                                        title=ft.Text(
                                            "Детальная информация",
                                            size=14,
                                            weight=ft.FontWeight.BOLD
                                        ),
                                        dense=True,
                                    ),
                                    ft.DataTable(
                                        columns=[
                                            ft.DataColumn(ft.Text("URL")),
                                            ft.DataColumn(ft.Text("Username")),
                                            ft.DataColumn(ft.Text("Password")),
                                        ],
                                        rows=password_rows,
                                        vertical_lines=ft.BorderSide(1, ft.Colors.GREY_300),
                                        horizontal_lines=ft.BorderSide(1, ft.Colors.GREY_300),
                                        heading_row_height=40,
                                        data_row_min_height=30,
                                        data_row_max_height=40,
                                        column_spacing=10,
                                    )
                                ], spacing=5),
                                padding=10,
                            )
                        )
                    ],
                    spacing=10
                )
            )
            
        except Exception as e:
            import flet as ft
            return ft.Column([
                ft.Text(f"Ошибка отображения результатов: {str(e)}", color=ft.Colors.RED),
                ft.Text(traceback.format_exc(), size=10, font_family="Consolas")
            ])
    
    def _find_browser_paths_recursive(self, search_path: str, progress_callback: Callable[[str, int], None] | None = None) -> dict:
        """Рекурсивно ищет браузеры в пути с оптимизацией производительности."""
        browser_paths = {}
        checked_paths = set()
        
        # Ограничиваем глубину рекурсии для производительности
        max_depth = 4
        batch_size = 20  # Уменьшили для более частых обновлений
        paths_count = [0]  # Счетчик обработанных путей
        
        def scan_directory(current_path: str, depth: int = 0):
            if depth > max_depth or current_path in checked_paths:
                return
            
            checked_paths.add(current_path)
            
            try:
                # Проверяем текущую директорию на наличие браузеров
                found_browsers = self._detect_browsers_in_path(current_path)
                browser_paths.update(found_browsers)
                
                if depth < max_depth:
                    items = []
                    try:
                        items = os.listdir(current_path)
                    except (PermissionError, OSError):
                        return
                    
                    for item in items:
                        # Оптимизация: пропускаем системные папки
                        if item.lower() in ('windows', 'program files', 'program files (x86)'):
                            continue
                            
                        item_path = os.path.join(current_path, item)
                        if os.path.isdir(item_path):
                            scan_directory(item_path, depth + 1)
                            paths_count[0] += 1
                
            except (PermissionError, OSError):
                pass
        
        scan_directory(search_path)
        return browser_paths
    
    def _detect_browsers_in_path(self, path: str) -> dict:
        """Обнаруживает браузеры в указанном пути."""
        browsers = {}
        
        # Проверяем наличие файла Local State (для Chromium-based браузеров)
        local_state = os.path.join(path, 'Local State')
        if os.path.exists(local_state):
            # Это Chromium-based браузер
            # Определяем какой именно по пути
            path_upper = path.upper()
            
            if 'CHROME' in path_upper and 'EDGE' not in path_upper and 'BRAVE' not in path_upper:
                browser_name = 'chrome'
            elif 'EDGE' in path_upper or 'MICROSOFT-EDGE' in path_upper:
                browser_name = 'edge'
            elif 'BRAVE' in path_upper or 'BRAVESOFTWARE' in path_upper:
                browser_name = 'brave'
            elif 'OPERA' in path_upper:
                browser_name = 'opera'
            elif 'VIVALDI' in path_upper:
                browser_name = 'vivaldi'
            else:
                browser_name = 'chromium'
            
            browsers[f"{browser_name}_0"] = {
                'name': browser_name,
                'path': path,
                'type': 'chromium'
            }
        
        # Проверяем наличие файлов Firefox
        profiles_ini = os.path.join(path, 'profiles.ini')
        if os.path.exists(profiles_ini):
            browsers['firefox_0'] = {
                'name': 'firefox',
                'path': path,
                'type': 'firefox'
            }
        else:
            # Ищем logins.json в поддиректориях (для Firefox)
            try:
                for item in os.listdir(path):
                    item_path = os.path.join(path, item)
                    if os.path.isdir(item_path):
                        logins_json = os.path.join(item_path, 'logins.json')
                        if os.path.exists(logins_json):
                            browsers['firefox_0'] = {
                                'name': 'firefox',
                                'path': path,
                                'type': 'firefox'
                            }
                            break
            except (PermissionError, OSError):
                pass
        
        return browsers
    
    def _is_valid_browser_path(self, browser_name: str, path: str) -> bool:
        """Проверяет, является ли путь валидной директорией браузера."""
        if not os.path.exists(path):
            return False
        
        if browser_name == 'firefox':
            profiles_ini = os.path.join(path, 'profiles.ini')
            if os.path.exists(profiles_ini):
                return True
            try:
                for item in os.listdir(path):
                    item_path = os.path.join(path, item)
                    if os.path.isdir(item_path) and any(f == 'logins.json' for f in os.listdir(item_path)):
                        return True
            except (PermissionError, OSError):
                pass
        else:
            local_state = os.path.join(path, 'Local State')
            if os.path.exists(local_state):
                return True
            
            try:
                for item in os.listdir(path):
                    if item.startswith('Profile') or item == 'Default':
                        profile_path = os.path.join(path, item)
                        if os.path.isdir(profile_path) and any(f == 'Login Data' for f in os.listdir(profile_path)):
                            return True
            except (PermissionError, OSError):
                pass
        
        return False
    
    def _scan_browser_passwords(self, browser_info: dict, progress_callback: Callable[[str, int], None] | None = None) -> list[dict]:
        """Сканирует пароли для конкретного браузера."""
        browser_name = browser_info['name']
        browser_path = browser_info['path']
        browser_type = browser_info['type']
        
        if browser_type == 'chromium':
            return self._get_chromium_passwords(browser_name, browser_path, progress_callback)
        else:
            return self._get_firefox_passwords(browser_path, progress_callback)
    
    def _get_chromium_passwords(self, browser_name: str, browser_path: str, progress_callback: Callable[[str, int], None] | None = None) -> list[dict]:
        """Получает пароли из Chromium-based браузеров."""
        passwords = []
        
        try:
            local_state_path = os.path.join(browser_path, "Local State")
            
            # Ищем профили с паролями
            profiles_to_check = ['Default']
            try:
                profiles_to_check.extend([item for item in os.listdir(browser_path) 
                                        if item.startswith("Profile") and os.path.isdir(os.path.join(browser_path, item))])
            except (PermissionError, OSError):
                pass
            
            if progress_callback:
                progress_callback(f"{browser_name}: загрузка ключа шифрования...", 0)
            
            key = self._get_encryption_key(local_state_path) if os.path.exists(local_state_path) else b""
            
            for profile_idx, profile_name in enumerate(profiles_to_check):
                if progress_callback:
                    progress = int((profile_idx / len(profiles_to_check)) * 100)
                    progress_callback(f"{browser_name}: профиль {profile_name}...", progress)
                
                profile_dir = os.path.join(browser_path, profile_name)
                login_data_path = os.path.join(profile_dir, "Login Data")
                
                if not os.path.exists(login_data_path):
                    continue
                
                try:
                    with tempfile.NamedTemporaryFile(delete=False, suffix='.db') as temp_db:
                        temp_path = temp_db.name
                    
                    shutil.copy2(login_data_path, temp_path)
                    
                    conn = sqlite3.connect(temp_path)
                    cursor = conn.cursor()
                    
                    cursor.execute("""
                        SELECT origin_url, username_value, password_value, date_created, date_last_used 
                        FROM logins 
                        WHERE username_value != '' 
                        ORDER BY date_created DESC
                    """)
                    
                    for row in cursor.fetchall():
                        url, username, encrypted_password, date_created, date_last_used = row
                        password = self._decrypt_password(encrypted_password, key)
                        
                        if password:
                            passwords.append({
                                "url": url,
                                "username": username,
                                "password": password,
                                "date_created": self._chrome_time_to_datetime(date_created) if date_created else "",
                                "date_last_used": self._chrome_time_to_datetime(date_last_used) if date_last_used else "",
                                "profile": profile_name
                            })
                    
                    conn.close()
                    os.unlink(temp_path)
                    
                except Exception as e:
                    if "database is locked" not in str(e):
                        print(f"Error processing {profile_name}: {e}")
                    if os.path.exists(temp_path):
                        try:
                            os.unlink(temp_path)
                        except:
                            pass
        
        except Exception as e:
            print(f"Error in _get_chromium_passwords for {browser_name}: {e}")
            import traceback
            traceback.print_exc()
        
        return passwords
    
    def _get_firefox_passwords(self, firefox_path: str, progress_callback: Callable[[str, int], None] | None = None) -> list[dict]:
        """Получает пароли из Firefox."""
        passwords = []
        
        try:
            if progress_callback:
                progress_callback("Firefox: поиск профилей...", 0)
            
            profiles_ini_path = os.path.join(firefox_path, "profiles.ini")
            profiles = []
            
            if os.path.exists(profiles_ini_path):
                profiles = self._parse_firefox_profiles(profiles_ini_path)
            else:
                # Ищем профили напрямую
                try:
                    for item in os.listdir(firefox_path):
                        item_path = os.path.join(firefox_path, item)
                        if os.path.isdir(item_path) and '.' in item:
                            profiles.append({'Path': item, 'IsRelative': 0})
                except (PermissionError, OSError):
                    pass
            
            if progress_callback:
                progress_callback(f"Firefox: найдено профилей {len(profiles)}...", 20)
            
            for profile_idx, profile in enumerate(profiles):
                if progress_callback:
                    progress = 20 + int((profile_idx / max(len(profiles), 1)) * 70)
                    progress_callback(f"Firefox: обработка профиля {profile_idx + 1}/{len(profiles)}...", progress)
                if profile.get('IsRelative', '0') == '1':
                    profile_path = os.path.join(os.path.dirname(profiles_ini_path), profile['Path'])
                else:
                    profile_path = os.path.join(firefox_path, profile['Path'])
                
                logins_json_path = os.path.join(profile_path, 'logins.json')
                
                if os.path.exists(logins_json_path):
                    try:
                        with open(logins_json_path, 'r', encoding='utf-8') as f:
                            logins_data = json.load(f)
                        
                        for login in logins_data.get('logins', []):
                            passwords.append({
                                "url": login.get('hostname', ''),
                                "username": login.get('encryptedUsername', ''),
                                "password": "[Зашифровано - требуется мастер-пароль]",
                                "date_created": self._firefox_time_to_datetime(login.get('timeCreated', 0)),
                                "date_last_used": self._firefox_time_to_datetime(login.get('timeLastUsed', 0)),
                                "profile": profile['Path']
                            })
                    except:
                        pass
        
        except Exception:
            pass
        
        return passwords
    
    def _parse_firefox_profiles(self, profiles_ini_path: str) -> list[dict]:
        """Парсит файл profiles.ini Firefox."""
        profiles = []
        
        try:
            with open(profiles_ini_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            current_profile = {}
            for line in content.splitlines():
                line = line.strip()
                if line.startswith('[Profile'):
                    if current_profile:
                        profiles.append(current_profile)
                    current_profile = {}
                elif '=' in line:
                    key, value = line.split('=', 1)
                    current_profile[key] = value
            
            if current_profile:
                profiles.append(current_profile)
        
        except:
            pass
        
        return profiles
    
    def _get_encryption_key(self, local_state_path: str) -> bytes:
        """Получает ключ шифрования из Local State файла."""
        if not WIN32CRYPT_AVAILABLE:
            return b""
        
        try:
            with open(local_state_path, "r", encoding="utf-8") as f:
                local_state = json.load(f)
            
            encrypted_key = base64.b64decode(local_state["os_crypt"]["encrypted_key"])
            encrypted_key = encrypted_key[5:]  # Remove DPAPI prefix
            
            key = win32crypt.CryptUnprotectData(encrypted_key, None, None, None, 0)[1]
            return key
        
        except Exception:
            return b""
    
    def _decrypt_password(self, encrypted_password: bytes, key: bytes) -> str:
        """Расшифровывает пароль."""
        try:
            if not encrypted_password:
                return ""
            
            if encrypted_password.startswith(b'v10') or encrypted_password.startswith(b'v11'):
                if not CRYPTO_AVAILABLE:
                    return "[Требуется pycryptodome]"
                if not key:
                    return "[Нет ключа шифрования]"
                
                try:
                    nonce = encrypted_password[3:15]
                    ciphertext = encrypted_password[15:-16]
                    tag = encrypted_password[-16:]
                    
                    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
                    decrypted = cipher.decrypt_and_verify(ciphertext, tag)
                    return decrypted.decode('utf-8')
                except Exception as e:
                    return f"[Ошибка AES: {str(e)}]"
            else:
                if not WIN32CRYPT_AVAILABLE:
                    return "[Требуется win32crypt]"
                
                try:
                    return win32crypt.CryptUnprotectData(encrypted_password, None, None, None, 0)[1].decode('utf-8')
                except Exception as e:
                    return f"[Ошибка DPAPI: {str(e)}]"
        
        except Exception as e:
            return f"[Ошибка: {str(e)}]"
    
    def _chrome_time_to_datetime(self, chrome_time: int) -> str:
        """Конвертирует Chrome timestamp в читаемую дату."""
        if chrome_time == 0:
            return ""
        
        try:
            from datetime import datetime, timedelta
            utc_dt = datetime(1601, 1, 1) + timedelta(microseconds=chrome_time)
            return utc_dt.strftime("%Y-%m-%d %H:%M:%S")
        except:
            return str(chrome_time)
    
    def _firefox_time_to_datetime(self, firefox_time: int) -> str:
        """Конвертирует Firefox timestamp в читаемую дату."""
        if firefox_time == 0:
            return ""
        
        try:
            from datetime import datetime
            dt = datetime.fromtimestamp(firefox_time / 1000)
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        except:
            return str(firefox_time)

    def _handle_unexpected_error(
        self,
        context: str,
        exc: Exception,
        progress_callback: Optional[Callable[[str, int], None]] = None,
    ) -> None:
        message = f"{context}: {exc}"
        self._last_error = message
        print(f"[BrowserPasswordPlugin] {message}")
        traceback.print_exc()
        if progress_callback:
            try:
                progress_callback(message, 100)
            except Exception:
                pass