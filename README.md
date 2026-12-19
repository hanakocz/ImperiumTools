# ImperiumTools

Unofficial save file tools for the game **[Imperium](https://store.steampowered.com/app/4806180/Imperium/)** (on Steam).

**Use them in your browser: https://hanakocz.github.io/ImperiumTools/**

Everything runs on your own computer, inside the browser tab. Your save files are never
uploaded anywhere. The first visit downloads a Python runtime (about 10 MB). After that it
is cached.

> Not affiliated with the developers of Imperium. Always keep a backup of your saves.

## Tools

### Galaxy reshaper

Lays out a save's galaxy as a flat **disc** or **spiral** and rebuilds every starlane.

- Lanes link nearby systems. Blue lanes never cross each other, every system can be reached
  over blue lanes, and there are no dead ends.
- Travel days follow lane length. The average stays the same as in the original save.
- Red lanes (they need a Voidfarer Drive) become shortcuts. They bridge neighbouring spiral
  arms, bypass bottlenecks, or cross the galaxy.
- Starting positions are spread evenly.
- Warden systems keep a fair distance from players. Weak wardens sit about 2-3 lanes from a
  home system, strong ones further out. Wardens are shared out between players.
- A 3D map preview lets you look at the result and re-roll it before downloading.
  Starting positions, wardens and real system names are hidden until you switch them on.

It is made for **fresh saves (turn 0)**. Planets, colonies, fleets and everything else stay
with their systems. In a game in progress your colonies would get scattered across the
galaxy, so the tool asks before it runs on such a save.

The same save, options and seed always give the same galaxy, both in the browser and on the
command line.

### Mod updater

The game copies the active mod into a save when a game starts and keeps using that copy.
Later changes to the mod never reach games in progress. This tool replaces that copy with
the mod's current version:

- It reports what was added, removed or changed. It warns about removed items that the save
  still uses.
- When hull HP changed, it rescales ship HP (and the cached design stats). Species bonuses and
  current damage are kept.

You need the save and the mod file, `<Imperium>/mods/<mod id>/<mod id>.json`. A save started
from a **rule set** (game 1.1.7 and later) needs every mod of the set. The tool shows which, and
combines them the way the game does: lower mods win, and a mod without a tech tree uses the
standard one.

The game rules file (`<Imperium>/mods/_game_rules/game_rules.json`) is needed when a mod
version adds or removes a hull HP change, or when two mods of a rule set bring their own tech
tree. The tool tells you when it needs it. With it, mods without a tech tree also get the
current standard tree; without it, the save keeps the tree it has.

### Ruleset merger

The game starts a new game with a single ruleset (mod). This tool combines several into one new
mod, e.g. a galaxy mod with a starting-conditions mod and a tech mod.

- Mods are applied in list order. When two mods change the same value, the later one wins, and
  the report lists every such clash. Reorder the list to change who wins.
- Mod files store the whole tech tree and whole game-constant blocks, even the parts they don't
  change. So each mod is compared with the game rules first, and only what it really changes is
  applied. A mod that never touched the tech tree can't undo another mod's tech changes.
- Tech unlock and prerequisite lists merge item by item: two mods adding items to the same tech
  both keep theirs.
- It warns about techs that need a removed tech, items unlocked by several techs, items that lost
  their tech (they would be free from the start), and custom icon folders you need to copy.

You need the game rules file (`<Imperium>/mods/_game_rules/game_rules.json`, exported in game)
and the mod files: your own mods are in `<Imperium>/mods/<mod id>/<mod id>.json`, subscribed
Workshop mods in `<Imperium>/mods/workshop/<workshop number>/<mod id>.json`. Save the result as `<Imperium>/mods/<new id>/<new id>.json`. The tool
combines data; it can't tell whether the mods' balance fits together (for example, one mod
rescaling weapon damage won't rescale another mod's new weapons).

### Statistics

Compares how the empires of a game grow, from a series of its saves. The more saves, the finer the
graphs; the save archiver below collects them while you play.

**Spoilers:** it shows what every empire does, including the ones you haven't met.

- **Compare empires:** one metric for all empires over the years, with an optional second graph.
  Territory, pops (working, idle, on ships), industry, research, prosperity, technologies, influence
  points, fleets, orbital defences, veterancy and Senate support. Wars and big events are shown below. Drag to zoom, hover
  for values and the change since the save before.
- **Single empire:** pops, output, influence spending, ships, buildings, relations, the order of its
  technologies and its wars.
- Saves are sorted into games. If you reloaded an older save, the run you played last is used; you can
  choose other saves in the list.
- **Play** adds the saves one after the other, so you can watch the game unfold.
- Every point is a real save, the lines only connect them.
- Export as CSV for spreadsheets, or as a small packed file that loads here again.
- Share a game by link: press **Export to share**, upload the file to Dropbox or as a
  [gist](https://gist.github.com), and add its public link to the page:
  `https://hanakocz.github.io/ImperiumTools/#stats?from=https://gist.github.com/<you>/<id>`. The **Open**
  box does that for you. Other sites work if they let other pages read their files.
  Shared files are only data: the page checks them strictly and never runs anything in them.

Saves don't store everything, so some numbers are calculated: working and idle pops (from the buildings),
IP income and capacity (from treaties and embassies, without war reparations), fleet power (the game's
combat power formula) and research made (added up between saves).

### Save archiver

The game keeps only the last 3 autosaves. This Windows script runs next to the game and copies
every autosave and manual save into a folder per game, so you keep the whole history:

```
%APPDATA%\Godot\app_userdata\Imperium\savearchive\2026-12-08 solarin epic\day_0480_auto.json
```

1. Download [ImperiumSaveArchiver.cmd](archiver/ImperiumSaveArchiver.cmd) and
   [ImperiumSaveArchiver.ps1](archiver/ImperiumSaveArchiver.ps1) into the same folder.
2. In Steam, right-click Imperium > Properties > General > Launch Options, and enter
   `"C:\path\to\ImperiumSaveArchiver.cmd" %command%`.

The Steam overlay (Shift+Tab) doesn't work this way. If you use it, skip step 2 and start the
game by double-clicking the `.cmd` (or a shortcut to it) instead. The Launch Options have to be empty:
Steam applies them to every start, so delete the line if you entered it before.

It runs in a minimised window, starts with the game and closes with it.

- It only reads the saves. It never changes, moves or deletes one, never overwrites an archived
  file, doesn't use the internet and needs no admin rights. It is one short script you can read.
- Copies are exact. To play one again, copy it back into the `saves` folder.
- Games are recognised by their star positions, so you can rename the folders. Keep the
  `archive-info.json` inside them.
- If you reload an older save, both versions of the same day are kept.
- The archive grows: a long game on a big map can take several hundred MB. Delete what you don't
  need. A save that is still in the `saves` folder is copied again the next time.

## Where the saves are

```
%APPDATA%\Godot\app_userdata\Imperium\saves
```

Put a tool's output file into that folder and load it in game. It shows up under its file
name. The tools also set the save's internal name to match, so saving in game never
overwrites your original.

## Command line

The same tools work from the command line with Python 3.10 or newer. No packages need to be
installed.

```
python cli.py galaxy <save.json> [--shape disc|spiral] [--seed N] [--arm-systems 3] [--preview map.png]
python cli.py mod-update <save.json> --mod <mod.json> [--rules <game_rules.json>]
python cli.py mod-update <save.json> --game-dir "<Imperium install folder>"
python cli.py rules-merge advancedstart bigger_galaxies --game-dir "<Imperium install folder>" [--name "My Mix"]
python cli.py rules-merge <mod1.json> <mod2.json> ... --rules <game_rules.json> [-o merged.json]
python cli.py stats <saves or folders> ... [-o stats.json] [--csv stats.csv]
python cli.py galaxy --help
```

Outputs are written next to the source save (`<save>_<shape>.json`, `<save>_updated.json`)
unless `-o` is given. The source save is never modified. With `--game-dir`, `rules-merge` finds
mods by id, writes the new mod straight into `mods/<new id>/` and copies custom icon folders.

## Development

```
imperium_tools/      Python package: the tools themselves (used by the CLI and the web page)
  savefmt.py         save reading/writing (Godot's JSON format, byte for byte), shared checks
  galaxy.py          galaxy reshaper: OPTIONS table, inspect(), run()
  mod_update.py      mod updater: inspect(), run()
  rules_merge.py     ruleset merger: inspect(), run()
  stats.py           statistics: extract() one save, build() the series
  stats_file.py      the "Export to share" file, and the strict check when one is opened
  gamedata.py        a few standard game numbers that saves don't contain
  web.py             JSON bridge the web page calls
cli.py               command line front end
index.html, css/     the web page
js/app.js            tabs (one per tool, addressed by #hash)
js/py-worker.js      runs the Python package in Pyodide in a web worker
js/tools/*.js        one module per tool tab
js/viewer.js         3D galaxy map
js/chart.js          line, area and bar charts, war strip
archiver/            the save archiver (PowerShell script and its starter)
```

Each tool is a pure function: save text and options go in, and save text and a report come
out. The web page loads the `.py` files from this repository into
[Pyodide](https://pyodide.org) (pinned to 0.26.4), so the browser runs exactly the same code
as the command line.

Run the site locally. It has to be served over HTTP; opening `index.html` as a file does not
work:

```
python -m http.server 8000
```

Then open http://localhost:8000.

**Adding a tool:** add a module to `imperium_tools/`, list its functions in `web.py`, write
`js/tools/<id>.js` exporting `mount(root)`, and add an entry to `TOOLS` in `js/app.js`.

**Releasing:** bump the version in `js/version.js` and in the two `?v=` links in `index.html`.
This makes browsers fetch the new files instead of cached ones.

## License

MIT. See [LICENSE](LICENSE).
