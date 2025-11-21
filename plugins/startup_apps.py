import os
import winreg
from typing import Any, Iterable, Callable, Optional
from .plugin_base import PluginBase, SYSTEM_SCAN_TYPES

class StartupAppsPlugin(PluginBase):
    """Плагин для просмотра программ в автозагрузке."""

    @property
    def name(self) -> str:
        return "startup_apps"

    @property
    def verbose_name(self) -> str:
        return "Автозагрузка"

    @property
    def tab_icon(self) -> str:
        return "rocket_launch"

    @property
    def allowed_scan_types(self) -> Iterable[str]:
        return SYSTEM_SCAN_TYPES

    def scan(self, search_paths: Iterable[str], progress_callback: Callable[[str, int], None] | None = None) -> Any:
        """Сканирует автозагрузку (Реестр + Папки)."""
        if os.name != 'nt':
            return {"error": "Плагин работает только на Windows"}
        
        results = []
        
        # 1. Registry HKCU Run
        if progress_callback:
            progress_callback("Startup: Сканирование HKCU...", 10)
        results.extend(self._scan_registry_key(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", "Registry (User)"))
        
        # 2. Registry HKLM Run
        if progress_callback:
            progress_callback("Startup: Сканирование HKLM...", 30)
        results.extend(self._scan_registry_key(winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", "Registry (System)"))
        
        # 3. Startup Folder (User)
        if progress_callback:
            progress_callback("Startup: Сканирование папки пользователя...", 60)
        user_startup = os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup")
        results.extend(self._scan_folder(user_startup, "Folder (User)"))

        # 4. Startup Folder (Common)
        if progress_callback:
            progress_callback("Startup: Сканирование общей папки...", 80)
        common_startup = os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs\Startup")
        results.extend(self._scan_folder(common_startup, "Folder (System)"))

        return {"apps": results}

    def _scan_registry_key(self, hive, path, source_label):
        apps = []
        try:
            key = winreg.OpenKey(hive, path, 0, winreg.KEY_READ)
            count = winreg.QueryInfoKey(key)[1]
            for i in range(count):
                try:
                    name, value, _ = winreg.EnumValue(key, i)
                    apps.append({
                        "name": name,
                        "command": value,
                        "source": source_label,
                        "location": path
                    })
                except OSError:
                    pass
            winreg.CloseKey(key)
        except OSError:
            pass
        return apps

    def _scan_folder(self, folder_path, source_label):
        apps = []
        if os.path.exists(folder_path):
            try:
                for item in os.listdir(folder_path):
                    full_path = os.path.join(folder_path, item)
                    if os.path.isfile(full_path):
                        apps.append({
                            "name": item,
                            "command": full_path,
                            "source": source_label,
                            "location": folder_path
                        })
            except OSError:
                pass
        return apps

    def get_results_content(self, data: Any, page: Optional[Any] = None) -> Any:
        try:
            import flet as ft
            
            if not data or "error" in data:
                return ft.Text(f"Ошибка: {data.get('error', 'Неизвестная ошибка')}", color=ft.Colors.RED)
            
            apps = data.get("apps", [])
            if not apps:
                return ft.Text("Программ в автозагрузке не найдено.")

            rows = []
            for app in apps:
                rows.append(
                    ft.DataRow(
                        cells=[
                            ft.DataCell(ft.Text(app["name"], weight=ft.FontWeight.BOLD)),
                            ft.DataCell(ft.Text(app["source"], size=12)),
                            ft.DataCell(ft.Text(
                                app["command"][:50] + "..." if len(app["command"]) > 50 else app["command"],
                                size=12, 
                                font_family="Consolas",
                                tooltip=app["command"]
                            )),
                        ]
                    )
                )

            return ft.Container(
                expand=True,
                content=ft.Column([
                    ft.Text(f"Найдено программ автозагрузки: {len(data)}", size=16, weight=ft.FontWeight.BOLD),
                    ft.DataTable(
                        columns=[
                            ft.DataColumn(ft.Text("Имя")),
                            ft.DataColumn(ft.Text("Источник")),
                            ft.DataColumn(ft.Text("Команда / Путь")),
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
        if not data or "apps" not in data:
            return
        
        ws = wb.create_sheet(self.verbose_name)
        ws.append(["Name", "Source", "Command/Path", "Location"])
        
        for app in data["apps"]:
            ws.append([app["name"], app["source"], app["command"], app["location"]])
            
        for column_cells in ws.columns:
            if column_cells:
                length = max(len(str(cell.value or "")) for cell in column_cells)
                ws.column_dimensions[column_cells[0].column_letter].width = min(length + 2, 60)
