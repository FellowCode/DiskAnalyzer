import os
import platform
import socket
import uuid
import datetime
import flet as ft
from typing import Any, Callable, Iterable, Optional
from .plugin_base import PluginBase, ALL_SCAN_TYPES

class UserMetadata(PluginBase):
    def __init__(self):
        super().__init__()
        self.description = "Сбор метаданных о системе и пользователях"
        self.icon = ft.Icons.PERSON_SEARCH

    @property
    def name(self) -> str:
        return "user_metadata"
    
    @property
    def verbose_name(self) -> str:
        return "Метаданные"
    
    @property
    def tab_icon(self) -> str:
        return "person_search"

    @property
    def allowed_scan_types(self) -> Iterable[str]:
        return ALL_SCAN_TYPES

    def scan(self, search_paths: Iterable[str], progress_callback: Callable[[str, int], None] | None = None) -> Any:
        results = []
        
        # Helper to get system drive of current running OS
        current_system_drive = os.environ.get('SystemDrive', 'C:')
        
        for root_path in search_paths:
            # Normalize path
            abs_path = os.path.abspath(root_path)
            
            # Check if this path looks like a Windows root (has Windows and Users)
            windows_dir = os.path.join(abs_path, 'Windows')
            users_dir = os.path.join(abs_path, 'Users')
            
            is_windows_target = os.path.isdir(windows_dir) and os.path.isdir(users_dir)
            
            if not is_windows_target:
                continue

            target_info = {
                "target_path": abs_path,
                "is_live_system": False,
                "hostname": "Unknown (Offline)",
                "os_version": "Unknown (Offline)",
                "install_date": "Unknown",
                "users": []
            }

            # Check if it's the live system
            # Simple check: if root_path is C:\ or matches SystemDrive
            if os.path.splitdrive(abs_path)[0].upper() == current_system_drive.upper():
                target_info["is_live_system"] = True
                target_info["hostname"] = socket.gethostname()
                target_info["os_version"] = f"{platform.system()} {platform.release()} ({platform.version()})"
                try:
                    target_info["mac_address"] = ':'.join(['{:02x}'.format((uuid.getnode() >> elements) & 0xff) for elements in range(0,2*6,2)][::-1])
                except:
                    pass
            
            # Try to get Install Date (Creation time of Windows folder)
            try:
                ctime = os.path.getctime(windows_dir)
                target_info["install_date"] = datetime.datetime.fromtimestamp(ctime).strftime("%Y-%m-%d %H:%M:%S")
            except:
                pass

            # Scan Users
            if os.path.isdir(users_dir):
                try:
                    for item in os.listdir(users_dir):
                        user_path = os.path.join(users_dir, item)
                        if os.path.isdir(user_path):
                            is_special = item.lower() in ['all users', 'default', 'default user', 'public']
                            
                            user_data = {
                                "username": item,
                                "type": "System/Shared" if is_special else "User",
                                "last_modified": datetime.datetime.fromtimestamp(os.path.getmtime(user_path)).strftime("%Y-%m-%d %H:%M:%S")
                            }
                            target_info["users"].append(user_data)
                except Exception:
                    pass

            results.append(target_info)

        return {"systems": results}

    def export_to_xlsx(self, wb, data: Any, progress_callback: Callable[[str, int], None] | None = None) -> None:
        if not data or "systems" not in data:
            return

        ws = wb.create_sheet("User Metadata")
        
        # Headers for Systems
        ws.append(["System Path", "Status", "Hostname", "OS Version", "Install Date", "MAC Address"])
        
        for system in data["systems"]:
            # System Info Row
            ws.append([
                system.get("target_path", ""),
                "Live System" if system.get("is_live_system") else "External Drive",
                system.get("hostname", ""),
                system.get("os_version", ""),
                system.get("install_date", ""),
                system.get("mac_address", "")
            ])
            
            # Users Header
            users = system.get("users", [])
            if users:
                ws.append(["", "Users List:"])
                ws.append(["", "Username", "Type", "Last Activity"])
                
                for user in users:
                    ws.append([
                        "",
                        user.get("username", ""),
                        user.get("type", ""),
                        user.get("last_modified", "")
                    ])
                
                # Add spacing between systems
                ws.append([])

    def get_results_content(self, data: Any, page: Optional[Any] = None) -> Any:
        if not data or "systems" not in data or not data["systems"]:
            return ft.Text("Windows системы не найдены в выбранных путях.")

        content_controls = []

        for system in data["systems"]:
            # System Header
            sys_info = [
                ft.Text(f"Путь: {system['target_path']}", weight=ft.FontWeight.BOLD, size=16),
                ft.Text(f"Статус: {'Текущая система' if system['is_live_system'] else 'Внешний диск'}"),
                ft.Text(f"Hostname: {system['hostname']}"),
                ft.Text(f"OS Version: {system['os_version']}"),
                ft.Text(f"Дата установки (approx): {system['install_date']}"),
            ]
            
            if "mac_address" in system:
                sys_info.append(ft.Text(f"MAC Address: {system['mac_address']}"))

            content_controls.append(ft.Column(sys_info, spacing=5))
            content_controls.append(ft.Divider())

            # Users Table
            if system["users"]:
                rows = []
                for user in system["users"]:
                    rows.append(
                        ft.DataRow(
                            cells=[
                                ft.DataCell(ft.Text(user["username"])),
                                ft.DataCell(ft.Text(user["type"])),
                                ft.DataCell(ft.Text(user["last_modified"])),
                            ]
                        )
                    )
                
                content_controls.append(ft.Text("Пользователи:", weight=ft.FontWeight.BOLD))
                content_controls.append(
                    ft.DataTable(
                        columns=[
                            ft.DataColumn(ft.Text("Имя пользователя")),
                            ft.DataColumn(ft.Text("Тип")),
                            ft.DataColumn(ft.Text("Последняя активность")),
                        ],
                        rows=rows,
                        border=ft.border.all(1, ft.Colors.GREY_400),
                        vertical_lines=ft.BorderSide(1, ft.Colors.GREY_400),
                        horizontal_lines=ft.BorderSide(1, ft.Colors.GREY_400),
                    )
                )
            else:
                content_controls.append(ft.Text("Пользователи не найдены."))
            
            content_controls.append(ft.Divider(height=20, thickness=2))

        return ft.Column(content_controls, scroll=ft.ScrollMode.AUTO, expand=True)
