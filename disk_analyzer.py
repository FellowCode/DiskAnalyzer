import os
from pathlib import Path
import logging
from datetime import datetime

class DiskAnalyzer:
    def __init__(self, search_paths=None):
        self.search_paths = search_paths or [
            os.path.expanduser("~"),
            "C:\\" if os.name == 'nt' else "/"
        ]
        self._stop_requested = False
        
        # Настройка логирования
        logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
        self.logger = logging.getLogger(__name__)
        
        # Расширения файлов
        self.photo_extensions = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.tiff', '.raw', '.heic', '.webp'}
        
        self.document_extensions = {
            '.doc', '.docx',  # Word documents
            '.xls', '.xlsx',  # Excel documents
            '.pdf',           # PDF files
            '.txt',           # Text files
            '.rtf',           # Rich Text Format
            '.odt',           # OpenDocument Text
            '.ods',           # OpenDocument Spreadsheet
            '.ppt', '.pptx',  # PowerPoint presentations
        }
        
        self.video_extensions = {'.mp4', '.avi', '.mkv', '.mov', '.wmv', '.flv', '.webm', '.m4v'}
        self.audio_extensions = {'.mp3', '.wav', '.aac', '.flac', '.ogg', '.wma', '.m4a'}
        self.archive_extensions = {'.zip', '.rar', '.7z', '.tar', '.gz', '.bz2', '.iso'}
        
        # Минимальный размер фото (100 КБ)
        self.min_photo_size_kb = 100
        
        # Статистика
        self.stats = {
            'photos': 0,
            'documents': 0,
            'videos': 0,
            'audio': 0,
            'archives': 0,
            'scan_time': 0
        }

    def scan(self, max_results=None, progress_callback=None):
        """Универсальный поиск файлов всех типов за один проход"""
        results = {
            'photos': [],
            'documents': [],
            'videos': [],
            'audio': [],
            'archives': []
        }
        
        counts = {k: 0 for k in results}
        dirs_checked = 0

        for search_path in self.search_paths:
            if self._stop_requested:
                break
            try:
                for root, dirs, files in os.walk(search_path):
                    if self._stop_requested:
                        break
                    if callable(progress_callback):
                        try:
                            progress_callback('__dir__', root, None)
                        except Exception:
                            pass
                    dirs_checked += 1
                    # Оптимизация: пропускаем системные и тяжелые папки
                    dirs[:] = [d for d in dirs if not d.startswith('.') and d not in {
                        'Windows', 'Program Files', 'Program Files (x86)', 
                        'AppData', 'ProgramData', '$Recycle.Bin', 'System Volume Information',
                        'node_modules', '__pycache__', 'venv', 'env', 'Lib', 'libs', 'Include',
                        'Local Settings', 'Application Data', 'Tor Browser'
                    }]

                    # Периодическое обновление прогресса
                    if callable(progress_callback) and dirs_checked % 50 == 0:
                         try:
                            progress_callback('Сканирование...', sum(counts.values()), None)
                         except Exception:
                            pass

                    for file in files:
                        if self._stop_requested:
                            break
                        try:
                            file_path = Path(file)
                            ext = file_path.suffix.lower()
                            full_path = os.path.join(root, file)
                            
                            category = None
                            if ext in self.photo_extensions:
                                category = 'photos'
                            elif ext in self.document_extensions:
                                category = 'documents'
                            elif ext in self.video_extensions:
                                category = 'videos'
                            elif ext in self.audio_extensions:
                                category = 'audio'
                            elif ext in self.archive_extensions:
                                category = 'archives'
                            
                            if category:
                                # Проверка размера для фото
                                file_size = os.path.getsize(full_path)
                                file_size_kb = file_size / 1024
                                
                                if category == 'photos' and file_size_kb < self.min_photo_size_kb:
                                    continue

                                results[category].append({
                                    'path': full_path,
                                    'size': file_size,
                                    'size_kb': file_size_kb,
                                    'extension': ext,
                                    'modified': datetime.fromtimestamp(os.path.getmtime(full_path))
                                })
                                
                                counts[category] += 1
                                self.stats[category] += 1
                                
                                if callable(progress_callback) and counts[category] % 100 == 0:
                                    try:
                                        progress_callback(category.capitalize(), counts[category], None)
                                    except Exception:
                                        pass
                        except Exception:
                            continue

            except Exception as e:
                self.logger.warning(f"Ошибка при сканировании {search_path}: {e}")

        # Сортировка результатов
        for cat in results:
            if cat == 'photos':
                results[cat].sort(key=lambda x: x['size'], reverse=True)
            else:
                results[cat].sort(key=lambda x: x.get('modified', datetime.min), reverse=True)
            
            if max_results:
                results[cat] = results[cat][:max_results]

        self._stop_requested = False
        return results

    def request_stop(self):
        self._stop_requested = True

    def reset_stop_flag(self):
        self._stop_requested = False



