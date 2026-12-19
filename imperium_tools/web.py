"""Bridge for the web page: call a tool function with JSON in, JSON out (runs inside Pyodide)."""
import importlib, json, traceback

from .savefmt import ToolError

ALLOWED = {
    "galaxy": {"inspect", "run", "option_table"},
    "mod_update": {"inspect", "run"},
    "rules_merge": {"inspect", "run"},
    "stats": {"session_add", "session_games", "session_run", "session_build", "session_export", "session_clear"},
}


def call(module, func, kwargs_json):
    """Returns JSON: {"ok": true, "result": ...} or {"ok": false, "error": message, "kind": "user"|"bug"}."""
    try:
        if func not in ALLOWED.get(module, ()):
            raise ToolError(f"Unknown function {module}.{func}")
        mod = importlib.import_module(f"imperium_tools.{module}")
        result = getattr(mod, func)(**json.loads(kwargs_json))
        return json.dumps({"ok": True, "result": result})
    except ToolError as e:
        return json.dumps({"ok": False, "error": str(e), "kind": "user"})
    except Exception as e:  # a bug: show the traceback so people can report it
        return json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}",
                           "trace": traceback.format_exc(), "kind": "bug"})
