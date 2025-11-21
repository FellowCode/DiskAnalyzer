#!/usr/bin/env python3
"""
Тестовый скрипт для отладки извлечения истории браузеров
"""

import os
import sys
from pathlib import Path

# Добавляем плагины в путь
sys.path.insert(0, os.path.dirname(__file__))

from plugins.browser_history import BrowserHistoryPlugin


def main():
    plugin = BrowserHistoryPlugin()
    
    print("=" * 60)
    print(f"Browser History Plugin Test")
    print(f"Plugin Name: {plugin.name}")
    print(f"Verbose Name: {plugin.verbose_name}")
    print("=" * 60)
    
    # Тестируем на стандартных путях Windows
    if sys.platform == 'win32':
        test_paths = [
            os.path.expandvars(r'%USERPROFILE%\AppData\Local\Google\Chrome\User Data'),
            os.path.expandvars(r'%USERPROFILE%\AppData\Local\Microsoft\Edge\User Data'),
            os.path.expandvars(r'%USERPROFILE%\AppData\Roaming\Mozilla\Firefox\Profiles'),
        ]
    else:
        test_paths = [
            os.path.expanduser('~/.config/google-chrome'),
            os.path.expanduser('~/.config/chromium'),
            os.path.expanduser('~/.mozilla/firefox'),
        ]
    
    # Фильтруем существующие пути
    existing_paths = [p for p in test_paths if os.path.exists(p)]
    
    if not existing_paths:
        print("No browser profiles found in standard locations")
        print(f"Tested paths:")
        for p in test_paths:
            print(f"  - {p}")
        return
    
    print(f"Testing with {len(existing_paths)} path(s):")
    for p in existing_paths:
        print(f"  - {p}")
    print()
    
    # Определяем callback для прогресса
    def progress_callback(message, percent):
        print(f"[{percent:3d}%] {message}")
    
    # Запускаем сканирование
    print("Scanning...")
    print("-" * 60)
    
    results = plugin.scan(existing_paths, progress_callback)
    
    print("-" * 60)
    print(f"\nResults: Found {len(results)} history entries")
    
    # Выводим результаты
    if results:
        print("\nFirst 10 entries:")
        for i, entry in enumerate(results[:10], 1):
            print(f"\n{i}. {entry.get('browser', 'Unknown')} - {entry.get('visit_date', 'Unknown')}")
            print(f"   URL: {entry.get('url', '')[:100]}")
            print(f"   Title: {entry.get('title', '')[:60]}")
            print(f"   Visits: {entry.get('visit_count', 0)}")
    else:
        print("No history entries found")


if __name__ == '__main__':
    main()
