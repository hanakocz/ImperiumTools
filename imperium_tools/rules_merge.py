"""Ruleset merger: combine several mod (ruleset) files into one new mod.

A mod file (`mods/<id>/<id>.json`, schema_version 3) has:
  _meta            name, author, description, ...
  _techs           the WHOLE tech tree, every tech, changed or not
  _game_constants  whole blocks (e.g. all of galaxy_generation even if one value changed)
  _components      only overridden fields, plus new items in full
  _structures      same as _components

Because _techs and _game_constants are full copies, "later file wins" would let a mod that
never touched the tree erase another mod's tree changes. So each mod is first compared with
the vanilla game rules to find what it really changes, and only those changes are applied,
in order. When two mods change the same value, the later one wins and it is reported.

  - Tech fields: plain fields (cost, name, ...) are overridden. The list fields
    (prerequisites, unlocks_*) merge item by item: mod A adding X to a tech and mod B adding Y
    to the same tech gives both.
  - Game constants: merged value by value; lists (e.g. a warden's component list) are one value.
    Keys a mod leaves out are left alone, so partial blocks work too.
  - Components / structures: merged field by field. Every field a mod lists counts as a change.
  - A tech that the rules have but a mod lacks is removed by that mod.
"""
import copy, json, re
from datetime import datetime

from .savefmt import ToolError, godot_dumps, load_json

SCHEMA_VERSIONS = {3}
LIST_FIELDS = ("prerequisites", "unlocks_components", "unlocks_structures", "unlocks_hulls", "unlocks_chassis")
UNLOCK_FIELDS = {"unlocks_components": "_components", "unlocks_structures": "_structures"}
SECTION_WORD = {"_components": "component", "_structures": "structure"}


def strip_comments(x):
    if isinstance(x, dict):
        return {k: strip_comments(v) for k, v in x.items() if k != "_comment"}
    if isinstance(x, list):
        return [strip_comments(v) for v in x]
    return x


def short(v, n=60):
    s = json.dumps(v, ensure_ascii=False)
    return s if len(s) <= n else s[:n - 3] + "..."


def mod_id_for(name):
    return re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")[:60] or "merged_rules"


# ---------------------------------------------------------------- reading

def load_ruleset(text, name):
    d = load_json(text, f"file {name}")
    if not isinstance(d, dict) or not isinstance(d.get("_techs"), dict):
        raise ToolError(f"{name} is not a ruleset (mod) file: it has no _techs tech tree.")
    return strip_comments(d)


def load_rules(text):
    r = load_json(text, "game rules file")
    if not isinstance(r, dict) or not isinstance(r.get("_techs"), dict):
        raise ToolError("This is not the game rules file: it has no _techs tech tree. Use "
                        "mods/_game_rules/game_rules.json (export it in game).")
    r = strip_comments(r)
    warnings = []
    if "game_version" not in r.get("_meta", {}) or len(r.get("_game_constants", {})) < 20:
        warnings.append("The game rules file does not look like the game's own rules export "
                        "(mods/_game_rules/game_rules.json). The merge compares every mod with it, so with "
                        "other rules the report may list changes the mods do not really make.")
    return r, warnings


def summary(text, name):
    """Quick facts about one mod file, without the game rules (for the file list)."""
    d = load_ruleset(text, name)
    meta = d.get("_meta", {})
    return {
        "display_name": meta.get("display_name") or name,
        "author": meta.get("author", ""),
        "description": meta.get("description", ""),
        "modified_at": meta.get("modified_at", ""),
        "schema_version": meta.get("schema_version"),
        "techs": len(d["_techs"]),
        "components": len(d.get("_components") or {}),
        "structures": len(d.get("_structures") or {}),
        "constants": sorted(d.get("_game_constants") or {}),
    }


def inspect(text, name):
    return summary(text, name)


# ---------------------------------------------------------------- changes

def changes(rules, mod):
    """What a mod changes compared with the rules, as a list of ops:
         ("set", path, value)   set a value (path is a tuple of keys)
         ("add", path, item)    add an item to a list field of a tech
         ("rm", path, item)     remove an item from a list field of a tech
         ("del", path)          remove a whole tech
    """
    ops = []
    vt = rules["_techs"]
    mt = mod["_techs"]
    for tid in sorted(mt):
        tech, base = mt[tid], vt.get(tid, {})
        if not isinstance(tech, dict):
            continue
        for f in sorted(tech):
            path = ("_techs", tid, f)
            if f in LIST_FIELDS and isinstance(tech[f], list):
                old = base.get(f) or []
                ops += [("rm", path, i) for i in old if i not in tech[f]]
                ops += [("add", path, i) for i in tech[f] if i not in old]
            elif f not in base or base[f] != tech[f]:
                ops.append(("set", path, tech[f]))
    for tid in sorted(vt):
        if tid not in mt:
            ops.append(("del", ("_techs", tid)))

    def walk(base, val, path):
        if isinstance(val, dict) and isinstance(base, dict):
            for k in sorted(val):
                walk(base.get(k, _MISSING), val[k], path + (k,))
        elif base is _MISSING or base != val:
            ops.append(("set", path, val))

    vg = rules.get("_game_constants") or {}
    for block, val in sorted((mod.get("_game_constants") or {}).items()):
        walk(vg.get(block, _MISSING), val, ("_game_constants", block))

    for sec in ("_components", "_structures"):
        for iid, item in sorted((mod.get(sec) or {}).items()):
            for f, v in sorted((item or {}).items()):
                ops.append(("set", (sec, iid, f), v))
    return ops


_MISSING = object()


def path_text(path):
    sec, rest = path[0], path[1:]
    word = {"_techs": "tech", "_game_constants": "constant", "_components": "component",
            "_structures": "structure"}[sec]
    return f"{word} {'.'.join(str(p) for p in rest)}"


def describe(rules, ops):
    """Short per-mod summary lines."""
    lines = []
    techs_new = {p[1] for op, p, *_ in ops if p[0] == "_techs" and p[1] not in rules["_techs"]}
    techs_del = {p[1] for op, p, *_ in ops if op == "del"}
    techs_chg = {p[1] for op, p, *_ in ops if p[0] == "_techs"} - techs_new - techs_del
    if techs_new: lines.append(f"adds {len(techs_new)} tech(s)")
    if techs_del: lines.append(f"removes {len(techs_del)} tech(s): {', '.join(sorted(techs_del))}")
    if techs_chg: lines.append(f"changes {len(techs_chg)} tech(s): {', '.join(sorted(techs_chg)[:8])}"
                               + (" ..." if len(techs_chg) > 8 else ""))
    for sec in ("_components", "_structures"):
        ids = {p[1] for op, p, *_ in ops if p[0] == sec}
        if ids:
            new = {i for i in ids if i not in (rules.get(sec) or {})}
            lines.append(f"{SECTION_WORD[sec]}s: {len(ids) - len(new)} changed, {len(new)} new")
    blocks = {}
    for op, p, *_ in ops:
        if p[0] == "_game_constants":
            blocks.setdefault(p[1], []).append(".".join(str(x) for x in p[2:]) or "(whole block)")
    for b, keys in sorted(blocks.items()):
        lines.append(f"constants {b}: {', '.join(keys[:6])}" + (" ..." if len(keys) > 6 else ""))
    return lines or ["changes nothing compared with the game rules"]


# ---------------------------------------------------------------- merging

def get_parent(root, path, create=True):
    node = root
    for k in path[:-1]:
        if not isinstance(node.get(k), dict):
            if not create:
                return None
            node[k] = {}
        node = node[k]
    return node


def merge(rules, mods):
    """mods: [(name, data)] in priority order (last wins). Returns (merged, conflicts, per_mod_ops)."""
    out = {
        "_techs": copy.deepcopy(rules["_techs"]),
        "_game_constants": {},
        "_components": {},
        "_structures": {},
    }
    base_gc = rules.get("_game_constants") or {}
    owner = {}       # path or (path, item) -> (mod name, value)
    conflicts = []
    per_mod = []
    removed_techs = {}

    def claim(key, name, value, label):
        prev = owner.get(key)
        if prev and prev[0] != name and prev[1] != value:
            conflicts.append({"what": label, "earlier": prev[0], "earlier_value": short(prev[1]),
                              "later": name, "later_value": short(value)})
        owner[key] = (name, value)

    for name, data in mods:
        ops = changes(rules, data)
        per_mod.append((name, ops))
        for op in ops:
            kind, path = op[0], op[1]
            sec = path[0]
            if sec == "_game_constants" and path[1] not in out["_game_constants"]:
                out["_game_constants"][path[1]] = copy.deepcopy(base_gc.get(path[1], {}))
            if kind == "del":
                tid = path[1]
                if any(_touches(k, tid) and v[0] != name for k, v in owner.items()):
                    conflicts.append({"what": f"tech {tid}", "earlier": "an earlier mod changes it",
                                      "earlier_value": "", "later": name, "later_value": "removes it"})
                out["_techs"].pop(tid, None)
                removed_techs[tid] = name
                owner[("del", tid)] = (name, None)
                continue
            if sec == "_techs" and path[1] not in out["_techs"]:
                if path[1] in removed_techs:
                    conflicts.append({"what": f"tech {path[1]}", "earlier": removed_techs[path[1]],
                                      "earlier_value": "removes it", "later": name,
                                      "later_value": "changes it (kept)"})
                    del removed_techs[path[1]]
                out["_techs"][path[1]] = copy.deepcopy(rules["_techs"].get(path[1], {}))
            if kind == "set":
                claim(path, name, op[2], path_text(path))
                get_parent(out, path)[path[-1]] = copy.deepcopy(op[2])
            else:
                item = op[2]
                claim((path, item), name, kind, f"{path_text(path)} {item}")
                tech = out["_techs"][path[1]]
                lst = tech.setdefault(path[2], [])
                if kind == "add" and item not in lst:
                    lst.append(item)
                elif kind == "rm" and item in lst:
                    lst.remove(item)
    return out, conflicts, per_mod


def _touches(key, tid):
    path = key[0] if isinstance(key[0], tuple) else key
    return path[:2] == ("_techs", tid)


# ---------------------------------------------------------------- checks

def check(rules, mods, merged):
    """Warnings about the merged tree: dangling references, double unlocks, lost unlocks, icons."""
    warn = []
    techs = merged["_techs"]

    known = {sec: set(rules.get(sec) or {}) | set(merged[sec]) for sec in UNLOCK_FIELDS.values()}
    for src in [rules] + [d for _, d in mods]:      # items only the tree mentions (ground parts, hidden ones)
        for t in src["_techs"].values():
            for f, sec in UNLOCK_FIELDS.items():
                known[sec] |= set(t.get(f) or [])
        for sec in known:
            known[sec] |= set(src.get(sec) or {})

    unlocked_by = {}
    for tid, t in sorted(techs.items()):
        for p in t.get("prerequisites") or []:
            if p not in techs:
                warn.append(f"Tech {tid} needs tech {p}, which no longer exists in the merged tree.")
        for f in LIST_FIELDS[1:]:
            for i in t.get(f) or []:
                unlocked_by.setdefault((f, i), []).append(tid)
    for (f, i), tids in sorted(unlocked_by.items()):
        if len(tids) > 1:
            warn.append(f"{i} is unlocked by {len(tids)} techs ({', '.join(tids)}); it is probably meant to be "
                        f"unlocked by just one. Check which mods moved it.")

    # items some input unlocks by a tech, but the merged tree does not (they would be free from the start)
    was_locked = {}
    for name, d in mods:
        for t in d["_techs"].values():
            for f in UNLOCK_FIELDS:
                for i in t.get(f) or []:
                    was_locked.setdefault((f, i), name)
    for (f, i), name in sorted(was_locked.items()):
        if (f, i) not in unlocked_by:
            warn.append(f"{i} is unlocked by a tech in {name}, but by no tech after merging, so it is "
                        f"available from the start. A later mod probably removed it from its tech, or removed that tech.")

    # cycles in prerequisites
    state = {}
    def visit(t, stack):
        state[t] = 1
        for p in techs[t].get("prerequisites") or []:
            if p in techs:
                if state.get(p) == 1:
                    warn.append(f"Tech prerequisites form a loop: {' -> '.join(stack + [t, p])}. "
                                f"Those techs can never be researched.")
                elif p not in state:
                    visit(p, stack + [t])
        state[t] = 2
    for t in sorted(techs):
        if t not in state:
            visit(t, [])
    return warn


def icon_folders(mods, merged):
    """{(mod name, folder)} for custom icons the merged mod uses (paths relative to a mod folder)."""
    used = set()
    for sec in ("_techs", "_components", "_structures"):
        for item in merged[sec].values():
            p = (item or {}).get("icon_path")
            if isinstance(p, str) and p and not p.startswith("res://"):
                used.add(p)
    folders = {}
    for name, d in mods:
        for sec in ("_techs", "_components", "_structures"):
            for item in (d.get(sec) or {}).values():
                p = (item or {}).get("icon_path")
                if p in used:
                    folders.setdefault(p.split("/")[0] if "/" in p else "", set()).add(name)
    return folders


# ---------------------------------------------------------------- entry point

def run(rules_text, mods, display_name="", description=""):
    """mods: [{"name": file name, "text": file text}] in priority order, the last one wins.
    Returns {mod_text, mod_id, report, warnings, conflicts, icon_folders}."""
    if len(mods) < 2:
        raise ToolError("Add at least two ruleset files to merge.")
    rules, warnings = load_rules(rules_text)
    loaded = []
    for m in mods:
        d = load_ruleset(m["text"], m["name"])
        meta = d.get("_meta") or {}
        label = meta.get("display_name") or re.sub(r"\.json$", "", m["name"], flags=re.I)
        if meta.get("schema_version") not in SCHEMA_VERSIONS:
            warnings.append(f"{label} has schema_version {meta.get('schema_version')!r}; this tool was made for "
                            f"version 3. Check the result in game.")
        if "game_version" in meta and len(d.get("_game_constants") or {}) > 20:
            warnings.append(f"{label} looks like the game rules export, not a mod. As a mod it changes nothing.")
        if any(label == l for l, _ in loaded):
            label = f"{label} ({m['name']})"
        loaded.append((label, d))
    names = [l for l, _ in loaded]

    merged, conflicts, per_mod = merge(rules, loaded)
    warnings += check(rules, loaded, merged)

    display_name = (display_name or "").strip() or " + ".join(names)
    mod_id = mod_id_for(display_name)
    now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    authors = []
    for _, d in loaded:
        a = (d.get("_meta") or {}).get("author", "")
        if a and a not in authors:
            authors.append(a)
    tree_types = [(d.get("_meta") or {}).get("tree_type") for _, d in loaded]
    meta = {
        "author": ", ".join(authors),
        "created_at": now,
        "modified_at": now,
        "description": (description or "").strip() or "Merged rulesets (later ones win): " + ", ".join(names) + ".",
        "display_name": display_name,
        "schema_version": 3,
        "tree_type": next((t for t in reversed(tree_types) if t), "web"),
    }
    result = {"_meta": meta, **merged}
    mod_text = godot_dumps(result)

    report = [f"Merged {len(loaded)} rulesets, in this order (later ones win):"]
    for i, (name, ops) in enumerate(per_mod, 1):
        report.append(f"  {i}. {name}")
        report += [f"       {line}" for line in describe(rules, ops)]
    report.append("")
    if conflicts:
        report.append(f"{len(conflicts)} value(s) changed by more than one mod (the later mod's value is used):")
        for c in conflicts:
            report.append(f"  {c['what']}: {c['earlier']} {c['earlier_value']}  ->  {c['later']} {c['later_value']}")
    else:
        report.append("No two mods change the same value.")
    report.append("")
    report.append(f"Result: {len(merged['_techs'])} techs, {len(merged['_components'])} component and "
                  f"{len(merged['_structures'])} structure overrides, constants: "
                  f"{', '.join(sorted(merged['_game_constants'])) or 'none'}.")
    report.append(f"Save it as mods/{mod_id}/{mod_id}.json (folder and file name must match).")

    icons = sorted(f for f in icon_folders(loaded, merged) if f)
    for folder, srcs in sorted(icon_folders(loaded, merged).items()):
        if folder:
            warnings.append(f"Custom icons: copy the folder '{folder}' from the folder of {', '.join(sorted(srcs))} "
                            f"into mods/{mod_id}/, or those items show no icon.")
    return {"mod_text": mod_text, "mod_id": mod_id, "report": report, "warnings": warnings,
            "conflicts": conflicts, "icon_folders": icons}
