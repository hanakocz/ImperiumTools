"""ImperiumTools command line.

  python cli.py galaxy <save.json> [--shape disc|spiral] [--seed N] [-o out.json] [--preview map.png] ...
  python cli.py mod-update <save.json> --mod <mod.json> [--mod <mod2.json> ...] [--rules <game_rules.json>] [-o out.json]
  python cli.py mod-update <save.json> --game-dir "<Imperium install folder>"
  python cli.py rules-merge <mod1> <mod2> ... --game-dir "<Imperium install folder>" [--name "My Mix"]
  python cli.py rules-merge <mod1.json> <mod2.json> ... --rules <game_rules.json> [-o merged.json]
  python cli.py stats <saves or folders> ... [-o stats.json] [--csv stats.csv]
  python cli.py <tool> --help

The source save is never modified. Outputs go next to it unless -o is given.
"""
import argparse, glob, os, shutil, sys

from imperium_tools import galaxy, mod_update, rules_merge, stats
from imperium_tools.savefmt import ToolError


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def out_path(src, out, suffix, force):
    out = os.path.abspath(out) if out else os.path.splitext(os.path.abspath(src))[0] + suffix
    if os.path.normcase(out) == os.path.normcase(os.path.abspath(src)):
        raise ToolError("Refusing to overwrite the source save; pick another -o.")
    if os.path.exists(out) and not force:
        raise ToolError(f"{out} exists; pass --force to overwrite it.")
    return out


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def show(result):
    for line in result["report"]:
        print(line)
    for w in result["warnings"]:
        print("WARNING:", w)


def cmd_galaxy(a):
    opts = {k: getattr(a, k) for k in galaxy.OPTIONS}
    out = out_path(a.save, a.out, f"_{a.shape}.json", a.force)
    slot = os.path.splitext(os.path.basename(out))[0]
    result = galaxy.run(read(a.save), slot, **opts)
    write(out, result["save_text"])
    print(f"{os.path.basename(a.save)} -> {out}")
    show(result)
    if a.preview:
        with open(a.preview, "wb") as f:
            f.write(galaxy.preview_png(result["map"]))
        print("preview", a.preview)


def find_mod(mods_dir, mod_id):
    """A mod id -> its file: mods/<id>/<id>.json, mods/<id>.json (older), or a subscribed Workshop mod."""
    mod_id = str(mod_id)
    if "/" in mod_id:                                   # workshop/<number>/<name>
        return os.path.join(mods_dir, *mod_id.split("/")) + ".json"
    own = os.path.join(mods_dir, mod_id, f"{mod_id}.json")
    loose = os.path.join(mods_dir, f"{mod_id}.json")
    shop = sorted(glob.glob(os.path.join(mods_dir, "workshop", "*", f"{mod_id}.json")))
    return own if os.path.exists(own) else loose if os.path.exists(loose) else (shop[0] if shop else own)


def cmd_mod_update(a):
    mod_paths, rules_path = list(a.mod or []), a.rules
    if a.game_dir:
        info = mod_update.inspect(read(a.save))
        mods = os.path.join(a.game_dir, "mods")
        if not mod_paths:
            ids = info["set_mods"] if info["is_set"] else [info["mod_set_id"]]
            if info["is_set"] and not ids:
                raise ToolError("The save's rule set lists no mods; give them with --mod, in the set's order.")
            mod_paths = [find_mod(mods, i) for i in ids]
        found = os.path.join(mods, "_game_rules", "game_rules.json")
        rules_path = rules_path or (found if os.path.exists(found) else None)
    if not mod_paths:
        raise ToolError("Give --mod (once per mod of a rule set, in its order), or --game-dir to find "
                        "the save's mods in the game's mods folder.")
    for p in mod_paths:
        if not os.path.exists(p):
            raise ToolError(f"No such mod file: {p}")
    out = None if a.dry_run else out_path(a.save, a.out, "_updated.json", a.force)
    result = mod_update.run(read(a.save), rules_text=read(rules_path) if rules_path else None,
                            mods=[{"name": os.path.splitext(os.path.basename(p))[0], "text": read(p)}
                                  for p in mod_paths],
                            slot_name=os.path.splitext(os.path.basename(out))[0] if out else None)
    show(result)
    if a.dry_run:
        print("\ndry run: nothing written")
        return
    write(out, result["save_text"])
    print(f"\nwrote {out}")


def cmd_rules_merge(a):
    mods_dir = os.path.join(a.game_dir, "mods") if a.game_dir else None
    paths = []
    for m in a.mods:
        if not os.path.exists(m) and mods_dir:      # a bare mod id: own mods, then subscribed Workshop mods
            own = os.path.join(mods_dir, m, f"{m}.json")
            shop = sorted(glob.glob(os.path.join(mods_dir, "workshop", "*", f"{m}.json")))
            m = own if os.path.exists(own) else (shop[0] if shop else own)
        if not os.path.exists(m):
            raise ToolError(f"No such mod file: {m}")
        paths.append(m)
    rules_path = a.rules or (os.path.join(mods_dir, "_game_rules", "game_rules.json") if mods_dir else None)
    if not rules_path or not os.path.exists(rules_path):
        raise ToolError("The merge needs the game rules: give --rules, or --game-dir to use "
                        "mods/_game_rules/game_rules.json (export it in game first).")
    result = rules_merge.run(read(rules_path), [{"name": os.path.basename(p), "text": read(p)} for p in paths],
                             display_name=a.name or "", description=a.description or "")
    show(result)
    if a.dry_run:
        print("\ndry run: nothing written")
        return
    mod_id = result["mod_id"]
    if a.out:
        out = os.path.abspath(a.out)
    elif mods_dir:
        out = os.path.join(mods_dir, mod_id, f"{mod_id}.json")
    else:
        out = os.path.abspath(f"{mod_id}.json")
    if any(os.path.normcase(out) == os.path.normcase(os.path.abspath(p)) for p in paths + [rules_path]):
        raise ToolError("Refusing to overwrite one of the input files; pick another --name or -o.")
    if os.path.exists(out) and not a.force:
        raise ToolError(f"{out} exists; pass --force to overwrite it.")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    write(out, result["mod_text"])
    print(f"\nwrote {out}")
    for folder in result["icon_folders"]:            # custom icons are found relative to the mod's folder
        dst = os.path.join(os.path.dirname(out), folder)
        src = next((os.path.join(os.path.dirname(os.path.abspath(p)), folder) for p in paths
                    if os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(p)), folder))), None)
        if src and os.path.normcase(src) != os.path.normcase(dst):
            shutil.copytree(src, dst, dirs_exist_ok=True)
            print(f"copied icons {src} -> {dst}")


def cmd_stats(a):
    files = []
    for p in a.saves:
        if os.path.isdir(p):
            files += sorted(glob.glob(os.path.join(glob.escape(p), "**", "*.json"), recursive=True))
        else:
            files.append(p)
    points = []
    for f in files:
        if os.path.basename(f) == "archive-info.json":
            continue
        try:
            points += stats.extract(read(f), os.path.basename(f))
        except (OSError, UnicodeDecodeError, ToolError) as e:
            print(f"skipped {f}: {e}", file=sys.stderr)
    if not points:
        raise ToolError("No saves found.")
    found = stats.games(points)
    for i, g in enumerate(found, 1):
        print(f"{i}. {g['label']}: {len(g['saves'])} saves, {sum(s['used'] for s in g['saves'])} used")
    if not 1 <= a.game <= len(found):
        raise ToolError(f"--game must be 1 to {len(found)}.")
    if len(found) > 1 and (a.out or a.csv):
        print(f"exporting game {a.game} (choose another with --game)")
    chosen = [points[s["index"]] for s in found[a.game - 1]["saves"] if s["used"]]
    for path, make in ((a.out, lambda: stats.to_json(chosen)), (a.csv, lambda: stats.to_csv(stats.build(chosen)))):
        if path:
            if os.path.exists(path) and not a.force:
                raise ToolError(f"{path} exists; pass --force to overwrite it.")
            write(path, make())
            print("wrote", path)


def main(argv=None):
    ap = argparse.ArgumentParser(description="ImperiumTools: save file tools for Imperium (unofficial).")
    sub = ap.add_subparsers(dest="tool", required=True)

    g = sub.add_parser("galaxy", help="reshape the galaxy (disc / spiral) and rebuild all starlanes",
                       description=galaxy.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g.add_argument("save", help="source save (never modified)")
    g.add_argument("-o", "--out", help="output save; default <save>_<shape>.json next to the source")
    g.add_argument("--force", action="store_true", help="overwrite the output file if it exists")
    g.add_argument("--preview", help="also write a top-down PNG of the new map here")
    for name, (default, help_text, lo, hi, _step) in galaxy.OPTIONS.items():
        flag = "--" + name.replace("_", "-")
        help_text = help_text.replace("%", "%%")      # argparse formats help strings with %
        if lo is not None:
            help_text += f"; {lo:g} to {hi:g}"
        if isinstance(default, bool):
            g.add_argument(flag, dest=name, action="store_true", help=help_text)
        elif name == "shape":
            g.add_argument(flag, dest=name, choices=["disc", "spiral"], default=default, help=f"{help_text} (default {default})")
        else:
            g.add_argument(flag, dest=name, type=type(default), default=default, help=f"{help_text} (default {default})")
    g.set_defaults(func=cmd_galaxy)

    m = sub.add_parser("mod-update", help="update a save's mod snapshot to the current mod version",
                       description=mod_update.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    m.add_argument("save", help="source save (never modified)")
    m.add_argument("--mod", action="append", help="mod file: <Imperium>/mods/<mod id>/<mod id>.json; for a save "
                                                  "started from a rule set, repeat it for every mod of the set, in order")
    m.add_argument("--rules", help="game rules: <Imperium>/mods/_game_rules/game_rules.json; needed when a hull hp "
                                   "override was added or removed, or two mods of a set bring a tech tree (the tool "
                                   "says so); also updates the standard tech tree for mods without one")
    m.add_argument("--game-dir", help="Imperium install folder; finds the save's mod(s) and the game rules there")
    m.add_argument("-o", "--out", help="output save; default <save>_updated.json next to the source "
                                       "(the in-game save name follows the file name)")
    m.add_argument("--force", action="store_true", help="overwrite the output file if it exists")
    m.add_argument("--dry-run", action="store_true", help="only print the report")
    m.set_defaults(func=cmd_mod_update)

    r = sub.add_parser("rules-merge", help="merge several rulesets (mods) into one new mod",
                       description=rules_merge.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    r.add_argument("mods", nargs="+", help="mod files (or mod ids with --game-dir: looked up in mods/ and mods/workshop/*/), lowest priority first: "
                                           "later mods win where they change the same value")
    r.add_argument("--rules", help="game rules: <Imperium>/mods/_game_rules/game_rules.json")
    r.add_argument("--game-dir", help="Imperium install folder: finds mods by id and the game rules, and writes "
                                      "the result to mods/<new id>/ with any custom icon folders")
    r.add_argument("--name", help="display name of the new mod (its id/folder name is made from it); "
                                  "default: the mod names joined with +")
    r.add_argument("--description", help="description of the new mod")
    r.add_argument("-o", "--out", help="output file; default mods/<id>/<id>.json with --game-dir, else ./<id>.json")
    r.add_argument("--force", action="store_true", help="overwrite the output file if it exists")
    r.add_argument("--dry-run", action="store_true", help="only print the report")
    r.set_defaults(func=cmd_rules_merge)

    s = sub.add_parser("stats", help="statistics of a game from a series of its saves, as JSON or CSV",
                       description=stats.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s.add_argument("saves", nargs="+", help="save files or folders (searched with subfolders)")
    s.add_argument("--game", type=int, default=1, help="which game to export when the saves are from several (default 1, the one played last)")
    s.add_argument("-o", "--out", help="write the statistics as JSON; the web page can load this file")
    s.add_argument("--csv", help="write a table with one row per save and empire")
    s.add_argument("--force", action="store_true", help="overwrite the output files if they exist")
    s.set_defaults(func=cmd_stats)

    a = ap.parse_args(argv)
    try:
        a.func(a)
    except ToolError as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
