"""Reading and writing Imperium save files, plus checks shared by every tool.

A save is plain JSON written by Godot's JSON.stringify(data, "\t", sort_keys=true):
tab indent, sorted keys, an empty dict as "{\\n\\n<indent>}", an empty list as "[]".
`godot_dumps` reproduces that byte for byte, so edited saves diff cleanly against the originals.
"""
import json

KNOWN_SAVE_VERSIONS = {1}


class ToolError(Exception):
    """A problem the user has to fix (bad input, refused operation). The message is user-facing."""


def godot_dumps(o, ind=""):
    nxt = ind + "\t"
    if isinstance(o, dict):
        if not o:
            return "{\n\n" + ind + "}"
        return "{\n" + ",\n".join(nxt + json.dumps(k, ensure_ascii=False) + ": " + godot_dumps(o[k], nxt)
                                  for k in sorted(o)) + "\n" + ind + "}"
    if isinstance(o, list):
        if not o:
            return "[]"
        return "[\n" + ",\n".join(nxt + godot_dumps(v, nxt) for v in o) + "\n" + ind + "]"
    return json.dumps(o, ensure_ascii=False)


def load_save(text):
    """Parse save text. Returns (data, trailing_newline)."""
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ToolError(f"This is not a valid save file (JSON error: {e}).")
    if not isinstance(data, dict) or "galaxy" not in data:
        raise ToolError("This JSON file is not an Imperium save (it has no galaxy).")
    return data, text.endswith("\n")


def dump_save(data, trailing_newline=True):
    return godot_dumps(data) + ("\n" if trailing_newline else "")


def load_json(text, what):
    try:
        return json.loads(text)
    except ValueError as e:
        raise ToolError(f"The {what} is not valid JSON ({e}).")


def version_warnings(save):
    v = save.get("save_version")
    if v not in KNOWN_SAVE_VERSIONS:
        return [f"This save has save_version {v!r}; the tools were tested with version 1. "
                "A game update may have changed the format - check the result in game and keep the original."]
    return []


def game_progress(save):
    """Facts about how far the game is. 'fresh' = turn 0: day 0, only home colonies, only warden ships."""
    systems = save.get("galaxy", {}).get("systems", {})
    homes = sum(1 for s in systems.values() if s.get("home_species"))
    ships = save.get("ships", {}) or {}
    empire_ships = sum(1 for s in ships.values() if s.get("owner") != "wardens")
    in_transit = sum(1 for s in ships.values()
                     if s.get("in_transit") or (s.get("movement_order") or {}).get("type") == "starlane")
    day = save.get("current_day", 0) or 0
    colonies = len(save.get("colonies", {}) or {})
    fresh = day == 0 and colonies <= homes and empire_ships == 0
    return {"fresh": fresh, "day": day, "colonies": colonies, "homes": homes,
            "empire_ships": empire_ships, "ships_in_transit": in_transit}


def progress_text(p):
    return (f"day {p['day']}, {p['colonies']} colonies ({p['homes']} home systems), "
            f"{p['empire_ships']} empire ships, {p['ships_in_transit']} in transit")
