import os
import datetime
from typing import Any, Iterable, Callable, Optional
from .plugin_base import PluginBase, ALL_SCAN_TYPES

try:
    import win32com.client
    import pythoncom
    WIN32_AVAILABLE = True
except ImportError:
    WIN32_AVAILABLE = False

class RecentFilesPlugin(PluginBase):
    """Плагин для просмотра недавно открытых файлов."""

    @property
    def name(self) -> str:
        return "recent_files"

    @property
    def verbose_name(self) -> str:
        return "Недавние"

    @property
    def tab_icon(self) -> str:
        return "history"

    @property
    def allowed_scan_types(self) -> Iterable[str]:
        return ALL_SCAN_TYPES

    def scan(self, search_paths: Iterable[str], progress_callback: Callable[[str, int], None] | None = None) -> Any:
        """Сканирует папки Recent в указанных путях."""
        if os.name != 'nt':
            return {"error": "Плагин работает только на Windows"}
        
        if not WIN32_AVAILABLE:
             return {"error": "Требуется модуль pywin32"}

        recent_folders = set()
        
        # 1. Ищем папки Recent в путях поиска
        for root_path in search_paths:
            # Проверяем, является ли сам путь папкой Recent
            if root_path.lower().endswith('recent') and os.path.isdir(root_path):
                recent_folders.add(root_path)
                continue

            # Проверяем папку Users
            users_dir = os.path.join(root_path, 'Users')
            if os.path.isdir(users_dir):
                try:
                    for user_name in os.listdir(users_dir):
                        user_recent = os.path.join(users_dir, user_name, 'AppData', 'Roaming', 'Microsoft', 'Windows', 'Recent')
                        if os.path.isdir(user_recent):
                            recent_folders.add(user_recent)
                except Exception:
                    pass
            
            # Также проверяем текущего пользователя, если его профиль попадает в область поиска
            current_recent = os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Recent")
            try:
                if os.path.exists(current_recent):
                    # Проверяем вхождение пути
                    if os.path.abspath(current_recent).lower().startswith(os.path.abspath(root_path).lower()):
                        recent_folders.add(current_recent)
            except Exception:
                pass

        if not recent_folders:
             return {"error": "Папки Recent не найдены в указанных путях"}

        results = []

        try:
            # Инициализация COM для работы в потоке
            pythoncom.CoInitialize()
            shell = win32com.client.Dispatch("WScript.Shell")
            
            for recent_path in recent_folders:
                try:
                    files = os.listdir(recent_path)
                    total_files = len(files)
                    
                    for i, filename in enumerate(files):
                        if not filename.endswith('.lnk'):
                            continue
                            
                        if progress_callback and i % 10 == 0:
                            progress_callback(f"Recent: Обработка {i}/{total_files}...", int((i/total_files)*100))
                        
                        full_path = os.path.join(recent_path, filename)
                        try:
                            shortcut = shell.CreateShortcut(full_path)
                            target_path = shortcut.TargetPath
                            
                            if not target_path:
                                continue

                            # Получаем время последнего доступа к самому ярлыку (это и есть время открытия)
                            stats = os.stat(full_path)
                            last_access = datetime.datetime.fromtimestamp(stats.st_mtime)
                            
                            results.append({
                                "name": filename.replace('.lnk', ''),
                                "path": target_path,
                                "last_access": last_access.strftime("%Y-%m-%d %H:%M:%S"),
                                "timestamp": stats.st_mtime,
                                "source_recent": recent_path # Для отладки, откуда взято
                            })
                        except Exception:
                            pass
                except Exception:
                    continue
            
            # Сортируем по времени (новые сверху)
            results.sort(key=lambda x: x["timestamp"], reverse=True)
            
        except Exception as e:
            return {"error": str(e)}
        finally:
            pythoncom.CoUninitialize()

        return {"files": results}

    def get_results_content(self, data: Any, page: Optional[Any] = None) -> Any:
        try:
            import flet as ft
            
            if not data or "error" in data:
                return ft.Text(f"Ошибка: {data.get('error', 'Неизвестная ошибка')}", color=ft.Colors.RED)
            
            files = data.get("files", [])
            if not files:
                return ft.Text("Недавние файлы не найдены.")

            rows = []
            # Показываем только первые 100, чтобы не грузить UI
            for f in files[:100]:
                rows.append(
                    ft.DataRow(
                        cells=[
                            ft.DataCell(ft.Text(f["name"], weight=ft.FontWeight.BOLD)),
                            ft.DataCell(ft.Text(
                                f["path"][:50] + "..." if len(f["path"]) > 50 else f["path"],
                                size=12,
                                font_family="Consolas",
                                tooltip=f["path"]
                            )),
                            ft.DataCell(ft.Text(f["last_access"])),
                        ]
                    )
                )

            return ft.Container(
                expand=True,
                content=ft.Column([
                    ft.Text(f"Найдено файлов: {len(files)} (показаны последние 100)", size=16, weight=ft.FontWeight.BOLD),
                    ft.DataTable(
                        columns=[
                            ft.DataColumn(ft.Text("Имя файла")),
                            ft.DataColumn(ft.Text("Путь")),
                            ft.DataColumn(ft.Text("Дата открытия")),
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
        if not data or "files" not in data:
            return
        
        ws = wb.create_sheet(self.verbose_name)
        ws.append(["File Name", "Path", "Last Accessed"])
        
        for f in data["files"]:
            ws.append([f["name"], f["path"], f["last_access"]])
            
        for column_cells in ws.columns:
            if column_cells:
                length = max(len(str(cell.value or "")) for cell in column_cells)
                ws.column_dimensions[column_cells[0].column_letter].width = min(length + 2, 60)
