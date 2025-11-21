import os
import datetime
from typing import Any, Iterable, Callable, Optional
from .plugin_base import PluginBase, SYSTEM_SCAN_TYPES

try:
    import winreg
except ImportError:
    winreg = None

class UsbHistoryPlugin(PluginBase):
    """Плагин для просмотра истории подключенных USB-устройств."""

    @property
    def name(self) -> str:
        return "usb_history"

    @property
    def verbose_name(self) -> str:
        return "История USB"

    @property
    def tab_icon(self) -> str:
        return "usb"

    @property
    def allowed_scan_types(self) -> Iterable[str]:
        return SYSTEM_SCAN_TYPES

    def scan(self, search_paths: Iterable[str], progress_callback: Callable[[str, int], None] | None = None) -> Any:
        """Сканирует реестр на наличие записей о USB накопителях."""
        if os.name != 'nt' or winreg is None:
            return {"error": "Плагин работает только на Windows"}
        
        results = []
        try:
            if progress_callback:
                progress_callback("USB: Чтение реестра...", 10)

            reg_path = r"SYSTEM\CurrentControlSet\Enum\USBSTOR"
            try:
                key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path)
            except FileNotFoundError:
                return {"error": "Ветка реестра USBSTOR не найдена. Возможно, USB устройства никогда не подключались."}

            devices_count = winreg.QueryInfoKey(key)[0]
            
            for i in range(devices_count):
                try:
                    device_name = winreg.EnumKey(key, i)
                    device_key = winreg.OpenKey(key, device_name)
                    
                    instances_count = winreg.QueryInfoKey(device_key)[0]
                    
                    for j in range(instances_count):
                        try:
                            instance_name = winreg.EnumKey(device_key, j)
                            instance_key = winreg.OpenKey(device_key, instance_name)
                            
                            # Получаем FriendlyName
                            try:
                                friendly_name, _ = winreg.QueryValueEx(instance_key, "FriendlyName")
                            except FileNotFoundError:
                                try:
                                    # Fallback to DeviceDesc (часто выглядит как "@oemX.inf,%DeviceName%;Generic Flash Disk")
                                    desc, _ = winreg.QueryValueEx(instance_key, "DeviceDesc")
                                    friendly_name = desc.split(';')[-1]
                                except:
                                    friendly_name = device_name

                            # Получаем время последнего подключения (Last Write Time ключа реестра)
                            # winreg.QueryInfoKey возвращает last_modified в 100-наносекундных интервалах с 1601-01-01
                            _, _, last_modified = winreg.QueryInfoKey(instance_key)
                            
                            # Конвертация Windows FILETIME в datetime
                            # 116444736000000000 - разница между 1601 и 1970 в 100нс интервалах
                            try:
                                timestamp = (last_modified - 116444736000000000) / 10000000
                                last_connected = datetime.datetime.fromtimestamp(timestamp)
                                last_connected_str = last_connected.strftime("%Y-%m-%d %H:%M:%S")
                            except Exception:
                                timestamp = 0
                                last_connected_str = "Неизвестно"

                            results.append({
                                "device": friendly_name,
                                "serial": instance_name,
                                "last_connected": last_connected_str,
                                "raw_timestamp": timestamp
                            })
                            
                            winreg.CloseKey(instance_key)
                        except Exception:
                            pass
                    
                    winreg.CloseKey(device_key)
                except Exception:
                    pass
                
                if progress_callback:
                    progress_callback(f"USB: Обработано устройств {i+1}/{devices_count}", int((i/devices_count)*100))

            winreg.CloseKey(key)
            
            # Сортируем по дате последнего подключения (новые сверху)
            results.sort(key=lambda x: x.get("raw_timestamp", 0), reverse=True)

        except Exception as e:
            return {"error": str(e)}

        return {"devices": results}

    def get_results_content(self, data: Any, page: Optional[Any] = None) -> Any:
        try:
            import flet as ft
            
            if not data or "error" in data:
                return ft.Text(f"Ошибка: {data.get('error', 'Неизвестная ошибка')}", color=ft.Colors.RED)
            
            devices = data.get("devices", [])
            if not devices:
                return ft.Text("История USB пуста.")

            rows = []
            for d in devices:
                rows.append(
                    ft.DataRow(
                        cells=[
                            ft.DataCell(ft.Text(d["device"], weight=ft.FontWeight.BOLD)),
                            ft.DataCell(ft.Text(d["serial"], size=12, selectable=True)),
                            ft.DataCell(ft.Text(d["last_connected"])),
                        ]
                    )
                )

            return ft.Container(
                expand=True,
                content=ft.Column([
                    ft.Text(f"Найдено записей: {len(data)}", size=16, weight=ft.FontWeight.BOLD),
                    ft.DataTable(
                        columns=[
                            ft.DataColumn(ft.Text("Устройство")),
                            ft.DataColumn(ft.Text("Серийный номер")),
                            ft.DataColumn(ft.Text("Последнее подключение")),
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
        if not data or "devices" not in data:
            return
        
        ws = wb.create_sheet(self.verbose_name)
        ws.append(["Device Name", "Serial Number", "Last Connected"])
        
        for d in data["devices"]:
            ws.append([d["device"], d["serial"], d["last_connected"]])
            
        for column_cells in ws.columns:
            if column_cells:
                length = max(len(str(cell.value or "")) for cell in column_cells)
                ws.column_dimensions[column_cells[0].column_letter].width = min(length + 2, 50)
