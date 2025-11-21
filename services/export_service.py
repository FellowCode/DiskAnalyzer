from __future__ import annotations

import os
import shutil
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, Optional



def format_size(size_kb: float) -> str:
    try:
        size_bytes = float(size_kb) * 1024
        for unit in ["B", "KB", "MB", "GB", "TB"]:
            if size_bytes < 1024:
                return f"{size_bytes:.2f} {unit}"
            size_bytes /= 1024
        return f"{size_bytes:.2f} PB"
    except Exception:  # pragma: no cover - defensive
        return f"{size_kb} KB"


def export_to_xlsx(
    scan_results: Dict[str, Any],
    plugins: Iterable[Any],
    output_file: str,
    progress_callback: Optional[Callable[[str, Optional[int]], None]] = None,
) -> None:
    import openpyxl

    wb = openpyxl.Workbook()
    if "Sheet" in wb.sheetnames:
        del wb["Sheet"]

    def report_progress(message: str, percent: Optional[int] = None):
        if progress_callback:
            progress_callback(message, percent)

    ws_summary = wb.create_sheet("Summary")
    ws_summary.append(["Category", "Count/Value"])
    ws_summary.append(["Scan Date", datetime.now().strftime("%Y-%m-%d %H:%M:%S")])

    for key, value in scan_results.items():
        if key == "plugins":
            continue
        if isinstance(value, list):
            ws_summary.append([key.capitalize(), len(value)])

    for key, value in scan_results.items():
        if key == "plugins" or not isinstance(value, list) or not value:
            continue
        ws = wb.create_sheet(key.capitalize())
        ws.append(["Path", "Size", "Extension", "Modified"])
        try:
            sorted_items = sorted(value, key=lambda x: x.get("path", "").lower())
        except Exception:
            sorted_items = value
        for item in sorted_items:
            ws.append([
                item.get("path", ""),
                format_size(item.get("size_kb", 0)),
                item.get("extension", ""),
                str(item.get("modified", "")),
            ])

    plugin_map = {p.name: p for p in plugins or []}
    plugin_results = scan_results.get("plugins", {})

    for plugin_name, plugin_result in plugin_results.items():
        plugin = plugin_map.get(plugin_name)
        exported = False
        if plugin:
            try:
                plugin.export_to_xlsx(wb, plugin_result, progress_callback)
                exported = True
            except NotImplementedError:
                pass
            except Exception:
                pass

        if exported:
            continue

        safe_name = f"Plugin_{plugin_name}"[:31]
        counter = 1
        while safe_name in wb.sheetnames:
            suffix = str(counter)
            safe_name = safe_name[: 31 - len(suffix)] + suffix
            counter += 1

        ws = wb.create_sheet(safe_name)
        if isinstance(plugin_result, dict):
            ws.append(["Key", "Value"])
            for k, v in plugin_result.items():
                ws.append([str(k), str(v)])
        elif isinstance(plugin_result, list):
            ws.append(["Item"])
            for item in plugin_result:
                ws.append([str(item)])
        else:
            ws.append(["Value"])
            ws.append([str(plugin_result)])

    report_progress("Сохранение XLSX...", 95)
    wb.save(output_file)
    report_progress("XLSX готов", 100)


def copy_found_files(
    scan_results: Dict[str, Any],
    target_dir: str,
    progress_callback: Optional[Callable[[str, Optional[int]], None]] = None,
) -> None:
    export_root = os.path.join(target_dir, "Exported_Files")
    os.makedirs(export_root, exist_ok=True)

    total_files = sum(len(items) for key, items in scan_results.items() if key != "plugins" and isinstance(items, list))
    if total_files == 0:
        return

    copied = 0
    for key, items in scan_results.items():
        if key == "plugins" or not isinstance(items, list) or not items:
            continue
        category_dir = os.path.join(export_root, key.capitalize())
        os.makedirs(category_dir, exist_ok=True)
        for item in items:
            src = item.get("path")
            if not src or not os.path.exists(src):
                continue
            filename = os.path.basename(src)
            dst = os.path.join(category_dir, filename)
            if os.path.exists(dst):
                base, ext = os.path.splitext(filename)
                counter = 1
                while os.path.exists(dst):
                    dst = os.path.join(category_dir, f"{base}_{counter}{ext}")
                    counter += 1
            try:
                shutil.copy2(src, dst)
            except Exception:
                continue
            copied += 1
            if progress_callback and copied % 5 == 0:
                percent = int((copied / total_files) * 100)
                progress_callback(f"Копирование файлов: {copied}/{total_files}", percent)
