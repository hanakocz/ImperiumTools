"""Mod updater: bring a save's mod snapshot up to the current version of its mod(s).

The game copies the active rules into the save (`mod_snapshot`) when a game starts and keeps
using that copy, so later mod changes never reach running games. This replaces the snapshot
with the mods' current content and fixes up the state that is derived from it.

Inputs
  save        the save (any point of the game)
  mod(s)      the mod file: <Imperium>/mods/<mod id>/<mod id>.json. A save started from a rule set
              (game v1.1.7+) needs every mod of the set, in the set's order (the tool lists them).
  game rules  optional: <Imperium>/mods/_game_rules/game_rules.json (written by the game; custom
              rules work too). Needed when a hull hp override was added or removed (to rescale ships)
              and when two mods of a set carry a tech tree. For mods without a tech tree it brings
              the standard tree up to date; without it the save keeps the tree it has.

Mods are combined the way the game does it (RuleSets.build): lower mods win; a mod without
_techs uses the standard tree; the first mod with _techs brings its whole tree, later ones only
what differs from the standard tree; _components / _structures merge field by field and
_game_constants key by key; {"_remove": true} deletes an entry.

What it changes
  - mod_snapshot: components / structures / technologies / game_constants / technology_meta
  - ships: hp and max_hp scaled when a hull's hp changed (keeps species bonuses and damage ratio)
  - ship_templates: cached stats.hull_hp / max_hp scaled the same way
It reports items the new mod no longer has that the save still uses: those may break the game.
"""
import copy

from .savefmt import ToolError, load_save, load_json, dump_save, version_warnings

SECTIONS = [("components", "_components"), ("structures", "_structures"),
            ("technologies", "_techs"), ("game_constants", "_game_constants")]
SET_PREFIX = "set:"
REMOVE_KEY = "_remove"
UNLOCKS = [("unlocks_components", "_components", "components"),
           ("unlocks_structures", "_structures", "structures")]


def hp_overrides(mod_gc):
    """Hull hp the mod sets in _game_constants.hulls: {hull: hp}."""
    return {k: v["hp"] for k, v in ((mod_gc or {}).get("hulls") or {}).items() if isinstance(v, dict) and "hp" in v}


def needs_rules(snap_gc, mod_gc):
    """Hulls whose hp override exists in only one of the two mod versions (their vanilla hp is needed)."""
    old, new = hp_overrides(snap_gc), hp_overrides(mod_gc)
    return sorted(h for h in set(old) | set(new) if (h in old) != (h in new) and old.get(h) != new.get(h))


def diff_section(old, new):
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = {k: sorted(f for f in set(old[k]) | set(new[k]) if old[k].get(f) != new[k].get(f))
               for k in set(old) & set(new) if old[k] != new[k]}
    return added, removed, changed


def ids_in_use(save):
    """Every string value in the save outside the snapshot (cheap reference check)."""
    used = set()
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                used.add(k)
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str):
            used.add(o)
    walk({k: v for k, v in save.items() if k != "mod_snapshot"})
    return used


# --- combining mods the way the game does (src/core/rule_sets.gd) ------------------------------

def carries_tree(mod):
    """True when the mod brings its own tech tree. A mod without _techs uses the standard tree."""
    return isinstance(mod.get("_techs"), dict)


def standard_tree(rules, snap):
    """The game's own tree from the rules export, with the hidden items put back.

    The export leaves hidden items (cut content, dormant sites...) out of the techs' unlock lists,
    and out of _components / _structures. The game's real tree still has them, so they are taken
    from the save's tree: an unlock the save has that the export doesn't list anywhere, and that
    isn't a mod item in the save, goes back onto its tech.
    """
    tree = copy.deepcopy(rules["_techs"])
    old = snap.get("technologies") or {}
    for field, rkey, skey in UNLOCKS:
        known = set(rules.get(rkey) or {}) | set(snap.get(skey) or {})
        for tid, t in tree.items():
            have = t.setdefault(field, [])
            for x in (old.get(tid) or {}).get(field) or []:
                if x not in known and x not in have:
                    have.append(x)
    return tree


def apply_tree_changes(techs, tree, shipped):
    """A later tree mod: apply only what differs from the standard tree; techs it lacks are removed."""
    for tid in shipped:
        if tid not in tree:
            techs.pop(tid, None)
    for tid, e in tree.items():
        if not isinstance(e, dict):
            continue
        if e.get(REMOVE_KEY):
            techs.pop(tid, None)
            continue
        s = shipped.get(tid)
        if isinstance(s, dict) and e == s:
            continue
        if not isinstance(s, dict) or not isinstance(techs.get(tid), dict):
            techs[tid] = copy.deepcopy(e)
            continue
        cur = techs[tid]
        for k, v in e.items():
            if k not in s or v != s[k]:
                cur[k] = copy.deepcopy(v)
        for k in s:
            if k not in e:
                cur.pop(k, None)


def merge_overrides(acc, block):
    for iid, e in (block or {}).items():
        if not isinstance(e, dict):
            continue
        if e.get(REMOVE_KEY):
            acc[iid] = {REMOVE_KEY: True}
        elif iid in acc and not acc[iid].get(REMOVE_KEY):
            for k, v in e.items():
                acc[iid][k] = copy.deepcopy(v)
        else:
            acc[iid] = copy.deepcopy(e)


def deep_merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def combine(mods, rules, snap, log):
    """mods: [(name, dict)] in set order -> one mod dict (_techs/_components/_structures/_game_constants)."""
    shipped = standard_tree(rules, snap) if rules is not None else None
    trees = [(n, m["_techs"]) for n, m in mods if carries_tree(m)]
    if not trees:
        if shipped is not None:
            techs = shipped
            log.append("tech tree: the standard tree from the game rules (no mod brings its own)")
        else:
            techs = copy.deepcopy(snap.get("technologies") or {})
            log.append("tech tree: kept the save's tree (no mod brings its own; add the game rules "
                       "to bring the standard tree up to date)")
    elif len(trees) == 1:
        techs = copy.deepcopy(trees[0][1])
        log.append(f"tech tree: from {trees[0][0]}")
    else:
        if shipped is None:
            raise ToolError(f"{len(trees)} mods of this rule set bring a tech tree ("
                            + ", ".join(n for n, _ in trees) + "). Combining them needs the game rules: "
                            "<Imperium>/mods/_game_rules/game_rules.json.")
        techs = copy.deepcopy(trees[0][1])
        for _, t in trees[1:]:
            apply_tree_changes(techs, t, shipped)
        log.append("tech tree: from " + trees[0][0] + ", then the changes of " + ", ".join(n for n, _ in trees[1:]))
    comps, structs, consts = {}, {}, {}
    for _, m in mods:
        merge_overrides(comps, m.get("_components"))
        merge_overrides(structs, m.get("_structures"))
        consts = deep_merge(consts, m.get("_game_constants"))
    return {"_techs": techs, "_components": comps, "_structures": structs, "_game_constants": consts}


def mod_label(mod_id):
    """'workshop/123/name' -> 'name'; ids match mod file names without .json."""
    return str(mod_id).rsplit("/", 1)[-1]


def inspect(save_text):
    """Quick facts about a save: which mod or rule set it was started with."""
    save, _ = load_save(save_text)
    snap = save.get("mod_snapshot") or {}
    meta = snap.get("technology_meta") or {}
    sid = snap.get("mod_set_id", "")
    is_set = str(sid).startswith(SET_PREFIX)
    return {"mod_set_id": sid,
            "is_set": is_set,
            "set_name": meta.get("display_name", "") if is_set else "",
            "set_mods": [str(m) for m in meta.get("rule_set_mods") or []] if is_set else [],
            "snapshot_modified": meta.get("modified_at", ""),
            "day": save.get("current_day", 0),
            "warnings": version_warnings(save)}


def run(save_text, mod_text=None, rules_text=None, mod_name=None, slot_name=None, mods=None):
    """Returns dict(save_text, report=[lines], warnings=[lines]).

    mods: [{"name": file name without .json (the mod id), "text": ...}] in the set's order. For a
    save started with a single mod, mod_text / mod_name may be given instead.
    slot_name: the in-game save name (output file name without .json); keeps the original slot when None.
    """
    save, trailing = load_save(save_text)
    if mods is None:
        if mod_text is None:
            raise ToolError("No mod file given.")
        mods = [{"name": mod_name, "text": mod_text}]
    if not mods:
        raise ToolError("No mod file given.")
    parsed = []
    for i, m in enumerate(mods):
        name = m.get("name") or f"mod {i + 1}"
        d = load_json(m["text"], f"mod file {name}")
        if not isinstance(d, dict) or "_meta" not in d or not any(mk in d for _, mk in SECTIONS):
            raise ToolError(f"{name} does not look like an Imperium mod (no _meta / _components / _techs ...).")
        parsed.append((name, d))
    rules = load_json(rules_text, "game rules file") if rules_text else None
    warnings = version_warnings(save)
    log = []

    snap = save.get("mod_snapshot")
    if not snap or not snap.get("mod_set_id"):
        raise ToolError("This save has no mod snapshot (it was started without a mod), so there is nothing to update.")
    hulls = {}
    if rules is not None:
        hulls = ((rules.get("_game_constants") or {}).get("hulls")) if isinstance(rules, dict) else None
        if not hulls or not isinstance(rules.get("_techs"), dict):
            raise ToolError("The game rules file has no _game_constants.hulls or _techs. "
                            "Use <Imperium>/mods/_game_rules/game_rules.json.")
        for name, d in parsed:
            if "game_version" in (d.get("_meta") or {}):
                warnings.append(f"{name} looks like the game rules file - check the inputs.")
    mod_id = snap["mod_set_id"]
    is_set = str(mod_id).startswith(SET_PREFIX)
    names = [n for n, _ in parsed]
    if is_set:
        expected = [mod_label(m) for m in (snap.get("technology_meta") or {}).get("rule_set_mods") or []]
        if expected and names != expected:
            warnings.append("The save's rule set had these mods, in this order: " + ", ".join(expected)
                            + ". Given: " + ", ".join(names) + ". A different list or order changes "
                            "the rules and can break the save.")
    else:
        if len(parsed) > 1:
            warnings.append(f"The save was started with the single mod '{mod_id}', but {len(parsed)} mod "
                            "files were given; they are combined in the given order.")
        if names[0] and names != [mod_label(mod_id)]:
            warnings.append(f"The save was started with mod '{mod_id}', but the mod file is '{names[0]}'. "
                            "Applying a different mod can break the save.")
    if rules is not None and (rules.get("_meta") or {}).get("game_version"):
        log.append(f"game rules from {rules['_meta']['game_version']}")

    meta_in = snap.get("technology_meta") or {}
    if is_set:
        log.append(f"save: day {save.get('current_day')}, rule set '{meta_in.get('display_name', mod_id)}' "
                   f"({mod_id}): " + ", ".join(names))
    else:
        log.append(f"save: day {save.get('current_day')}, mod '{mod_id}'")
        log.append(f"snapshot from mod modified {meta_in.get('modified_at')}"
                   f"  ->  mod file modified {parsed[0][1]['_meta'].get('modified_at')}")
    mod = combine(parsed, rules, snap, log)

    used = ids_in_use(save)
    risky = []
    for sk, mk in SECTIONS:
        old, new = snap.get(sk, {}) or {}, mod.get(mk, {}) or {}
        added, removed, changed = diff_section(old, new)
        log.append("")
        log.append(f"[{sk}] +{len(added)} added, -{len(removed)} removed, ~{len(changed)} changed")
        for k in added:
            log.append(f"  + {k}")
        for k in removed:
            flag = "  STILL USED IN SAVE" if k in used else ""
            log.append(f"  - {k}  (override dropped: back to vanilla, or gone if it was a mod item){flag}")
            if flag and sk != "game_constants":
                risky.append(k)
        for k, fs in sorted(changed.items()):
            log.append(f"  ~ {k}: {', '.join(fs)}")

    # hull hp changes -> scale existing ships and template caches
    missing = needs_rules(snap.get("game_constants"), mod.get("_game_constants"))
    if missing and not hulls:
        raise ToolError("The hull hp override for " + ", ".join(missing) + " was added or removed in this mod "
                        "version, so the vanilla hull hp is needed to rescale ships. Add the game rules file: "
                        "<Imperium>/mods/_game_rules/game_rules.json.")
    vanilla = {k: v["hp"] for k, v in hulls.items() if isinstance(v, dict) and "hp" in v}
    old_hp = {**vanilla, **hp_overrides(snap.get("game_constants"))}
    new_hp = {**vanilla, **hp_overrides(mod.get("_game_constants"))}
    ratio = {h: new_hp[h] / old_hp[h] for h in new_hp if h in old_hp and old_hp[h] and new_hp[h] != old_hp[h]}
    if ratio:
        log.append("")
        log.append("[hulls] hp change: " + ", ".join(f"{h} {old_hp[h]:g}->{new_hp[h]:g}" for h in ratio))
        n = 0
        for sh in save.get("ships", {}).values():
            r = ratio.get(sh.get("hull_size"))
            if r:
                sh["max_hp"] = float(round(sh["max_hp"] * r, 3))
                sh["hp"] = float(round(sh["hp"] * r, 3))
                n += 1
        for t in save.get("ship_templates", []):
            st = t.get("stats", {})
            r = ratio.get(t.get("hull_size"))
            if r:
                for f in ("hull_hp", "max_hp"):
                    if f in st:
                        st[f] = float(round(st[f] * r, 3))
        log.append(f"  scaled hp / max_hp of {n} ships and the matching design templates")

    if risky:
        warnings.append("Removed items are still referenced by the save (ships, colonies, research...): "
                        + ", ".join(risky) + ". The game may break or drop them. Keep the original save.")

    for sk, mk in SECTIONS:
        snap[sk] = mod.get(mk, {}) or {}
    if is_set:   # the game writes the set's own meta (name, mod list); keep it
        meta = dict(meta_in)
    else:
        meta = dict(parsed[0][1]["_meta"])
        meta["schema_version"] = float(meta.get("schema_version", 3))
    snap["technology_meta"] = meta
    if slot_name:
        save["save_slot"] = slot_name

    return {"save_text": dump_save(save, trailing), "report": log, "warnings": warnings}
