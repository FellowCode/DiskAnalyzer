from abc import ABC, abstractmethod
from typing import Any, Callable, Iterable, Optional


ALL_SCAN_TYPES: tuple[str, ...] = ("full", "folder", "disk", "system_disk")
SYSTEM_SCAN_TYPES: tuple[str, ...] = ("full", "system_disk")


class PluginBase(ABC):
    """Base class for analyzer plugins.

    Plugins should inherit from this class and implement required methods.

    Methods:
    - name: property returning plugin's human-readable name (used for sheets/keys)
    - scan(search_paths, progress_callback) -> Any: perform scanning and return plugin-specific data
    - export_to_xlsx(wb, data, progress_callback) -> None: optional, write plugin-specific sheets

    UI integration:
    - The host UI uses the Flet library for rendering plugin result content.
    - If a plugin implements `get_results_content(data, page)`, that method
            should return Flet controls (for example an `ft.Column`) or `None`.
            The host will insert the returned control into the Results tab.

            Important: the host passes only *root* search paths to plugin `scan()` —
            for example the selected folder (in folder-scan mode) or the configured
            search roots for full scans. Plugins should *not* assume they receive
            every subdirectory or file path; they must iterate recursively through
            child paths themselves (for example using `os.walk()` or `Path.rglob()`)
            to discover files or nested profiles.

            To avoid importing Flet at module import time, plugins may import Flet
            lazily inside `get_results_content` (see `plugins/example_plugin.py`).
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Return plugin name (used as key in scan_results and sheet name)."""

    @abstractmethod
    def scan(self, search_paths: Iterable[str], progress_callback: Callable[[str, int], None] | None = None) -> Any:
                """Perform plugin scan over provided search paths.

                Notes:
                - The host passes only *root* search paths to this method (for example
                    the selected folder in folder-scan mode or the configured search root
                    paths for full scans). Plugins must recurse into child directories
                    themselves (for example using `os.walk()` or `Path.rglob()`) to
                    discover files, profiles or nested data.
                - `search_paths` is therefore an iterable of filesystem root paths.

                Progress callback:
                - `progress_callback` is optional. If provided, plugins should call it
                    to report status and progress as: `progress_callback(message, percent)`.
                - `message` is a short human-readable string; `percent` is a number
                    expressing completion and may be either 0..100 (int) or 0..1 (float).
                - Plugins should call the callback at reasonable intervals to keep the
                    UI responsive (e.g., when processing directories or after processing
                    N items).

                Returns plugin-specific data (will be stored under
                `scan_results['plugins'][self.name]`).
                """

    def export_to_xlsx(self, wb, data: Any, progress_callback: Callable[[str, int], None] | None = None) -> None:
        """Optional: write plugin-specific data into the provided openpyxl Workbook.

        If not implemented, the host will try a generic exporter for simple lists/dicts.
        """
        raise NotImplementedError()

    @property
    def verbose_name(self) -> str:
        """Human-friendly plugin name for UI (defaults to `name`)."""
        return self.name

    @property
    def tab_icon(self) -> str:
        """Icon name to use for the plugin's results tab in the UI."""
        return "extension"

    @property
    @abstractmethod
    def allowed_scan_types(self) -> Iterable[str]:
        """Return the scan types supported by this plugin.

        Valid scan type identifiers:
        - "full" — полное сканирование всех настроенных путей
        - "folder" — сканирование выбранной пользователем папки
        - "disk" — сканирование произвольного диска/раздела
        - "system_disk" — ускоренное сканирование системного диска

        Plugins must override this property and return a subset of
        `ALL_SCAN_TYPES` describing where they should run. To support every
        scan type, return `ALL_SCAN_TYPES`. Returning an empty iterable disables
        the plugin for all scans.
        """
        raise NotImplementedError

    def get_results_content(self, data: Any, page: Optional[Any] = None) -> Any:
        """Return a UI control (or structure) to be shown in the Results tab for this plugin.

        - `data` is the object returned by `scan()` (or fetched from host cache).
        - `page` is the Flet `Page` instance, passed for convenience.

        By default returns None (plugin chooses not to provide a UI). Plugins that
        want to show content should override this method. Returning any Flet control
        (e.g. `ft.Column`) is acceptable; the host will insert it into results.
        """
        return None
