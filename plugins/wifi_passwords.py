import subprocess
import os
from typing import Any, Iterable, Callable, Optional
from .plugin_base import PluginBase, SYSTEM_SCAN_TYPES

class WifiPasswordsPlugin(PluginBase):
    """Плагин для извлечения сохраненных Wi-Fi сетей и паролей."""

    @property
    def name(self) -> str:
        return "wifi_passwords"

    @property
    def verbose_name(self) -> str:
        return "Wi-Fi"

    @property
    def tab_icon(self) -> str:
        return "wifi"

    @property
    def allowed_scan_types(self) -> Iterable[str]:
        return SYSTEM_SCAN_TYPES

    def scan(self, search_paths: Iterable[str], progress_callback: Callable[[str, int], None] | None = None) -> Any:
        """Сканирует сохраненные Wi-Fi профили."""
        if os.name != 'nt':
            return {"error": "Плагин работает только на Windows"}

        results = []
        try:
            # Получаем список профилей
            if progress_callback:
                progress_callback("Wi-Fi: Получение списка сетей...", 10)
            
            # Используем cp866 для русской Windows, но с fallback
            try:
                output = subprocess.check_output(['netsh', 'wlan', 'show', 'profiles'], encoding='cp866', errors='ignore')
            except subprocess.CalledProcessError:
                # Попытка с английской локалью или другой кодировкой, если первая не сработала (хотя errors=ignore должен спасти)
                output = subprocess.check_output(['netsh', 'wlan', 'show', 'profiles'], encoding='utf-8', errors='ignore')
            
            profiles = []
            for line in output.split('\n'):
                # Ищем строки типа "All User Profile : SSID_NAME" или "Все профили пользователей : SSID_NAME"
                if ":" in line:
                    parts = line.split(":", 1)
                    # Простая эвристика: если слева есть слово "Profile" или "профили"
                    if "Profile" in parts[0] or "профили" in parts[0]:
                        profiles.append(parts[1].strip())
            
            total_profiles = len(profiles)
            for i, profile in enumerate(profiles):
                if progress_callback:
                    progress = 10 + int((i / max(total_profiles, 1)) * 80)
                    progress_callback(f"Wi-Fi: Анализ сети {profile}...", progress)
                
                try:
                    # Получаем пароль для профиля
                    profile_info = subprocess.check_output(
                        ['netsh', 'wlan', 'show', 'profile', f'name={profile}', 'key=clear'], 
                        encoding='cp866', 
                        errors='ignore'
                    )
                    
                    password = None
                    # Ищем строку с паролем (Key Content / Содержимое ключа)
                    for line in profile_info.split('\n'):
                        if "Key Content" in line or "Содержимое ключа" in line:
                            parts = line.split(":", 1)
                            if len(parts) > 1:
                                password = parts[1].strip()
                                break
                    
                    results.append({
                        "ssid": profile,
                        "password": password if password else "[Нет пароля / Открытая сеть]"
                    })
                    
                except subprocess.CalledProcessError:
                    results.append({
                        "ssid": profile,
                        "password": "[Ошибка доступа]"
                    })
                    
        except Exception as e:
            return {"error": str(e)}
            
        return {"profiles": results}

    def get_results_content(self, data: Any, page: Optional[Any] = None) -> Any:
        try:
            import flet as ft
            
            if not data or "error" in data:
                return ft.Text(f"Ошибка: {data.get('error', 'Неизвестная ошибка')}", color=ft.Colors.RED)
            
            profiles = data.get("profiles", [])
            if not profiles:
                return ft.Text("Wi-Fi профили не найдены.")
            
            rows = []
            for p in profiles:
                rows.append(
                    ft.DataRow(
                        cells=[
                            ft.DataCell(ft.Text(p["ssid"], weight=ft.FontWeight.BOLD)),
                            ft.DataCell(ft.Text(p["password"], color=ft.Colors.BLUE if p["password"] != "[Нет пароля / Открытая сеть]" else ft.Colors.GREY, selectable=True)),
                        ]
                    )
                )
            
            return ft.Container(
                expand=True,
                content=ft.Column([
                    ft.Text(f"Найдено сетей: {len(profiles)}", size=16, weight=ft.FontWeight.BOLD),
                    ft.DataTable(
                        columns=[
                            ft.DataColumn(ft.Text("SSID (Имя сети)")),
                            ft.DataColumn(ft.Text("Пароль")),
                        ],
                        rows=rows,
                        vertical_lines=ft.BorderSide(1, ft.Colors.GREY_300),
                        horizontal_lines=ft.BorderSide(1, ft.Colors.GREY_300),
                        heading_row_height=40,
                        data_row_min_height=30,
                        column_spacing=20,
                    )
                ], scroll=ft.ScrollMode.AUTO)
            )
        except ImportError:
            return None

    def export_to_xlsx(self, wb, data: Any, progress_callback: Callable[[str, int], None] | None = None) -> None:
        if not data or "profiles" not in data:
            return
            
        ws = wb.create_sheet(self.verbose_name)
        ws.append(["SSID", "Password"])
        
        for p in data["profiles"]:
            ws.append([p["ssid"], p["password"]])
            
        # Auto-width
        for column_cells in ws.columns:
            if column_cells:
                length = max(len(str(cell.value or "")) for cell in column_cells)
                ws.column_dimensions[column_cells[0].column_letter].width = min(length + 2, 50)
