"""The file that "Export to share" writes: packing it, and reading one that a stranger made.

Such a file can come from any link, so nothing in it is trusted. It is plain data that is never run as
code, its size is limited, and check() lets through only the fields and types the statistics know.
"""
import base64, binascii, json, math, zlib

from .savefmt import ToolError, load_json

FORMAT = "imperium-stats"
VERSION = 2                         # 1 had the points as plain JSON instead of packed
MAX_BYTES = 150_000_000             # unpacked; a game with 400 saves has about 10 MB
MAX_POINTS, MAX_EMPIRES, MAX_TEXT = 5000, 64, 200
# names every JavaScript object already has: as the name of an empire they would confuse the page
SPECIAL = set("""__proto__ constructor toString toLocaleString valueOf hasOwnProperty isPrototypeOf propertyIsEnumerable
              __defineGetter__ __defineSetter__ __lookupGetter__ __lookupSetter__""".split())


def pack(points):
    data = json.dumps(points, ensure_ascii=False, separators=(",", ":")).encode()
    return json.dumps({"format": FORMAT, "version": VERSION, "data": base64.b64encode(zlib.compress(data, 9)).decode()})


def is_packed(text):
    return f'"{FORMAT}"' in text[:200]


def unpack(text, name):
    """The points in a file made by pack(). Raises ToolError if anything in it is not as it should be."""
    damaged = ToolError(f"{name} is damaged or was not made by this tool.")
    try:
        data = load_json(text, "statistics file")
        version = data.get("version")
        if version == 2:
            unzip = zlib.decompressobj()
            raw = unzip.decompress(base64.b64decode(data["data"], validate=True), MAX_BYTES)
            if not unzip.eof:                               # cut off, or it would unpack to something huge
                raise damaged
            points = json.loads(raw)
        elif version == 1:
            points = data["points"]
        else:
            raise ToolError(f"{name} was exported by a newer version of this tool. Reload the page and try again.")
        if not isinstance(points, list) or len(points) > MAX_POINTS:
            raise damaged
        return [check(p, POINT) for p in points]
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError, zlib.error, binascii.Error):
        raise damaged from None


# ---------------------------------------------------------------- what a point may contain

def TEXT(v):
    if not isinstance(v, str) or len(v) > MAX_TEXT or v in SPECIAL:
        raise ValueError("text")
    return v


def NUMBER(v):
    if type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1e15:
        raise ValueError("number")
    return v


def SHADE(v):
    return min(1, max(0, NUMBER(v)))


def YES_NO(v):
    if type(v) is not bool:
        raise ValueError("yes or no")
    return v


def maybe(kind):
    return lambda v: None if v is None else check(v, kind)


def empires(v):
    if len(v) > MAX_EMPIRES:
        raise ValueError("too many empires")
    return check(v, {"*": EMPIRE})


def check(v, kind):
    """`kind` is a function, [kind] for a list, (kind, ...) for a list of that length, {"*": kind} for any
    names, or {field: kind}: a field ending in "?" may be missing, and fields that are not listed are dropped."""
    if callable(kind):
        return kind(v)
    if isinstance(kind, dict):
        if not isinstance(v, dict):
            raise ValueError("object")
        if "*" in kind:
            return {TEXT(k): check(x, kind["*"]) for k, x in v.items()}
        return {f.rstrip("?"): check(v[f.rstrip("?")], k) for f, k in kind.items() if f[-1] != "?" or f[:-1] in v}
    if not isinstance(v, list):
        raise ValueError("list")
    if isinstance(kind, list):
        return [check(x, kind[0]) for x in v]
    if len(v) != len(kind):
        raise ValueError("length")
    return [check(x, k) for x, k in zip(v, kind)]


AMOUNTS = {"*": NUMBER}
EMPIRE = {
    "alive": YES_NO, "capital": TEXT, "pop": NUMBER, "working": NUMBER, "automated": NUMBER,
    "industry": NUMBER, "research": NUMBER, "prosperity": NUMBER, "buildings": AMOUNTS,
    "fire?": NUMBER, "shield?": NUMBER, "batteries?": AMOUNTS, "shields?": AMOUNTS, "covered?": NUMBER,
    "techs": AMOUNTS, "progress": NUMBER, "spend": AMOUNTS, "income": NUMBER, "capacity": NUMBER, "relations": AMOUNTS,
}
POINT = {
    "game": TEXT, "name": TEXT, "day": NUMBER, "date": TEXT, "auto": YES_NO, "player": TEXT, "met": [TEXT],
    "size": TEXT, "mod": TEXT, "systems": NUMBER, "colors": {"*": (SHADE, SHADE, SHADE)}, "tech_names": {"*": TEXT},
    "empires": empires, "colonies": {"*": TEXT},
    "ships": {"*": (TEXT, TEXT, NUMBER, NUMBER, NUMBER, NUMBER, NUMBER, NUMBER)},
    "wars": [{"a": TEXT, "b": TEXT, "by": TEXT, "start": NUMBER, "end": maybe(NUMBER), "kills": (NUMBER, NUMBER)}],
    "system_of": {"*": TEXT},
    "senate": {"formed": NUMBER, "votes": {"*": maybe(TEXT)}, "candidates": [TEXT], "imperium": TEXT,
               "against?": [TEXT], "since?": NUMBER, "resolved?": TEXT},
    "victory": {"winner?": maybe(TEXT), "condition?": maybe(TEXT), "day?": maybe(NUMBER)},
}
