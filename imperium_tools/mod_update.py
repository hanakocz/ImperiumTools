"""Mod updater: bring a save's mod snapshot up to the current version of its mod.

The game copies the active mod into the save (`mod_snapshot`) when a game starts and keeps
using that copy, so later mod changes never reach running games. This replaces the snapshot
with the mod's current content and fixes up the state that is derived from it.

Inputs
  save        the save (any point of the game)
  mod         the mod file: <Imperium>/mods/<mod id>/<mod id>.json
  game rules  optional: <Imperium>/mods/_game_rules/game_rules.json (written by the game; custom
              rules work too). Only needed when a hull hp override was added or removed between the
              two mod versions, because then the vanilla hp is needed to rescale ships.

What it changes
  - mod_snapshot: components / structures / technologies / game_constants / technology_meta
  - ships: hp and max_hp scaled when a hull's hp changed (keeps species bonuses and damage ratio)
  - ship_templates: cached stats.hull_hp / max_hp scaled the same way
It reports items the new mod no longer has that the save still uses: those may break the game.
"""
from .savefmt import ToolError, load_save, load_json, dump_save, version_warnings

SECTIONS = [("components", "_components"), ("structures", "_structures"),
            ("technologies", "_techs"), ("game_constants", "_game_constants")]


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


def inspect(save_text):
    """Quick facts about a save: which mod it was started with."""
    save, _ = load_save(save_text)
    snap = save.get("mod_snapshot") or {}
    return {"mod_set_id": snap.get("mod_set_id", ""),
            "snapshot_modified": (snap.get("technology_meta") or {}).get("modified_at", ""),
            "day": save.get("current_day", 0),
            "warnings": version_warnings(save)}


def run(save_text, mod_text, rules_text=None, mod_name=None, slot_name=None):
    """Returns dict(save_text, report=[lines], warnings=[lines]).

    mod_name: the mod file's name without .json (its id), used to check it matches the save.
    slot_name: the in-game save name (output file name without .json); keeps the original slot when None.
    """
    save, trailing = load_save(save_text)
    mod = load_json(mod_text, "mod file")
    rules = load_json(rules_text, "game rules file") if rules_text else None
    warnings = version_warnings(save)
    log = []

    snap = save.get("mod_snapshot")
    if not snap or not snap.get("mod_set_id"):
        raise ToolError("This save has no mod snapshot (it was started without a mod), so there is nothing to update.")
    hulls = {}
    if rules is not None:
        hulls = ((rules.get("_game_constants") or {}).get("hulls")) if isinstance(rules, dict) else None
        if not hulls:
            raise ToolError("The game rules file has no _game_constants.hulls. "
                            "Use <Imperium>/mods/_game_rules/game_rules.json.")
    if not isinstance(mod, dict) or "_meta" not in mod or not any(mk in mod for _, mk in SECTIONS):
        raise ToolError("The mod file does not look like an Imperium mod (no _meta / _components / _techs ...).")
    if rules is not None and "game_version" in (mod.get("_meta") or {}) and "game_version" not in (rules.get("_meta") or {}):
        warnings.append("The mod file looks like the game rules file and the other way round - check the two inputs.")
    mod_id = snap["mod_set_id"]
    if mod_name and mod_name != mod_id:
        warnings.append(f"The save was started with mod '{mod_id}', but the mod file is '{mod_name}'. "
                        "Applying a different mod can break the save.")
    if rules is not None and (rules.get("_meta") or {}).get("game_version"):
        log.append(f"game rules from {rules['_meta']['game_version']}")

    log.append(f"save: day {save.get('current_day')}, mod '{mod_id}'")
    log.append(f"snapshot from mod modified {(snap.get('technology_meta') or {}).get('modified_at')}"
               f"  ->  mod file modified {mod['_meta'].get('modified_at')}")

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
    meta = dict(mod["_meta"])
    meta["schema_version"] = float(meta.get("schema_version", 3))
    snap["technology_meta"] = meta
    if slot_name:
        save["save_slot"] = slot_name

    return {"save_text": dump_save(save, trailing), "report": log, "warnings": warnings}
