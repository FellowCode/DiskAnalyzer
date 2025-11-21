from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, Optional

from disk_analyzer import DiskAnalyzer


class ScanService:
    """Provides file-system scanning routines decoupled from UI."""

    def __init__(self, analyzer: DiskAnalyzer):
        self.analyzer = analyzer

    def perform_scan(
        self,
        scan_type: str,
        target_path: Optional[str] = None,
        progress_callback: Optional[Callable[[str, int], None]] = None,
        search_paths: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        """Run analyzer scan based on scan type and return aggregated results."""
        allowed = {"full", "folder", "disk", "system_disk"}
        if scan_type not in allowed:
            raise ValueError(f"Unsupported scan type: {scan_type}")

        override_paths: Optional[Iterable[str]] = None
        if search_paths is not None:
            override_paths = list(search_paths)
        elif scan_type in {"folder", "disk", "system_disk"}:
            if not target_path:
                raise ValueError("target_path is required for targeted scans")
            override_paths = [target_path]

        original_search_paths = list(self.analyzer.search_paths)
        try:
            if override_paths is not None:
                self.analyzer.search_paths = list(override_paths)
            if hasattr(self.analyzer, "reset_stop_flag"):
                self.analyzer.reset_stop_flag()
            return self.analyzer.scan(progress_callback=progress_callback)
        finally:
            self.analyzer.search_paths = original_search_paths

    @staticmethod
    def build_stats_message(results: Dict[str, Iterable[Any]], header: str | None = None) -> str:
        counts = {
            "Фото": len(results.get("photos", [])),
            "Документы": len(results.get("documents", [])),
            "Видео": len(results.get("videos", [])),
            "Аудио": len(results.get("audio", [])),
            "Архивы": len(results.get("archives", [])),
        }
        lines = [header] if header else []
        lines.extend(f"{label}: {count}" for label, count in counts.items())
        return "\n".join(lines)
