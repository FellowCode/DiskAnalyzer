#!/usr/bin/env python3
"""Test script for browser_passwords plugin"""

from plugins.browser_passwords import BrowserPasswordPlugin
import os

plugin = BrowserPasswordPlugin()

# Пути к браузерам
search_paths = [
    os.path.expanduser(r'~\AppData\Local\Google\Chrome\User Data'),
    os.path.expanduser(r'~\AppData\Local\Microsoft\Edge\User Data'),
    os.path.expanduser(r'~\AppData\Roaming\Mozilla\Firefox\Profiles'),
]

def progress_cb(msg, pct):
    print(f'[{pct:3d}%] {msg}')

print('Testing browser_passwords plugin...\n')
result = plugin.scan(search_paths, progress_cb)
print(f'\nResult type: {type(result)}')
print(f'Result keys: {list(result.keys()) if isinstance(result, dict) else "N/A"}')
print(f'Result: {result}')

if isinstance(result, dict):
    for key, data in result.items():
        if isinstance(data, dict) and 'passwords' in data:
            print(f'{key}: {len(data["passwords"])} passwords')
            if data["passwords"]:
                print(f'  Sample: {data["passwords"][0]}')
