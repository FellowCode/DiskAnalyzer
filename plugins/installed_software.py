from __future__ import annotations

import os
import platform
import uuid
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

try:  # pragma: no cover - optional dependency on Windows
    import winreg  # type: ignore
except ImportError:  # pragma: no cover - non-Windows environments
    winreg = None  # type: ignore

from .plugin_base import PluginBase, ALL_SCAN_TYPES


@dataclass
class InstalledApp:
    name: str
    version: str = ""
    publisher: str = ""
    install_location: str = ""
    uninstall_string: str = ""
    estimated_size: str = ""
    source: str = ""

    def to_row(self) -> List[str]:
        return [
            self.name or "(Без имени)",
            self.version or "—",
            self.publisher or "—",
            self.install_location or "—",
            self.source or "—",
        ]


class InstalledSoftwarePlugin(PluginBase):
    """Detects installed software on Windows systems via registry queries."""

    @property
    def name(self) -> str:
        return "installed_software"

    @property
    def verbose_name(self) -> str:
        return "Программы"

    @property
    def tab_icon(self) -> str:
        return "apps"

    @property
    def allowed_scan_types(self) -> Iterable[str]:
        return ALL_SCAN_TYPES

    def scan(
        self,
        search_paths: Iterable[str],
        progress_callback: Optional[Callable[[str, int], None]] = None,
    ) -> Dict[str, Any]:
        if os.name != "nt" or winreg is None:
            return {
                "items": [],
                "notes": "Плагин доступен только в Windows",
            }

        items: List[InstalledApp] = []
        notes: List[str] = []

        # Online registry (live system)
        queries = self._build_registry_queries()
        for idx, (hive, path, label) in enumerate(queries, start=1):
            percent = int((idx - 1) / max(len(queries), 1) * 60)
            self._emit(progress_callback, f"Реестр: {label}", percent)
            items.extend(self._read_uninstall_key(hive, path, label))

        # Offline Windows roots discovered from search paths
        offline_roots = self._discover_windows_roots(search_paths)
        for idx, root_path in enumerate(offline_roots, start=1):
            label = f"Offline {root_path}"
            self._emit(progress_callback, f"Чтение оффлайн реестра: {label}", 60 + int(idx / max(len(offline_roots), 1) * 30))
            offline_items, error = self._scan_offline_registry(root_path)
            if error:
                notes.append(error)
            items.extend(offline_items)

        self._emit(progress_callback, "Подготовка отчета", 95)
        unique_apps = self._deduplicate(items)
        unique_apps.sort(key=lambda app: app.name.lower())
        self._emit(progress_callback, "Готово", 100)

        data: Dict[str, Any] = {
            "items": [asdict(app) for app in unique_apps],
            "count": len(unique_apps),
            "os": platform.platform(),
        }
        if notes:
            data["notes"] = "\n".join(notes)
        return data

    def export_to_xlsx(
        self,
        wb,
        data: Any,
        progress_callback: Optional[Callable[[str, int], None]] = None,
    ) -> None:
        items = (data or {}).get("items") or []
        if not items:
            return

        ws = wb.create_sheet("Installed Software")
        ws.append(["Название", "Версия", "Издатель", "Путь", "Источник"])
        for idx, item in enumerate(items, start=1):
            ws.append([
                item.get("name", ""),
                item.get("version", ""),
                item.get("publisher", ""),
                item.get("install_location", ""),
                item.get("source", ""),
            ])
            if progress_callback and idx % 50 == 0:
                progress_callback("Экспорт программ", int(idx / len(items) * 100))

    def get_results_content(self, data: Any, page: Optional[Any] = None) -> Any:
        try:
            import flet as ft
        except ImportError:  # pragma: no cover
            return None

        items = (data or {}).get("items") or []
        notice = (data or {}).get("notes")
        if not items:
            note = notice or "Программы не найдены"
            return ft.Text(note, size=14)

        rows = []
        for app in items[:200]:  # show first 200 entries in UI
            rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(app.get("name", ""))),
                        ft.DataCell(ft.Text(app.get("version", ""))),
                        ft.DataCell(ft.Text(app.get("publisher", ""))),
                        ft.DataCell(ft.Text(app.get("install_location", ""), selectable=True)),
                        ft.DataCell(ft.Text(app.get("source", ""))),
                    ]
                )
            )

        table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("Название")),
                ft.DataColumn(ft.Text("Версия")),
                ft.DataColumn(ft.Text("Издатель")),
                ft.DataColumn(ft.Text("Путь")),
                ft.DataColumn(ft.Text("Источник")),
            ],
            rows=rows,
            column_spacing=12,
            heading_row_color=ft.Colors.BLUE_GREY_900,
        )

        header_controls: List[Any] = [ft.Text(f"Всего записей: {len(items)}", weight=ft.FontWeight.BOLD)]
        if notice:
            header_controls.append(ft.Text(notice, size=12, color=ft.Colors.GREY_500))

        return ft.Column(header_controls + [table], expand=True, scroll=ft.ScrollMode.AUTO)

    def _emit(
        self,
        callback: Optional[Callable[[str, int], None]],
        message: str,
        percent: int,
    ) -> None:
        if callback:
            try:
                callback(message, percent)
            except Exception:
                pass

    def _build_registry_queries(self):
        hklm = getattr(winreg, "HKEY_LOCAL_MACHINE", None)
        hkcu = getattr(winreg, "HKEY_CURRENT_USER", None)
        queries = []
        if hklm:
            queries.extend(
                [
                    (hklm, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", "HKLM 64-bit"),
                    (hklm, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall", "HKLM 32-bit"),
                ]
            )
        if hkcu:
            queries.append((hkcu, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", "HKCU"))
        return queries

    def _read_uninstall_key(self, hive, path: str, label: str) -> List[InstalledApp]:
        if winreg is None:
            return []
        try:
            key = winreg.OpenKey(hive, path)
        except OSError:
            return []
        return self._read_from_open_key(key, label)

    def _read_from_open_key(self, key, label: str) -> List[InstalledApp]:
        results: List[InstalledApp] = []
        try:
            index = 0
            while True:
                try:
                    subkey_name = winreg.EnumKey(key, index)
                    index += 1
                except OSError:
                    break

                try:
                    with winreg.OpenKey(key, subkey_name) as subkey:
                        display_name = self._get_reg_value(subkey, "DisplayName")
                        if not display_name:
                            continue
                        app = InstalledApp(
                            name=display_name,
                            version=self._get_reg_value(subkey, "DisplayVersion"),
                            publisher=self._get_reg_value(subkey, "Publisher"),
                            install_location=self._get_reg_value(subkey, "InstallLocation"),
                            uninstall_string=self._get_reg_value(subkey, "UninstallString"),
                            estimated_size=self._format_size(self._get_reg_value(subkey, "EstimatedSize")),
                            source=label,
                        )
                        results.append(app)
                except OSError:
                    continue
        finally:
            winreg.CloseKey(key)
        return results

    def _get_reg_value(self, key, value_name: str) -> str:
        try:
            value, _ = winreg.QueryValueEx(key, value_name)
            if isinstance(value, str):
                return value.strip()
            if isinstance(value, int):
                return str(value)
        except OSError:
            return ""
        return str(value)

    def _format_size(self, value: str | None) -> str:
        if not value:
            return ""
        try:
            kb = int(value)
            mb = kb / 1024
            if mb < 1024:
                return f"{mb:.1f} MB"
            return f"{mb / 1024:.1f} GB"
        except (ValueError, TypeError):
            return ""

    def _deduplicate(self, apps: List[InstalledApp]) -> List[InstalledApp]:
        seen: Dict[Tuple[str, str, str], InstalledApp] = {}
        for app in apps:
            key = (
                (app.name or "").lower(),
                (app.version or "").lower(),
                (app.source or "").lower(),
            )
            if key in seen:
                continue
            seen[key] = app
        return list(seen.values())

    def _discover_windows_roots(self, search_paths: Iterable[str]) -> List[str]:
        roots: List[str] = []
        system_drive = (os.environ.get("SystemDrive") or "").lower()
        for path in search_paths:
            raw = self._normalize_root(path)
            if not raw:
                continue
            candidate = self._find_windows_root(Path(raw))
            if not candidate:
                continue
            if system_drive and candidate.lower().startswith(system_drive):
                continue
            if candidate not in roots:
                roots.append(candidate)
        return roots

    def _normalize_root(self, path: str | None) -> str:
        if not path:
            return ""
        return str(Path(path).resolve())

    def _find_windows_root(self, path_obj: Path) -> Optional[str]:
        for candidate in [path_obj, *path_obj.parents]:
            candidate_str = str(candidate)
            if self._looks_like_windows_root(candidate_str):
                return candidate_str
        return None

    def _looks_like_windows_root(self, root_path: str) -> bool:
        windows_dir = os.path.join(root_path, "Windows")
        config_dir = os.path.join(windows_dir, "System32", "config")
        return os.path.isdir(windows_dir) and os.path.isdir(config_dir)

    def _scan_offline_registry(self, root_path: str) -> Tuple[List[InstalledApp], Optional[str]]:
        if winreg is None:
            return [], None
        software_hive = os.path.join(root_path, "Windows", "System32", "config", "SOFTWARE")
        if not os.path.isfile(software_hive):
            return [], f"Не найден hive SOFTWARE по пути {software_hive}"

        temp_key = f"DiskAnalyzer_{uuid.uuid4().hex}"
        try:
            winreg.LoadKey(winreg.HKEY_USERS, temp_key, software_hive)
        except OSError as exc:
            return [], f"Не удалось загрузить реестр {root_path}: {exc}"

        apps: List[InstalledApp] = []
        error: Optional[str] = None
        try:
            offline_root = winreg.OpenKey(winreg.HKEY_USERS, temp_key)
            queries = [
                (offline_root, r"Microsoft\\Windows\\CurrentVersion\\Uninstall", f"Offline {root_path} 64-bit"),
                (offline_root, r"Wow6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall", f"Offline {root_path} 32-bit"),
            ]
            for base_key, sub_path, label in queries:
                try:
                    key = winreg.OpenKey(base_key, sub_path)
                except OSError:
                    continue
                apps.extend(self._read_from_open_key(key, label))
            winreg.CloseKey(offline_root)
        except OSError as exc:  # pragma: no cover - defensive
            error = f"Ошибка чтения реестра {root_path}: {exc}"
        finally:
            try:
                winreg.UnloadKey(winreg.HKEY_USERS, temp_key)
            except OSError:
                pass

        return apps, error
