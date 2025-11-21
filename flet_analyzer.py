# modern_analyzer.py
import flet as ft
import threading
import importlib
import importlib.util
import pkgutil
import sys
import inspect
import traceback
import time
from datetime import datetime
from pathlib import Path
import os
from disk_analyzer import DiskAnalyzer
from services.scan_service import ScanService
from services.plugin_runner import PluginRunner
from services.export_service import export_to_xlsx, copy_found_files


class ModernDiskAnalyzer:
    def __init__(self):
        self.analyzer = DiskAnalyzer()
        self._default_search_paths = list(self.analyzer.search_paths)
        self.is_scanning = False
        self.current_progress = 0
        # detailed per-type scan counts: { "photos": (scanned, total), ... }
        self.scan_counts = {}
        self.scan_results = {}
        self.current_scan_type = "full"
        self.selected_folder = ""
        self.file_picker = None
        # temp state for export 'save as' dialog
        self._awaiting_save_path = False
        self._save_dir_temp = None
        self._save_name_field = None
        self._save_dir_label = None
        self._save_dialog = None
        # plugin instances will be loaded from ./plugins
        self.plugins = []
        # ensure plugin slot in scan_results
        self.scan_results = { 'plugins': {} }
        self.scan_service = ScanService(self.analyzer)
        self.plugin_runner = PluginRunner(self.plugins)
        self._last_dir_update_ts = 0.0
        self._last_progress_update_ts = 0.0
        self._last_summary_update_ts = 0.0
        self._reset_scan_counts()
        
    def main(self, page: ft.Page):
        self.page = page
        self.setup_page()
        self.create_ui()
        
    def setup_page(self):
        """Настройка страницы"""
        self.page.title = "Disk Analyzer Pro"
        self.page.theme_mode = ft.ThemeMode.DARK
        self.page.padding = 20

        self.page.window.width = 1200
        self.page.window.height = 830
        self.page.window.min_width = 1200
        self.page.window.min_height = 830
        # Attempt to set branded icon (works on desktop builds)
        try:
            icon_path = self._resolve_asset_path("assets/DiskAnalyzer.ico")
            if icon_path and hasattr(self.page, "window"):
                setattr(self.page.window, "icon", icon_path)
        except Exception:
            pass
        # Offset window from the top by 100 pixels (compatibility fallback)
        try:
            if hasattr(self.page, "window"):
                w = self.page.window
                if hasattr(w, "top"):
                    setattr(w, "top", 100)
                elif hasattr(w, "y"):
                    setattr(w, "y", 100)
                elif hasattr(w, "move") and callable(getattr(w, "move")):
                    left = getattr(w, "left", 0) or 0
                    try:
                        w.move(left, 100)
                    except Exception:
                        pass
        except Exception:
            pass
        
        # Инициализация FilePicker
        self.file_picker = ft.FilePicker(on_result=self.on_folder_selected)
        self.page.overlay.append(self.file_picker)
        # Attempt to load plugins (after page exists so we can show errors)
        try:
            self.load_plugins()
        except Exception:
            # Do not fail UI when plugin loading has issues
            try:
                self.show_snackbar("Ошибка при загрузке плагинов (см. лог)", is_error=True)
            except Exception:
                pass

    def show_snackbar(self, message: str, is_error: bool = False):
        """Показывает всплывающее уведомление"""
        try:
            color = ft.Colors.RED if is_error else ft.Colors.GREEN
            snack = ft.SnackBar(content=ft.Text(message), bgcolor=color)
            self.page.overlay.append(snack)
            snack.open = True
            self.page.update()
        except Exception:
            print(f"Snackbar error ({message})")
        
    def on_folder_selected(self, e: ft.FilePickerResultEvent):
        """Обработчик выбора папки"""
        if not e.path:
            return

        # If we are awaiting a folder for 'save as', store it separately
        if getattr(self, '_awaiting_save_path', False):
            if os.path.isdir(e.path):
                self._save_dir_temp = e.path
                if self._save_dir_label:
                    self._save_dir_label.value = f"Папка сохранения: {e.path}"
                # stop waiting
                self._awaiting_save_path = False
                # update dialog UI
                try:
                    if self._save_dialog:
                        self._save_dialog.update()
                except Exception:
                    pass
            return

        # Otherwise it's a selection for scanning
        if e.path and os.path.isdir(e.path):
            self.selected_folder = e.path
            self.folder_selection_row.controls[0].value = e.path
            self.selected_folder_display.value = f"Выбранная папка: {e.path}"
            self.page.update()
        
    def create_ui(self):
        """Создание пользовательского интерфейса"""
        # Ensure all content containers exist even if some tabs were removed
        # This prevents AttributeError when other methods call .controls on them.
        try:
            self.browsers_content
        except AttributeError:
            self.browsers_content = ft.Column()
        try:
            self.history_content
        except AttributeError:
            self.history_content = ft.Column()
        try:
            self.analysis_content
        except AttributeError:
            self.analysis_content = ft.Column()
        try:
            self.photos_content
        except AttributeError:
            self.photos_content = ft.Column()
        try:
            self.documents_content
        except AttributeError:
            self.documents_content = ft.Column()
        # Header
        # choose a theme-aware surface-like background for the header so it
        # visually matches the app palette in dark and light modes

        # Header as a Card block to better match the app layout
        header = ft.Card(
            content=ft.Container(
                content=ft.Row([
                    ft.Icon(name="storage", size=40, color=ft.Colors.BLUE_200),
                    ft.Column([
                        ft.Text("Disk Analyzer Pro", size=28, weight=ft.FontWeight.BOLD),
                        ft.Text("Комплексный анализ системы - ВСЕ файлы", size=14, color=ft.Colors.BLUE_100),
                    ], spacing=0),
                ], alignment=ft.MainAxisAlignment.START),
                padding=20,
                border_radius=10,
            ),
            margin=10,
            elevation=3,
        )
        
        # Control Panel
        self.scan_type_dropdown = ft.Dropdown(
            label="Тип сканирования",
            value="full",
            options=[
                ft.dropdown.Option("full", "Полное сканирование системы"),
                ft.dropdown.Option("system_disk", "Сканирование системного диска"),
                ft.dropdown.Option("disk", "Сканирование диска"),
                ft.dropdown.Option("folder", "Сканирование папки"),
            ],
            width=380,
            on_change=self.on_scan_type_changed
        )
        
        self.disk_dropdown = ft.Dropdown(
            label="Выберите диск",
            options=[],
            width=380,
            visible=False
        )
        
        self.folder_selection_row = ft.Row([
            ft.TextField(
                label="Выберите папку для сканирования",
                value="",
                read_only=True,
                expand=True,
            ),
            ft.IconButton(
                icon="folder_open",
                tooltip="Выбрать папку",
                on_click=self.select_folder
            )
        ], visible=False)
        
        self.selected_folder_display = ft.Text("", size=12, color=ft.Colors.GREY_500)
        
        self.scan_button = ft.ElevatedButton(
            text="Начать сканирование",
            icon="search",
            on_click=self.start_scan,
            style=ft.ButtonStyle(
                color=ft.Colors.WHITE,
                bgcolor=ft.Colors.BLUE_600,
                padding=20
            )
        )
        
        self.stop_button = ft.OutlinedButton(
            text="Остановить",
            icon="stop",
            on_click=self.stop_scan,
            disabled=True
        )
        
        self.export_button = ft.OutlinedButton(
            text="Экспорт отчета",
            icon="download",
            on_click=self.export_report,
            disabled=True,
        )
        
        control_panel = ft.Card(
            content=ft.Container(
                content=ft.Column([
                    ft.Text("Управление сканированием", size=18, weight=ft.FontWeight.BOLD),
                    self.scan_type_dropdown,
                    self.disk_dropdown,
                    self.folder_selection_row,
                    self.selected_folder_display,
                    ft.Row([
                        self.scan_button,
                        self.stop_button,
                        self.export_button,
                    ]),
                    ft.Divider(),
                    ft.Row([
                        ft.Icon(name="info", size=16, color=ft.Colors.BLUE_300),
                        ft.Text("Фото фильтруются по размеру > 100 КБ. Находятся ВСЕ файлы.", size=12),
                    ]),
                ], spacing=15),
                padding=20,
            ),
            margin=10,
        )
        
        # Progress Section
        self.progress_bar = ft.ProgressBar(value=0, width=400, color=ft.Colors.BLUE_600)
        self.progress_text = ft.Text("Готов к работе", size=14)
        self.stats_text = ft.Text("", size=12, color=ft.Colors.GREY_400)
        self.results_summary = ft.Text("", size=12, color=ft.Colors.GREY_300)
        self._update_results_summary(force=True)
        
        progress_section = ft.Card(
            content=ft.Container(
                content=ft.Row(
                    [
                        ft.Column([
                            ft.Text("Ход выполнения", size=18, weight=ft.FontWeight.BOLD),
                                ft.Row([
                                        ft.Column([self.progress_bar, ft.Container(height=8), self.progress_text], spacing=6, horizontal_alignment=ft.CrossAxisAlignment.START),
                                    ft.Container(width=20),
                                    ft.Column([self.stats_text, ft.Container(height=6), self.results_summary], width=300, horizontal_alignment=ft.CrossAxisAlignment.END),
                                ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN, vertical_alignment=ft.CrossAxisAlignment.START),
                        ], spacing=10),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.START
                ),
                padding=20,
            ),
            margin=10,
        )
        
        # Results Tabs - initialize without plugins first
        self.results_tabs = ft.Tabs(
            selected_index=0,
            animation_duration=300,
            tabs=[],
            expand=True,
        )
        self._update_results_tabs()
        
        # Define Views
        self.scan_view = ft.Container(
            content=ft.Column([
                control_panel,
                progress_section,
            ], spacing=10),
            padding=10,
            expand=True
        )
        
        self.results_view = ft.Container(
            content=ft.Column([
                ft.Text("Результаты сканирования", size=20, weight=ft.FontWeight.BOLD),
                self.results_tabs,
            ], spacing=10, expand=True),
            padding=10,
            expand=True
        )

        # Navigation Rail
        self.nav_rail = ft.NavigationRail(
            selected_index=0,
            label_type=ft.NavigationRailLabelType.ALL,
            min_width=100,
            min_extended_width=200,
            group_alignment=-0.9,
            destinations=[
                ft.NavigationRailDestination(
                    icon=ft.Icons.PLAY_ARROW_OUTLINED, 
                    selected_icon=ft.Icons.PLAY_ARROW, 
                    label="Сканирование"
                ),
                ft.NavigationRailDestination(
                    icon=ft.Icons.LIST_OUTLINED, 
                    selected_icon=ft.Icons.LIST, 
                    label="Результаты",
                    disabled=True  # Initially disabled
                ),
            ],
            on_change=self.on_nav_change,
        )

        # Content Area
        self.content_area = ft.Container(content=self.scan_view, expand=True)

        # Main Layout: header on top, then row with rail and content
        main_layout = ft.Row(
            [
                self.nav_rail,
                ft.VerticalDivider(width=1),
                self.content_area,
            ],
            expand=True,
        )

        main_content = ft.Container(
            content=ft.Column([
                    header,
                    main_layout,
                ], spacing=10),
            expand=True,
        )

        self.page.add(main_content)

    def on_nav_change(self, e):
        """Switch between Scan and Results views"""
        self.content_area.content = None
        if e.control.selected_index == 0:
            self.content_area.content = self.scan_view
        elif e.control.selected_index == 1:
            self.content_area.content = self.results_view
        self.content_area.update()
    
    def on_scan_type_changed(self, e):
        """Обработчик изменения типа сканирования"""
        self.current_scan_type = self.scan_type_dropdown.value
        self.folder_selection_row.visible = (self.current_scan_type == "folder")
        self.disk_dropdown.visible = (self.current_scan_type == "disk")
        
        if self.current_scan_type == "disk":
            self._update_disk_list()
            
        self.selected_folder_display.value = f"Выбранная папка: {self.selected_folder}" if self.selected_folder else "Папка не выбрана"
        self.page.update()

    def _list_available_disks(self):
        if os.name != 'nt':
            return ['/']

        import string
        try:
            from ctypes import windll
        except ImportError:
            windll = None

        drives = []
        if windll is not None:
            try:
                bitmask = windll.kernel32.GetLogicalDrives()
                for letter in string.ascii_uppercase:
                    if bitmask & 1:
                        drives.append(f"{letter}:\\")
                    bitmask >>= 1
            except Exception:
                drives = []

        if not drives:
            for letter in string.ascii_uppercase:
                path = f"{letter}:\\"
                if os.path.exists(path):
                    drives.append(path)

        return drives

    def _update_disk_list(self):
        """Обновляет список доступных дисков"""
        drives = self._list_available_disks()
        self.disk_dropdown.options = [ft.dropdown.Option(d, d) for d in drives]
        if drives and not self.disk_dropdown.value:
            self.disk_dropdown.value = drives[0]

    def _get_system_disk_path(self) -> str:
        if os.name == 'nt':
            drive = os.environ.get('SystemDrive', 'C:')
            if not drive.endswith('\\'):
                drive = f"{drive}\\"
            return drive
        return '/'

    def _get_full_scan_paths(self):
        disks = self._list_available_disks()
        if disks:
            return disks
        if getattr(self, '_default_search_paths', None):
            return list(self._default_search_paths)
        return list(getattr(self.analyzer, 'search_paths', []))
    
    def select_folder(self, e):
        """Выбор папки для сканирования"""
        if self.file_picker:
            self.file_picker.get_directory_path("Выберите папку для сканирования")
    
    def create_browsers_tab(self):
        """Вкладка браузеров"""
        # disable internal scrolling to keep UI stable
        self.browsers_content = ft.Column()
        return ft.Container(
            content=self.browsers_content,
            padding=20,
        )
    
    def create_history_tab(self):
        """Вкладка истории"""
        self.history_content = ft.Column()
        return ft.Container(
            content=self.history_content,
            padding=20,
        )
    
    def create_analysis_tab(self):
        """Вкладка анализа истории"""
        self.analysis_content = ft.Column()
        return ft.Container(
            content=self.analysis_content,
            padding=20,
        )
    
    def create_photos_tab(self):
        """Вкладка фото"""
        if getattr(self, 'photos_content', None) is None:
            self.photos_content = ft.Column(expand=True)
        return ft.Container(content=self.photos_content, padding=20)
    
    def create_documents_tab(self):
        """Вкладка документов"""
        if getattr(self, 'documents_content', None) is None:
            self.documents_content = ft.Column(expand=True)
        return ft.Container(content=self.documents_content, padding=20)

    def create_videos_tab(self):
        """Вкладка видео"""
        if getattr(self, 'videos_content', None) is None:
            self.videos_content = ft.Column(expand=True)
        return ft.Container(content=self.videos_content, padding=20)

    def create_audio_tab(self):
        """Вкладка аудио"""
        if getattr(self, 'audio_content', None) is None:
            self.audio_content = ft.Column(expand=True)
        return ft.Container(content=self.audio_content, padding=20)

    def create_archives_tab(self):
        """Вкладка архивы"""
        if getattr(self, 'archives_content', None) is None:
            self.archives_content = ft.Column(expand=True)
        return ft.Container(content=self.archives_content, padding=20)
    
    def _update_results_tabs(self):
        """Обновление вкладок результатов с добавлением вкладок плагинов"""
        tabs_list = [
            ft.Tab(
                text="Фото",
                icon="photo",
                content=self.create_photos_tab(),
            ),
            ft.Tab(
                text="Документы",
                icon="description",
                content=self.create_documents_tab(),
            ),
            ft.Tab(
                text="Видео",
                icon="movie",
                content=self.create_videos_tab(),
            ),
            ft.Tab(
                text="Аудио",
                icon="audiotrack",
                content=self.create_audio_tab(),
            ),
            ft.Tab(
                text="Архивы",
                icon="folder_zip",
                content=self.create_archives_tab(),
            ),
        ]
        
        # Добавить вкладки для каждого загруженного плагина
        for plugin in getattr(self, 'plugins', []):
            allowed = getattr(plugin, 'allowed_scan_types', None)
            if allowed is not None:
                try:
                    allowed_set = set(allowed)
                except Exception:
                    continue
                if allowed_set and self.current_scan_type not in allowed_set:
                    continue

            try:
                plugin_name = getattr(plugin, 'verbose_name', plugin.name)
                plugin_content = ft.Column(scroll=ft.ScrollMode.AUTO, expand=True)
                # Сохранить ссылку на контейнер для позднего обновления
                if not hasattr(self, 'plugin_contents'):
                    self.plugin_contents = {}
                self.plugin_contents[plugin.name] = plugin_content
                
                # Получаем иконку плагина
                plugin_icon = getattr(plugin, 'tab_icon', "extension")
                
                tabs_list.append(ft.Tab(
                    text=plugin_name,
                    icon=plugin_icon,
                    content=ft.Container(
                        content=plugin_content,
                        padding=20,
                    ),
                ))
            except Exception as e:
                print(f"Error adding plugin tab: {e}")
        
        self.results_tabs.tabs = tabs_list
    
    def start_scan(self, e):
        """Запуск сканирования"""
        if self.current_scan_type == "folder" and not self.selected_folder:
            self.show_snackbar("Пожалуйста, выберите папку для сканирования", is_error=True)
            return
        
        if self.current_scan_type == "folder" and not os.path.exists(self.selected_folder):
            self.show_snackbar("Выбранная папка не существует", is_error=True)
            return
        
        self.is_scanning = True
        self.scan_button.disabled = True
        self.stop_button.disabled = False
        self.progress_bar.value = 0
        # disable export while scanning
        try:
            self.export_button.disabled = True
        except Exception:
            pass
        
        scan_type_text = "папки" if self.current_scan_type == "folder" else "системы"
        self.progress_text.value = f"Подготовка к сканированию {scan_type_text}..."
        
        # Очистка предыдущих результатов
        self.clear_results()
        
        self.page.update()
        
        # Запуск сканирования в отдельном потоке
        scan_thread = threading.Thread(target=self.run_scan)
        scan_thread.daemon = True
        scan_thread.start()
    
    def stop_scan(self, e):
        """Остановка сканирования"""
        try:
            self.analyzer.request_stop()
        except Exception:
            pass
        self.is_scanning = False
        self.scan_button.disabled = False
        self.stop_button.disabled = True
        self.progress_text.value = "Сканирование остановлено"
        self.page.update()
    
    def export_report(self, e):
        """Экспорт отчета"""
        print("DEBUG: Export button clicked")
        try:
            # Disable button to prevent multiple clicks
            if getattr(self, 'export_button', None):
                self.export_button.disabled = True
                # We will update the page at the end to show the dialog AND disabled button

            # Ensure file_picker exists
            if not getattr(self, 'file_picker', None):
                try:
                    self.file_picker = ft.FilePicker(on_result=self.on_folder_selected)
                    self.page.overlay.append(self.file_picker)
                    # Force update to register overlay if it wasn't there
                    self.page.update()
                except Exception as ex:
                    print(f"DEBUG: FilePicker creation failed: {ex}")
                    self.show_snackbar("Не удалось инициализировать выбор папки", is_error=True)
                    if getattr(self, 'export_button', None):
                        self.export_button.disabled = False
                        self.page.update()
                    return

            # prepare dialog fields
            self._save_name_field = ft.TextField(label="Имя файла", value="disk_analysis_report.xlsx", width=400)
            self._save_dir_label = ft.Text("Папка сохранения: не выбрана", size=12)
            self._export_files_checkbox = ft.Checkbox(label="Экспортировать найденные файлы", value=False)
            self._save_dir_temp = None 

            def on_choose_folder(e):
                self._awaiting_save_path = True
                try:
                    self.file_picker.get_directory_path("Выберите папку для сохранения отчета")
                except Exception:
                    self.file_picker.get_directory_path()

            def on_confirm(e):
                fname = (self._save_name_field.value or "").strip()
                save_dir = self._save_dir_temp
                export_files = self._export_files_checkbox.value
                
                if not fname:
                    self.show_snackbar("Введите имя файла", is_error=True)
                    return
                if not save_dir or not os.path.isdir(save_dir):
                    self.show_snackbar("Выберите папку для сохранения", is_error=True)
                    return

                name_root, ext = os.path.splitext(fname)
                if ext and ext.lower() != '.xlsx':
                    self.show_snackbar("Расширение должно быть .xlsx", is_error=True)
                    return
                if not ext:
                    fname = f"{fname}.xlsx"

                # Close dialog
                if hasattr(self.page, "close"):
                    self.page.close(self._save_dialog)
                else:
                    self._save_dialog.open = False
                    self.page.update()

                output_file = os.path.join(save_dir, fname)
                
                # Disable scan button
                if getattr(self, 'scan_button', None):
                    self.scan_button.disabled = True
                    self.page.update()
                
                self._start_export_in_background(output_file, export_files=export_files)

            def on_cancel(e):
                # Close dialog
                if hasattr(self.page, "close"):
                    self.page.close(self._save_dialog)
                else:
                    self._save_dialog.open = False
                    self.page.update()
                
                # Re-enable export button
                if getattr(self, 'export_button', None):
                    self.export_button.disabled = False
                    self.page.update()

            self._save_dialog = ft.AlertDialog(
                title=ft.Text("Сохранить отчет"),
                content=ft.Column([
                    self._save_name_field,
                    ft.Row([ft.ElevatedButton("Выбрать папку", on_click=on_choose_folder), self._save_dir_label], spacing=12),
                    self._export_files_checkbox,
                ], spacing=12, height=200),
                actions=[
                    ft.ElevatedButton("Сохранить", on_click=on_confirm),
                    ft.TextButton("Отмена", on_click=on_cancel),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )

            # Open dialog using modern or legacy method
            if hasattr(self.page, "open"):
                self.page.open(self._save_dialog)
                self.page.update()
            else:
                self.page.dialog = self._save_dialog
                self._save_dialog.open = True
                self.page.update()

        except Exception as e:
            print(f"DEBUG: Export error: {e}")
            if getattr(self, 'export_button', None):
                self.export_button.disabled = False
                self.page.update()
            self.show_snackbar(f"Ошибка: {e}", is_error=True)
    
    def run_scan(self):
        """Выполнение сканирования в отдельном потоке"""
        try:
            if self.current_scan_type == "folder":
                self.run_folder_scan()
            elif self.current_scan_type == "disk":
                self.run_disk_scan()
            elif self.current_scan_type == "system_disk":
                self.run_system_disk_scan()
            else:
                self.run_full_scan()
        except Exception as e:
            print(f"CRITICAL SCAN ERROR: {e}")
            traceback.print_exc()
            self.show_snackbar(f"Ошибка сканирования: {str(e)}", is_error=True)
        finally:
            self.is_scanning = False
            self.enable_scan_button()
            self.enable_results_tab()
    
    def enable_results_tab(self):
        """Включает вкладку результатов"""
        if len(self.nav_rail.destinations) > 1:
            self.nav_rail.destinations[1].disabled = False
            self.nav_rail.update()

    def run_full_scan(self):
        """Полное сканирование всех обнаруженных дисков"""
        if not self.is_scanning:
            return

        full_paths = self._get_full_scan_paths()
        if not full_paths:
            self.show_snackbar("Не удалось определить диски для сканирования", is_error=True)
            return

        total_disks = len(full_paths)
        aggregated_results = self._init_results_container()

        for idx, disk_path in enumerate(full_paths):
            if not self.is_scanning:
                break
            disk_label = disk_path.rstrip("\\/") or disk_path
            self._active_full_scan_disk = disk_label

            try:
                self.progress_text.value = f"Сканирование диска {disk_label} ({idx + 1}/{total_disks})"
                self.progress_bar.value = idx / total_disks
                self.page.update()
            except Exception:
                pass

            disk_results = self.scan_service.perform_scan(
                "full",
                search_paths=[disk_path],
                progress_callback=lambda type_name, scanned, total, di=idx, dl=disk_label: self._full_scan_progress(type_name, scanned, total, di, total_disks, dl),
            )

            aggregated_results = self._merge_scan_results(aggregated_results, disk_results)

            try:
                self.progress_bar.value = (idx + 1) / total_disks
                self.page.update()
            except Exception:
                pass

        self._active_full_scan_disk = None
        if not self.is_scanning:
            return
        self._handle_scan_results(aggregated_results)
    
    def run_folder_scan(self):
        """Сканирование выбранной папки"""
        if not self.is_scanning:
            return
        self.update_progress(f"Сканирование папки: {self.selected_folder}", 10)
        results = self.scan_service.perform_scan(
            "folder",
            target_path=self.selected_folder,
            progress_callback=self.update_type_progress,
        )
        if not self.is_scanning:
            return
        self._handle_scan_results(results)
    
    def run_disk_scan(self):
        """Сканирование выбранного диска"""
        selected_disk = self.disk_dropdown.value
        if not selected_disk:
            self.show_snackbar("Выберите диск для сканирования", is_error=True)
            return

        self.update_progress(f"Сканирование диска: {selected_disk}", 10)
        
        results = self.scan_service.perform_scan(
            "disk",
            target_path=selected_disk,
            progress_callback=self.update_type_progress,
        )
        if not self.is_scanning:
            return
        header = f"Сканирование диска: {selected_disk}"
        self._handle_scan_results(results, header)

    def run_system_disk_scan(self):
        """Сканирование системного диска"""
        system_disk = self._get_system_disk_path()
        if not system_disk or not os.path.exists(system_disk):
            self.show_snackbar("Не удалось определить системный диск", is_error=True)
            return

        self.update_progress(f"Сканирование системного диска: {system_disk}", 10)
        results = self.scan_service.perform_scan(
            "system_disk",
            target_path=system_disk,
            progress_callback=self.update_type_progress,
        )
        if not self.is_scanning:
            return
        header = f"Системный диск: {system_disk}"
        self._handle_scan_results(results, header)

    def _handle_scan_results(self, results, stats_header: str | None = None):
        current_plugins = self.scan_results.get('plugins', {})
        self.scan_results = dict(results)
        self.scan_results['plugins'] = current_plugins

        self.display_photos(results.get('photos', []))
        self.display_documents(results.get('documents', []))
        self.display_videos(results.get('videos', []))
        self.display_audio(results.get('audio', []))
        self.display_archives(results.get('archives', []))

        stats_msg = self.scan_service.build_stats_message(results, stats_header)
        self.update_stats(stats_msg)
        self._update_results_summary(force=True)

        try:
            if getattr(self, 'plugins', None):
                self.update_progress("Выполняются плагины...", 85)
            self.run_plugins_scan()
        except Exception:
            pass

        self.update_progress("Сканирование завершено!", 100)
        self._last_progress_update_ts = 0.0

    def _init_results_container(self):
        return {
            'photos': [],
            'documents': [],
            'videos': [],
            'audio': [],
            'archives': [],
        }

    def _update_directory_status(self, directory):
        if not directory:
            return

        now = time.perf_counter()
        last = getattr(self, '_last_dir_update_ts', 0.0)
        if (now - last) < 0.1:
            return
        self._last_dir_update_ts = now

        dir_path = str(directory)

        try:
            self.progress_text.value = dir_path
            self.page.update()
        except Exception:
            pass

    def _merge_scan_results(self, base, new):
        if not base:
            base = self._init_results_container()
        if not new:
            return base
        for key, value in new.items():
            if key not in base:
                base[key] = [] if isinstance(value, list) else value
            if isinstance(value, list):
                base[key].extend(value)
            else:
                base[key] = value
        return base

    def _update_results_summary(self, force: bool = False):
        try:
            now = time.perf_counter()
            last = getattr(self, '_last_summary_update_ts', 0.0)
            if not force and (now - last) < 0.1:
                return
            self._last_summary_update_ts = now

            summary = self._format_counts_text()
            if self.stats_text is not None:
                self.stats_text.value = summary
                self.stats_text.update()
        except Exception:
            pass

    def _format_counts_text(self) -> str:
        base_order = ["Фото", "Документы", "Видео", "Аудио", "Архивы", "История", "Пароли"]
        lines = []
        seen = set()

        for label in base_order:
            count = self.scan_counts.get(label, (0, 0))[0]
            lines.append(f"{label}: {count}")
            seen.add(label)

        for label, (count, _) in self.scan_counts.items():
            if label in seen:
                continue
            if label and not label.lower().startswith("сканирование"):
                lines.append(f"{label}: {count}")

        filtered = [line for line in lines if line and not line.lower().startswith("сканирование")]
        return "\n".join(filtered)

    def _full_scan_progress(self, type_name, scanned, total, disk_index, total_disks, disk_label):
        if type_name == '__dir__':
            self.update_type_progress(type_name, scanned, total)
            return

        self.update_type_progress(type_name, scanned, total)

        try:
            span = 1 / max(total_disks, 1)
            ratio = 0
            if total not in (None, 0):
                ratio = min(max(scanned / max(total, 1), 0), 1)
            self.progress_bar.value = (disk_index * span) + (span * ratio)
        except Exception:
            pass

        try:
            self.page.update()
        except Exception:
            pass
    
    def hide_browser_tabs(self):
        """Скрыть вкладки связанные с браузерами для папочного сканирования"""
        # Скрываем вкладки браузеров
        for i, tab in enumerate(self.results_tabs.tabs):
            if tab.text in ["Браузеры", "История", "Анализ", "Пароли"]:
                tab.visible = False
        
        # Переключаем на первую активную вкладку (Фото)
        self.results_tabs.selected_index = 3  # Вкладка "Фото"
        self.page.update()
    
    def show_all_tabs(self):
        """Показать все вкладки для полного сканирования"""
        for tab in self.results_tabs.tabs:
            tab.visible = True
        self.page.update()

    def _start_export_in_background(self, output_file: str, export_files: bool = False):
        """Start the export process in a background thread using given output file path."""
        def progress_cb(message, percent=None):
            try:
                if percent is not None:
                    self.progress_bar.value = percent / 100.0
                self.progress_text.value = message
                self.page.update()
            except Exception:
                pass

        def _run():
            try:
                try:
                    export_to_xlsx(self.scan_results, self.plugins, output_file, progress_callback=progress_cb)

                    if export_files:
                        copy_found_files(self.scan_results, os.path.dirname(output_file), progress_callback=progress_cb)
                        self.show_snackbar(f"Отчет и файлы сохранены в: {os.path.dirname(output_file)}")
                    else:
                        self.show_snackbar(f"XLSX-отчет сохранён: {output_file}")

                except ImportError:
                    self.show_snackbar("Для экспорта в XLSX требуется пакет 'openpyxl'. Установите: pip install openpyxl", is_error=True)
                except Exception as ex:
                    self.show_snackbar(f"Ошибка при сохранении отчета: {ex}", is_error=True)
            finally:
                try:
                    if getattr(self, 'export_button', None):
                        self.export_button.disabled = False
                    if getattr(self, 'scan_button', None):
                        self.scan_button.disabled = False
                    # Reset progress bar and text to neutral state
                    self.progress_bar.value = 0
                    self.progress_text.value = "Готово"
                    self.page.update()
                except Exception:
                    pass

        th = threading.Thread(target=_run, daemon=True)
        th.start()
    
    def update_progress(self, message, progress):
        """Обновление прогресса"""
        now = time.perf_counter()
        last = getattr(self, '_last_progress_update_ts', 0.0)
        if progress < 100 and (now - last) < 0.1:
            return

        self._last_progress_update_ts = now
        self.progress_text.value = message
        self.progress_bar.value = progress / 100
        self.page.update()

    def update_type_progress(self, type_name: str, scanned: int, total: int | None = None):
        """Update detailed scanned/total text for a given type.

        If total is None, it will display scanned/ scanned.
        """
        if type_name == '__dir__':
            self._update_directory_status(scanned)
            return

        # remember counts
        total_display = scanned if total is None else total
        label = self._get_type_label(type_name)
        self.scan_counts[label] = (scanned, total_display)
        self._update_results_summary()

        # Update main progress text inline for types like Документы/Фото/История/Пароли
        # Update only every 500 items to avoid UI thrashing, and also show initial few.
        try:
            should_update = (scanned <= 10) or (scanned % 500 == 0)
        except Exception:
            should_update = False

        if should_update:
            # Only append the count if the current progress_text mentions this activity
            current_msg = (self.progress_text.value or "").lower()
            type_key = type_name.lower()
            # map english->russian variants if necessary
            mappings = {
                'documents': 'документ',
                'documents': 'документ',
                'photos': 'фото',
                'history': 'история',
                'passwords': 'парол',
                'browsers': 'браузер',
                'analysis': 'анализ',
            }

            contains = False
            try:
                # check simple russian keywords first
                if 'документ' in type_key or 'документы' in type_key:
                    contains = 'документ' in current_msg
                elif 'фото' in type_key or 'photo' in type_key:
                    contains = 'фото' in current_msg or 'photo' in current_msg
                elif 'история' in type_key or 'history' in type_key:
                    contains = 'история' in current_msg
                elif 'парол' in type_key or 'password' in type_key:
                    contains = 'парол' in current_msg or 'password' in current_msg
                elif 'брауз' in type_key or 'browser' in type_key:
                    contains = 'брауз' in current_msg or 'browser' in current_msg
                elif 'анализ' in type_key or 'analysis' in type_key:
                    contains = 'анализ' in current_msg or 'analysis' in current_msg
            except Exception:
                contains = False

            if contains:
                # determine base message without any previous "- найдено" suffix
                base = self.progress_text.value or ""
                try:
                    for sep in [' - найдено', ' — найдено', ' — найдено:']:
                        if sep in base:
                            base = base.split(sep)[0]
                            break
                except Exception:
                    pass

                # format as requested: "Поиск фото... - найдено 1000"
                self.progress_text.value = f"{base} - найдено {scanned}"
                self.page.update()
    
    def update_stats(self, stats_msg):
        """Обновление статистики"""
        header_line = ""
        if stats_msg:
            lines = stats_msg.splitlines()
            if lines:
                first = lines[0]
                if ':' not in first:
                    header_line = first
        self.results_summary.value = header_line
        self.results_summary.update()

    def _get_type_label(self, type_name: str | None) -> str:
        mapping = {
            'photos': 'Фото',
            'documents': 'Документы',
            'videos': 'Видео',
            'audio': 'Аудио',
            'archives': 'Архивы',
            'history': 'История',
            'passwords': 'Пароли',
            'browsers': 'Браузеры',
            'analysis': 'Анализ',
        }
        key = (type_name or '').lower()
        return mapping.get(key, type_name or '')

    def _reset_scan_counts(self):
        base_labels = ["Фото", "Документы", "Видео", "Аудио", "Архивы", "История", "Пароли"]
        self.scan_counts = {label: (0, 0) for label in base_labels}
    
    def enable_scan_button(self):
        """Включение кнопки сканирования"""
        self.scan_button.disabled = False
        self.stop_button.disabled = True
        # enable export now that a scan finished
        try:
            self.export_button.disabled = False
        except Exception:
            pass
        # Показываем все вкладки после завершения сканирования
        self.show_all_tabs()
        
        self.page.update()
    
    def clear_results(self):
        """Очистка результатов"""
        for attr in ('browsers_content', 'history_content', 'analysis_content', 'photos_content', 'documents_content', 'passwords_content'):
            c = getattr(self, attr, None)
            try:
                if c and hasattr(c, 'controls'):
                    c.controls.clear()
            except Exception:
                pass
        # Clear plugin results cache if present
        try:
            pr = self.scan_results.get('plugins')
            if pr is not None:
                self.scan_results['plugins'] = {}
        except Exception:
            pass
        self._reset_scan_counts()
        self._update_results_summary(force=True)
        try:
            self.page.update()
        except Exception:
            pass

    def load_plugins(self):
        """Discover and load plugin modules from the `plugins` folder.

        Each module should expose one or more classes inheriting from PluginBase.
        Instances are created with no arguments and appended to `self.plugins`.
        """
        from plugins.plugin_base import PluginBase

        self._ensure_plugin_import_path()

        seen_modules: set[str] = set()

        for module_name, spec in self._iter_plugin_specs():
            if module_name in seen_modules:
                continue
            seen_modules.add(module_name)

            try:
                mod = self._import_plugin_module(module_name, spec)
            except Exception:
                traceback.print_exc()
                continue

            for _, obj in inspect.getmembers(mod, inspect.isclass):
                try:
                    if issubclass(obj, PluginBase) and obj is not PluginBase:
                        try:
                            inst = obj()
                            self.plugins.append(inst)
                        except Exception:
                            traceback.print_exc()
                except Exception:
                    continue
        
        # Обновить вкладки результатов с добавлением вкладок плагинов
        try:
            if hasattr(self, 'results_tabs'):
                self._update_results_tabs()
        except Exception:
            pass
        
        # Recreate runner to include newly loaded plugins
        self.plugin_runner = PluginRunner(self.plugins)

    def _get_plugins_directory(self) -> str | None:
        """Resolve the directory containing plugin modules across run modes."""
        candidates = []
        try:
            base_dir = Path(__file__).resolve().parent
            candidates.append(base_dir / 'plugins')
        except Exception:
            pass

        meipass = getattr(sys, '_MEIPASS', None)
        if meipass:
            candidates.append(Path(meipass) / 'plugins')

        candidates.append(Path.cwd() / 'plugins')

        for candidate in candidates:
            try:
                if candidate.is_dir():
                    return str(candidate)
            except Exception:
                continue
        return None

    def _ensure_plugin_import_path(self):
        try:
            plugin_dir = self._get_plugins_directory()
            if not plugin_dir:
                return
            parent_dir = os.path.dirname(plugin_dir)
            if parent_dir and parent_dir not in sys.path:
                sys.path.insert(0, parent_dir)
        except Exception:
            pass

    def _iter_plugin_specs(self):
        """Generate (module_name, spec) pairs for plugin modules."""
        yielded: set[str] = set()

        plugin_dir = self._get_plugins_directory()
        if plugin_dir:
            for fname in os.listdir(plugin_dir):
                if not fname.endswith('.py'):
                    continue
                if fname in ('__init__.py', 'plugin_base.py'):
                    continue
                mod_name = f"plugins.{os.path.splitext(fname)[0]}"
                mod_path = os.path.join(plugin_dir, fname)
                try:
                    spec = importlib.util.spec_from_file_location(mod_name, mod_path)
                except Exception:
                    continue
                if not spec or not spec.loader:
                    continue
                yielded.add(mod_name)
                yield mod_name, spec

        try:
            import plugins as plugins_pkg
        except Exception:
            return

        pkg_prefix = plugins_pkg.__name__ + "."
        for _, name, ispkg in pkgutil.iter_modules(plugins_pkg.__path__, pkg_prefix):
            if ispkg:
                continue
            if name.endswith('.plugin_base'):
                continue
            if name in yielded:
                continue
            yield name, None

    def _import_plugin_module(self, module_name: str, spec):
        if spec is None:
            return importlib.import_module(module_name)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        loader = getattr(spec, 'loader', None)
        if loader:
            loader.exec_module(module)
        return module

    def _resolve_asset_path(self, relative_path: str) -> str | None:
        """Locate packaged assets both in dev mode and PyInstaller bundles."""
        rel = Path(relative_path)
        candidates = []
        try:
            candidates.append((Path(__file__).resolve().parent / rel))
        except Exception:
            pass
        meipass = getattr(sys, '_MEIPASS', None)
        if meipass:
            candidates.append(Path(meipass) / rel)
        candidates.append(Path.cwd() / rel)
        for candidate in candidates:
            try:
                if candidate.is_file():
                    return str(candidate)
            except Exception:
                continue
        return None

    def run_plugins_scan(self):
        """Delegate plugin scans to PluginRunner and cache results."""
        if not getattr(self, 'plugins', None):
            return

        plugin_runner = getattr(self, 'plugin_runner', None)
        if plugin_runner is None:
            return

        try:
            paths = getattr(self.analyzer, 'search_paths', []) or []
        except Exception:
            paths = []

        def plugin_status(plugin, message=None, percent=None):
            try:
                if percent is not None:
                    percent = max(0, min(100, percent))
                    self.progress_bar.value = percent / 100.0
            except Exception:
                pass

            try:
                plugin_label = getattr(plugin, 'verbose_name', getattr(plugin, 'name', ''))
                if message:
                    label = f"{plugin_label}: {message}" if plugin_label else message
                else:
                    label = plugin_label
                if label:
                    self.progress_text.value = label
                    self.page.update()
            except Exception:
                pass

        plugin_results = plugin_runner.run(
            search_paths=paths,
            scan_type=self.current_scan_type,
            status_callback=plugin_status,
        )

        if not plugin_results:
            return

        self.scan_results.setdefault('plugins', {}).update(plugin_results)

        try:
            if hasattr(self, 'results_tabs'):
                self._update_results_tabs()
        except Exception:
            pass

        self._render_plugin_results(plugin_results)

    def display_photos(self, photos):
        """Отображение найденных фото"""
        self.photos_content.controls.clear()
        
        if not photos:
            self.photos_content.controls.append(ft.Text("Фото не найдены"))
            self.page.update()
            return

        photos.sort(key=lambda x: x.get('modified', datetime.min), reverse=True)
        display_items = photos[:100]
        
        rows = []
        for item in display_items:
            mod_date = item.get('modified', '')
            if isinstance(mod_date, datetime):
                date_str = mod_date.strftime("%d.%m.%Y %H:%M")
            else:
                date_str = str(mod_date)

            rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Icon(ft.Icons.IMAGE, size=16)),
                        ft.DataCell(ft.Text(os.path.basename(item['path']), overflow=ft.TextOverflow.ELLIPSIS, size=12)),
                        ft.DataCell(ft.Text(f"{item['size_kb']:.1f} KB", size=12)),
                        ft.DataCell(ft.Text(item['extension'], size=12)),
                        ft.DataCell(ft.Text(date_str, size=12)),
                    ],
                    on_select_changed=lambda e, p=item['path']: os.startfile(p) if os.name == 'nt' else None,
                )
            )
            
        self.photos_content.controls.append(
            ft.Column([
                ft.Text(f"Найдено фото: {len(photos)} (показаны первые {len(display_items)})", size=16, weight=ft.FontWeight.BOLD),
                ft.DataTable(
                    columns=[
                        ft.DataColumn(ft.Text("")),
                        ft.DataColumn(ft.Text("Имя")),
                        ft.DataColumn(ft.Text("Размер")),
                        ft.DataColumn(ft.Text("Тип")),
                        ft.DataColumn(ft.Text("Дата изменения")),
                    ],
                    rows=rows,
                    column_spacing=20,
                )
            ], scroll=ft.ScrollMode.AUTO, expand=True)
        )
        self.page.update()

    def _render_plugin_results(self, plugin_results):
        if not plugin_results or not getattr(self, 'plugins', None):
            return

        plugin_contents = getattr(self, 'plugin_contents', {})
        for plugin in self.plugins:
            result = plugin_results.get(plugin.name)
            target = plugin_contents.get(plugin.name)
            if result is None or target is None:
                continue

            target.controls.clear()
            try:
                if hasattr(plugin, 'get_results_content'):
                    content = plugin.get_results_content(result, page=self.page)
                else:
                    content = None
            except Exception as exc:
                content = ft.Text(f"Ошибка отображения плагина: {exc}", color=ft.Colors.RED)

            if content is None:
                content = ft.Text("Нет данных", size=14)

            if isinstance(content, ft.Control):
                target.controls.append(content)
            elif isinstance(content, (list, tuple)):
                target.controls.extend(content)
            else:
                target.controls.append(ft.Text(str(content)))

        try:
            self.page.update()
        except Exception:
            pass

    def display_documents(self, documents):
        """Отображение найденных документов"""
        self.documents_content.controls.clear()
        
        if not documents:
            self.documents_content.controls.append(ft.Text("Документы не найдены"))
            self.page.update()
            return

        documents.sort(key=lambda x: x.get('modified', datetime.min), reverse=True)
        display_items = documents[:100]
        
        rows = []
        for item in display_items:
            mod_date = item.get('modified', '')
            if isinstance(mod_date, datetime):
                date_str = mod_date.strftime("%d.%m.%Y %H:%M")
            else:
                date_str = str(mod_date)

            rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Icon(ft.Icons.DESCRIPTION, size=16)),
                        ft.DataCell(ft.Text(os.path.basename(item['path']), overflow=ft.TextOverflow.ELLIPSIS, size=12)),
                        ft.DataCell(ft.Text(f"{item['size_kb']:.1f} KB", size=12)),
                        ft.DataCell(ft.Text(item['extension'], size=12)),
                        ft.DataCell(ft.Text(date_str, size=12)),
                    ],
                    on_select_changed=lambda e, p=item['path']: os.startfile(p) if os.name == 'nt' else None,
                )
            )
            
        self.documents_content.controls.append(
            ft.Column([
                ft.Text(f"Найдено документов: {len(documents)} (показаны первые {len(display_items)})", size=16, weight=ft.FontWeight.BOLD),
                ft.DataTable(
                    columns=[
                        ft.DataColumn(ft.Text("")),
                        ft.DataColumn(ft.Text("Имя")),
                        ft.DataColumn(ft.Text("Размер")),
                        ft.DataColumn(ft.Text("Тип")),
                        ft.DataColumn(ft.Text("Дата изменения")),
                    ],
                    rows=rows,
                    column_spacing=20,
                )
            ], scroll=ft.ScrollMode.AUTO, expand=True)
        )
        self.page.update()

    def display_videos(self, videos):
        """Отображение найденных видео"""
        self.videos_content.controls.clear()
        
        if not videos:
            self.videos_content.controls.append(ft.Text("Видео не найдены"))
            self.page.update()
            return

        videos.sort(key=lambda x: x.get('modified', datetime.min), reverse=True)
        display_items = videos[:100]
        
        rows = []
        for item in display_items:
            mod_date = item.get('modified', '')
            if isinstance(mod_date, datetime):
                date_str = mod_date.strftime("%d.%m.%Y %H:%M")
            else:
                date_str = str(mod_date)

            rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Icon(ft.Icons.MOVIE, size=16)),
                        ft.DataCell(ft.Text(os.path.basename(item['path']), overflow=ft.TextOverflow.ELLIPSIS, size=12)),
                        ft.DataCell(ft.Text(f"{item['size_kb']:.1f} KB", size=12)),
                        ft.DataCell(ft.Text(item['extension'], size=12)),
                        ft.DataCell(ft.Text(date_str, size=12)),
                    ],
                    on_select_changed=lambda e, p=item['path']: os.startfile(p) if os.name == 'nt' else None,
                )
            )
            
        self.videos_content.controls.append(
            ft.Column([
                ft.Text(f"Найдено видео: {len(videos)} (показаны первые {len(display_items)})", size=16, weight=ft.FontWeight.BOLD),
                ft.DataTable(
                    columns=[
                        ft.DataColumn(ft.Text("")),
                        ft.DataColumn(ft.Text("Имя")),
                        ft.DataColumn(ft.Text("Размер")),
                        ft.DataColumn(ft.Text("Тип")),
                        ft.DataColumn(ft.Text("Дата изменения")),
                    ],
                    rows=rows,
                    column_spacing=20,
                )
            ], scroll=ft.ScrollMode.AUTO, expand=True)
        )
        self.page.update()

    def display_audio(self, audio):
        """Отображение найденных аудио"""
        self.audio_content.controls.clear()
        
        if not audio:
            self.audio_content.controls.append(ft.Text("Аудио не найдено"))
            self.page.update()
            return

        audio.sort(key=lambda x: x.get('modified', datetime.min), reverse=True)
        display_items = audio[:100]
        
        rows = []
        for item in display_items:
            mod_date = item.get('modified', '')
            if isinstance(mod_date, datetime):
                date_str = mod_date.strftime("%d.%m.%Y %H:%M")
            else:
                date_str = str(mod_date)

            rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Icon(ft.Icons.AUDIOTRACK, size=16)),
                        ft.DataCell(ft.Text(os.path.basename(item['path']), overflow=ft.TextOverflow.ELLIPSIS, size=12)),
                        ft.DataCell(ft.Text(f"{item['size_kb']:.1f} KB", size=12)),
                        ft.DataCell(ft.Text(item['extension'], size=12)),
                        ft.DataCell(ft.Text(date_str, size=12)),
                    ],
                    on_select_changed=lambda e, p=item['path']: os.startfile(p) if os.name == 'nt' else None,
                )
            )
            
        self.audio_content.controls.append(
            ft.Column([
                ft.Text(f"Найдено аудио: {len(audio)} (показаны первые {len(display_items)})", size=16, weight=ft.FontWeight.BOLD),
                ft.DataTable(
                    columns=[
                        ft.DataColumn(ft.Text("")),
                        ft.DataColumn(ft.Text("Имя")),
                        ft.DataColumn(ft.Text("Размер")),
                        ft.DataColumn(ft.Text("Тип")),
                        ft.DataColumn(ft.Text("Дата изменения")),
                    ],
                    rows=rows,
                    column_spacing=20,
                )
            ], scroll=ft.ScrollMode.AUTO, expand=True)
        )
        self.page.update()

    def display_archives(self, archives):
        """Отображение найденных архивов"""
        self.archives_content.controls.clear()
        
        if not archives:
            self.archives_content.controls.append(ft.Text("Архивы не найдены"))
            self.page.update()
            return

        archives.sort(key=lambda x: x.get('modified', datetime.min), reverse=True)
        display_items = archives[:100]
        
        rows = []
        for item in display_items:
            mod_date = item.get('modified', '')
            if isinstance(mod_date, datetime):
                date_str = mod_date.strftime("%d.%m.%Y %H:%M")
            else:
                date_str = str(mod_date)

            rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Icon(ft.Icons.ARCHIVE, size=16)),
                        ft.DataCell(ft.Text(os.path.basename(item['path']), overflow=ft.TextOverflow.ELLIPSIS, size=12)),
                        ft.DataCell(ft.Text(f"{item['size_kb']:.1f} KB", size=12)),
                        ft.DataCell(ft.Text(item['extension'], size=12)),
                        ft.DataCell(ft.Text(date_str, size=12)),
                    ],
                    on_select_changed=lambda e, p=item['path']: os.startfile(p) if os.name == 'nt' else None,
                )
            )
            
        self.archives_content.controls.append(
            ft.Column([
                ft.Text(f"Найдено архивов: {len(archives)} (показаны первые {len(display_items)})", size=16, weight=ft.FontWeight.BOLD),
                ft.DataTable(
                    columns=[
                        ft.DataColumn(ft.Text("")),
                        ft.DataColumn(ft.Text("Имя")),
                        ft.DataColumn(ft.Text("Размер")),
                        ft.DataColumn(ft.Text("Тип")),
                        ft.DataColumn(ft.Text("Дата изменения")),
                    ],
                    rows=rows,
                    column_spacing=20,
                )
            ], scroll=ft.ScrollMode.AUTO, expand=True)
        )
        self.page.update()

def main(page: ft.Page):
    app = ModernDiskAnalyzer()
    app.main(page)

if __name__ == "__main__":
    ft.app(target=main)
