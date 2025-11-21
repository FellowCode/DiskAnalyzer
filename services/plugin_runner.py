from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, Optional


class PluginRunner:
    """Executes analyzer plugins in a UI-agnostic manner."""

    def __init__(self, plugins: Iterable[Any]):
        self.plugins = list(plugins or [])

    def run(
        self,
        search_paths: Iterable[str],
        scan_type: str,
        status_callback: Optional[Callable[[Any, Optional[str], Optional[int]], None]] = None,
    ) -> Dict[str, Any]:
        results: Dict[str, Any] = {}

        for plugin in self.plugins:
            allowed = getattr(plugin, "allowed_scan_types", None)
            if allowed is not None:
                try:
                    allowed_set = set(allowed)
                except Exception:
                    continue
                if allowed_set and scan_type not in allowed_set:
                    continue

            def emit_status(message=None, percent=None, *, _plugin=plugin):
                if not status_callback:
                    return
                try:
                    status_callback(_plugin, message, percent)
                except Exception:
                    pass

            def plugin_progress(message=None, percent=None, *, _plugin=plugin):
                emit_status(message, percent, _plugin=_plugin)

            # Notify listeners which plugin is currently running
            emit_status(getattr(plugin, "verbose_name", plugin.name), 0)

            try:
                plugin_result = plugin.scan(search_paths, progress_callback=plugin_progress)
                results[plugin.name] = plugin_result
            except Exception as exc:  # pragma: no cover - defensive
                results[plugin.name] = {"error": str(exc)}
            finally:
                emit_status(percent=100)

        return results
