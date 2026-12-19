"""Statistics: how the empires of one game grow, read from a series of its saves.

extract(text, name)  one save -> a "point": a small dict with everything the statistics need
pick(points)         which points belong to the run that was played last
build(points)        points of one game -> series, wars, events and per-empire details to draw
to_csv(built)        one row per save and empire

Every number comes from a save; nothing is invented between saves. What a save doesn't store is
calculated, and marked so in METRICS:
  working pops   pops employed by the buildings of a colony (automated buildings need none)
  IP income      the game's treaty and Senate rules; war reparations are not included
  orbitals       firepower is strength x shots per round; shield strength is what is left of it
  fleet power    the game's combat power formula, for ships with at least one weapon
  research made  research per year added up between saves
"""
import hashlib, json, math
from collections import Counter

from .gamedata import BUILDING_NAMES, COMPONENTS, HULLS, ORBITALS, POP_COST
from . import stats_file
from .savefmt import ToolError, load_save

NOBODY = "wardens"          # the neutral guardians, not an empire

RANKS = "Ranks: Green 25, Regular 60, Veteran 130, Elite 300."

# key: (label, group, decimals, help)
METRICS = {
    "colonies": ("Colonies", "Territory", 0, ""),
    "systems": ("Systems", "Territory", 0, "Star systems with at least one colony of the empire."),
    "share": ("Share of all systems, %", "Territory", 1,
              "Territorial supremacy needs 70 to 90% of all systems, depending on galaxy size."),
    "pops": ("All pops", "Population", 0, "Pops on colonies and on ships."),
    "working": ("Working pops", "Population", 0, "Calculated from the buildings of each colony."),
    "idle": ("Idle pops", "Population", 0, "Pops on colonies without a job. Calculated."),
    "shipped": ("Pops on ships", "Population", 0, "Crews and pops carried as cargo."),
    "automated": ("Automated building tiles", "Population", 0, "Automated buildings work without pops."),
    "industry": ("Industry per year", "Economy", 1, ""),
    "research": ("Research per year", "Economy", 1, ""),
    "prosperity": ("Prosperity per year", "Economy", 1, ""),
    "techs": ("Technologies", "Research", 0, ""),
    "tech_value": ("Research value of known techs", "Research", 0,
                   "Full cost of every known tech plus progress on the current one."),
    "research_made": ("Research made (estimate)", "Research", 0,
                      "Research per year added up between saves, starting from what was known in the first save."),
    "ip_income": ("IP income per year", "Influence", 0,
                  "Calculated with the game's rules, before the capacity limit. War reparations are not included."),
    "ip_capacity": ("IP capacity", "Influence", 0,
                    "Income above the capacity is lost. Calculated from embassies."),
    "ip_spent": ("IP spent per year", "Influence", 1, "All diplomatic and espionage actions together."),
    "power": ("Fleet power", "Fleet", 0, "The game's combat power, added up for all ships with a weapon."),
    "fleet_value": ("Fleet industry value", "Fleet", 0, "What hulls and parts of all ships cost to build."),
    "ships": ("Ships", "Fleet", 0, ""),
    "warships": ("Warships", "Fleet", 0, "Ships with at least one weapon."),
    "ships_tiny": ("Tiny ships", "Fleet", 0, ""),
    "ships_small": ("Small ships", "Fleet", 0, ""),
    "ships_medium": ("Medium ships", "Fleet", 0, ""),
    "ships_large": ("Large ships", "Fleet", 0, ""),
    "ships_giant": ("Giant ships", "Fleet", 0, ""),
    "xp": ("Veterancy of warships, average XP", "Fleet", 1, RANKS),
    "xp_best": ("Veterancy, best ship", "Fleet", 0, RANKS),
    "ships_built": ("Ships gained since the save before", "Fleet", 0, "Ships that were not there in the save before."),
    "ships_gone": ("Ships gone since the save before", "Fleet", 0,
                   "Destroyed, scrapped or used up, for example to found a colony. A save doesn't say which."),
    "warships_gone": ("Warships gone since the save before", "Fleet", 0, "Destroyed, scrapped or captured."),
    "def_fire": ("Battery firepower", "Orbital defence", 0,
                 "Attack: damage per combat round if every shot of every orbital battery hits."),
    "def_shield": ("Shield strength", "Orbital defence", 0,
                   "Defence: damage the orbital shields can still absorb, recent damage subtracted."),
    "def_batteries": ("Orbital batteries", "Orbital defence", 0, ""),
    "def_shields": ("Orbital shields", "Orbital defence", 0, ""),
    "def_cover": ("Colonies with a battery or shield, %", "Orbital defence", 0, ""),
    "seats": ("Senate: backers", "Senate", 0, "Empires that pledged their vote to this candidate, itself included."),
    "backing": ("Senate: pops behind the candidate", "Senate", 0,
                "Colony pops of all empires that pledged their vote to this candidate."),
}
HULL_SIZES = ["tiny", "small", "medium", "large", "giant"]

SPEND_GROUPS = {
    "Treaties": ["treaty_court", "broker_contact"],
    "Charm and smear": ["charm", "smear"],
    "War, truce, tribute": ["casus_belli", "truce", "tribute"],
    "Sabotage": ["sabotage_industry", "sabotage_research", "sabotage_prosperity"],
    "Surveillance": ["diplomatic_surveillance", "fleet_surveillance"],
    "Counter-espionage": ["counter_espionage", "idle_espionage"],
    "Imperium, for or against": ["imperium_declaration", "oppose_imperium"],
}
BUILDING_GROUPS = {
    "Industry": ["factory", "mega_factory", "hyper_plant", "deep_core_mine", "asteroid_extractor", "data_cluster"],
    "Research": ["laboratory", "research_center", "research_dome", "internet"],
    "Prosperity": ["hydro_garden", "grand_garden", "fertilizer"],
    "Mixed": ["colony_base", "mega_city", "imperial_dome", "artifact_conservatory"],
    "Housing": ["habitat", "outpost", "cloning_center", "green_bomb"],
    "Diplomacy": ["trade_council", "research_exchange", "industrial_corp"],     # and *_embassy
    "Military": ["defense_tower", "mega_tower", "garrison"],         # and *_orbital
}
OTHER = "Other"
EMPIRE_NAMES = {"agravor": "AgraVor", "nxari": "NXari"}


def nice(ident):
    return ident.replace("_", " ").title()


def empire_name(ident):
    return EMPIRE_NAMES.get(ident) or nice(ident)


def split_mark(ident):
    """tiered_ships: "laser_battery_orbital_mk2" -> ("laser_battery_orbital", " Mk II")"""
    return (ident[:-4], " Mk " + "I" * int(ident[-1])) if ident[-4:] in ("_mk2", "_mk3") else (ident, "")


def building_name(ident):
    base, mk = split_mark(ident)
    return (BUILDING_NAMES.get(base) or nice(base)) + mk


def num(x):
    """Keeps exports short: whole numbers as ints, the rest with 3 decimals."""
    x = float(x or 0)
    return int(x) if x == int(x) else round(x, 3)


# ---------------------------------------------------------------- one save -> one point

def galaxy_id(systems):
    """The star positions: the same in every save of a game, different after the galaxy reshaper."""
    rows = sorted(f"{k}:" + ",".join(str(round(v)) for v in (s.get("position") or [0, 0, 0]))
                  for k, s in systems.items())
    return hashlib.sha256(";".join(rows).encode()).hexdigest()[:16]


class Rules:
    """Numbers of the standard game with the save's own mod on top."""

    def __init__(self, save):
        snap = save.get("mod_snapshot") or {}
        consts = snap.get("game_constants") or {}
        self.parts = snap.get("components") or {}
        self.structures = snap.get("structures") or {}
        self.techs = snap.get("technologies") or {}
        self.hulls = consts.get("hulls") or {}
        self.flow = (consts.get("diplomacy") or {}).get("flow") or {}

    def part(self, ident):
        cat, strength, uses, cost = COMPONENTS.get(ident, ("", 0, 0, 0))
        mod = self.parts.get(ident) or {}
        return (mod.get("category", cat), mod.get("strength", strength) or 0,
                mod.get("uses_per_day", uses) or 0, mod.get("industry_cost", cost) or 0)

    def hull(self, ident):
        hp, cost = HULLS.get(ident, (0, 0))
        mod = self.hulls.get(ident) or {}
        return mod.get("hp", hp), mod.get("cost", cost)

    def jobs(self, ident):
        return (self.structures.get(ident) or {}).get("pop_cost", POP_COST.get(ident, 1)) or 0

    def orbital(self, ident):
        strength, shots = ORBITALS.get(ident, (0, 0))
        mod = self.structures.get(ident) or {}
        return mod.get("defense_strength", strength) or 0, mod.get("shots_per_round", shots) or 0


def orbital_defences(colony, rules):
    """(battery damage per round, shield strength left, {id: batteries}, {id: shields})"""
    fire = shield = 0
    batteries, shields = Counter(), Counter()
    for slot, ident in enumerate(colony.get("orbital_structures") or []):
        if not ident or ":" in ident:                                   # empty, or a docked ship
            continue
        strength, shots = rules.orbital(ident)
        if strength and shots:
            fire += strength * shots
            batteries[ident] += 1
        elif strength:
            shield += colony.get(f"orbital_shield_hp_{slot}", strength)  # stored only while damaged
            shields[ident] += 1
    return fire, shield, batteries, shields


def working_pops(colony, rules):
    jobs = 0
    for tile in colony.get("grid_squares") or []:
        sid = tile.get("structure_id")
        if not sid or tile.get("automated"):
            continue
        # a colony base or embassy covers several tiles but employs its pops once
        anchor = tile.get("colony_base_anchor", tile.get("embassy_anchor"))
        if anchor is not None and anchor != tile.get("index"):
            continue
        jobs += rules.jobs(sid)
    return min(jobs, colony.get("population") or 0)


def ship_stats(ship, rules):
    """(has a weapon, combat power, industry value)"""
    weapons = shields = engines = cost = 0
    armed = False
    for part in ship.get("components") or []:
        if not part:
            continue
        cat, strength, uses, price = rules.part(part)
        cost += price
        if cat == "weapon":
            armed = True
            weapons += strength * uses
        elif cat == "shield":
            shields += strength
        elif cat == "engine":
            engines += strength
    hp, price = rules.hull(ship.get("hull_size", ""))
    return armed, weapons + 3 * shields + 0.5 * hp + 0.3 * engines, cost + price


def influence(empire, save, rules):
    """(income, capacity) per year, as in the game's Empire Influence panel."""
    states = save.get("species_states") or {}
    senate = save.get("senate") or {}
    ip = rules.flow.get
    limit = ip("warmth_income_threshold", 20)
    income = ip("income_base", 30)
    if empire in (senate.get("seat_order") or []) and senate.get("formed_day"):
        income += (ip("senate") or {}).get("income_senate", 20)
    for pair in (save.get("diplomacy") or {}).values():
        sides = [pair.get("species_a"), pair.get("species_b")]
        if empire not in sides or NOBODY in sides:
            continue
        other = sides[0] if sides[1] == empire else sides[1]
        if not (states.get(other) or {}).get("alive", True):
            continue                                                    # treaties with the dead pay nothing
        warmth = ((pair.get("relationship_bar") or {}).get(other) or 0) / 40
        factor = (1 + ip("warmth_income_bonus", .1) if warmth >= limit
                  else 1 - ip("warmth_income_penalty", .25) if warmth <= -limit else 1)
        pays = []
        if pair.get("status") == "nap":
            pays.append(ip("income_nap", 15))
        if pair.get("status") == "alliance":
            pays.append(ip("income_alliance", 15))
        if any(o.get("type") == "cooperation" and o.get("status") == "active" for o in pair.get("obligations") or []):
            pays.append(ip("income_cooperation", 10))
        for field, key in (("passage_rights_since", "income_passage"), ("trade_treaty_since", "income_trade"),
                           ("research_treaty_since", "income_research")):
            if pair.get(field):
                pays.append(ip(key, 5))
        income += sum(math.floor(p * factor + 1e-9) for p in pays)
    capacity = ip("capacity_base", 40)
    today = save.get("current_day") or 0
    for colony in (save.get("colonies") or {}).values():
        if colony.get("owner") != empire:
            continue
        for tile in colony.get("grid_squares") or []:
            if (str(tile.get("structure_id") or "").endswith("_embassy")
                    and tile.get("embassy_anchor") == tile.get("index")
                    and (tile.get("ambassador_arrives_on_day") or 0) <= today):
                capacity += ip("capacity_per_embassy", 15)
                if tile.get("embassy_upgraded"):
                    capacity += ip("capacity_per_t3_embassy", 15)
    return income, capacity


def extract(text, name="", linked=False):
    """Read one save, or a file exported by this tool. Returns a list of points.

    linked: the file comes from a link, so only an exported file is accepted, because those are checked."""
    if stats_file.is_packed(text):
        return stats_file.unpack(text, name)
    if linked:
        raise ToolError("The link doesn't lead to a file made with \"Export to share\".")
    save, _ = load_save(text)
    if "species_states" not in save or "colonies" not in save:
        raise ToolError(f"{name or 'This file'} is not a complete Imperium save.")
    rules = Rules(save)
    galaxy = save["galaxy"]
    systems, planets = galaxy.get("systems") or {}, galaxy.get("planets") or {}
    player = save.get("player_species_id") or ""

    empires = {}
    for sid, s in save["species_states"].items():
        if sid == NOBODY:
            continue
        techs = {t: num((rules.techs.get(t) or {}).get("base_cost_days")) for t in s.get("researched_techs") or []}
        e = empires[sid] = dict(alive=bool(s.get("alive", True)), capital=s.get("capital_planet_id") or "",
                                pop=0, working=0, automated=0, industry=0, research=0, prosperity=0, buildings=Counter(),
                                fire=0, shield=0, batteries=Counter(), shields=Counter(), covered=0,
                                techs=techs, progress=num(s.get("research_progress")) if s.get("current_research") else 0,
                                spend=Counter(), income=0, capacity=0, relations={})
        if e["alive"]:
            e["income"], e["capacity"] = map(num, influence(sid, save, rules))
            for a in s.get("flow_allocations") or []:
                e["spend"][a.get("channel") or "other"] += a.get("ip_per_year") or 0
            buckets = (s.get("flow_intent") or {}).get("buckets") or {}
            if sid == player and buckets.get("espionage"):
                # the player's unspent espionage IP works as counter-espionage
                spying = sum(e["spend"][c] for c in SPEND_GROUPS["Sabotage"] + SPEND_GROUPS["Surveillance"])
                e["spend"]["idle_espionage"] = max(0, min(e["income"], e["capacity"]) * buckets["espionage"] / 100 - spying)

    colonies = {}
    for pid, c in save["colonies"].items():
        e = empires.get(c.get("owner"))
        if not e:
            continue
        colonies[pid] = c["owner"]
        e["pop"] += c.get("population") or 0
        e["working"] += working_pops(c, rules)
        e["automated"] += sum(1 for t in c.get("grid_squares") or [] if t.get("automated"))
        fire, shield, batteries, shields = orbital_defences(c, rules)
        e["fire"] += fire
        e["shield"] += shield
        e["batteries"].update(batteries)
        e["shields"].update(shields)
        e["covered"] += bool(batteries or shields)
        for key in ("industry", "research", "prosperity"):
            e[key] += c.get(key + "_per_day") or 0
        e["buildings"].update(t["structure_id"] for t in c.get("grid_squares") or [] if t.get("structure_id"))
        e["buildings"].update(o for o in c.get("orbital_structures") or [] if o and ":" not in o)
    for e in empires.values():
        for key in ("pop", "working", "industry", "research", "prosperity", "fire", "shield"):
            e[key] = num(e[key])
        e["spend"] = {k: num(v) for k, v in e["spend"].items() if v}
        e["buildings"] = dict(e["buildings"])

    ships = {}          # id: [owner, hull size, has a weapon, power, value, crew, pops in cargo, xp]
    for ship_id, s in (save.get("ships") or {}).items():
        if s.get("owner") not in empires:
            continue
        armed, power, value = ship_stats(s, rules)
        cargo = sum((slot.get("pop") or 0) for slot in (s.get("cargo_state") or {}).values() if isinstance(slot, dict))
        ships[ship_id] = [s["owner"], str(s.get("hull_size") or "").split("_")[0], int(armed), num(power), num(value),
                          num(s.get("crew_pop")), num(cargo), num(s.get("veterancy_xp"))]

    wars, met = [], []
    for pair in (save.get("diplomacy") or {}).values():
        a, b = pair.get("species_a"), pair.get("species_b")
        if a not in empires or b not in empires:
            continue
        if pair.get("contacted") and player in (a, b):
            met.append(b if a == player else a)
        for who, other in ((a, b), (b, a)):
            bar = (pair.get("relationship_bar") or {}).get(other)
            if bar is not None and pair.get("contacted"):
                empires[who]["relations"][other] = num(bar / 40)       # how `other` sees `who`
        history = list(pair.get("war_history") or [])
        now = pair.get("war") or {}
        at_war = pair.get("status") == "war"
        if now.get("started") is not None:                             # stays in the save after the peace
            history.append({**now, "ended": None if at_war else pair.get("status_since")})
        elif at_war:
            history.append({"started": pair.get("war_started") or pair.get("status_since") or 0, "ended": None})
        for w in history:
            by = w.get("declared_by") or ""
            mine, theirs = w.get("progress") or {}, (w.get("defender") or {}).get("progress") or {}
            first, second = (b, a) if by == b else (a, b)
            wars.append(dict(a=first, b=second, by=by, start=num(w.get("started")),
                             end=None if w.get("ended") is None else num(w["ended"]),
                             kills=[num(mine.get("kills")), num(theirs.get("kills"))]))

    senate = save.get("senate") or {}
    split = senate.get("civil_war") or {}
    won = save.get("victory_record") or {}
    return [dict(
        game=galaxy_id(systems), name=name, day=num(save.get("current_day")), date=save.get("save_date") or "",
        auto=str(save.get("save_slot") or "").startswith("autosave"), player=player, met=sorted(met),
        size=save.get("galaxy_size") or "", mod=save.get("mod_set_id") or "", systems=len(systems),
        colors={k: [round(x, 3) for x in v[:3]] for k, v in (save.get("species_colors") or {}).items() if k in empires},
        tech_names={t: rules.techs[t].get("display_name") or nice(t)
                    for e in empires.values() for t in e["techs"] if t in rules.techs},
        empires=empires, colonies=colonies, ships=ships, wars=wars,
        system_of={p: planets[p]["system_id"] for p in colonies if p in planets},
        senate=dict(formed=num(senate.get("formed_day")), votes=senate.get("votes") or {},
                    candidates=senate.get("candidates") or [], imperium=senate.get("imperium_declared") or "",
                    against=sorted(split.get("against") or []), since=num(split.get("since")),
                    resolved=str(senate.get("resolved") or "")),
        victory={k: won[k] for k in ("winner", "condition", "day") if k in won})]


# ---------------------------------------------------------------- choosing saves

def pick(points, last=None):
    """Indexes of the saves that form one run: the one played last, or the one ending in save `last`.

    After reloading an older save and playing on, the saves of the abandoned run are later in the game
    but older in real time. Walking back in real time, only saves from ever earlier years belong to the run.
    """
    order = sorted(range(len(points)), key=lambda i: (points[i]["date"], points[i]["day"], -i), reverse=True)
    if last is not None:
        order = order[order.index(last):]
    run, day = [], float("inf")
    for i in order:
        if points[i]["day"] < day:
            run.append(i)
            day = points[i]["day"]
    return run[::-1]


def games(points):
    """Sort points into games: [{id, label, saves: [{index, name, day, date, auto, used}]}], last played first."""
    by_game = {}
    for i, p in enumerate(points):
        by_game.setdefault(p["game"], []).append(i)
    out = []
    for gid, idx in by_game.items():
        used = {idx[j] for j in pick([points[i] for i in idx])}
        last = points[max(idx, key=lambda i: points[i]["date"])]
        days = [points[i]["day"] for i in idx]
        out.append(dict(
            id=gid, date=last["date"],
            label=f"{empire_name(last['player'])}, {last['size']} galaxy, {len(last['empires'])} empires, "
                  f"years {min(days)} to {max(days)}",
            saves=[dict(index=i, name=points[i]["name"], day=points[i]["day"], date=points[i]["date"],
                        auto=points[i]["auto"], used=i in used)
                   for i in sorted(idx, key=lambda i: (points[i]["day"], points[i]["date"]))]))
    return sorted(out, key=lambda g: g["date"], reverse=True)


# ---------------------------------------------------------------- points -> series

def group_of(ident, groups):
    return next((label for label, members in groups.items() if ident in members), OTHER)


def building_group(ident):
    if ident.endswith("_embassy"):
        return "Diplomacy"
    if "_orbital" in ident:
        return "Military"
    return group_of(ident, BUILDING_GROUPS)


def colony_changes(before, after, submitted=()):
    """What happened to each empire's colonies between two saves: {empire: text}"""
    tally = {}
    for pid in set(before) | set(after):
        old, new = before.get(pid), after.get(pid)
        if old == new:
            continue
        if new:
            tally.setdefault(new, Counter())[(("handed over by " if old in submitted else "taken from ") + empire_name(old)) if old else "founded"] += 1
        if old:
            tally.setdefault(old, Counter())[(("handed over to " if old in submitted else "lost to ") + empire_name(new)) if new else "gone"] += 1
    return {e: ", ".join(f"{n} {what}" for what, n in sorted(c.items(), key=lambda x: (-x[1], x[0])))
            for e, c in tally.items()}


def build(points):
    """Series for the points of one game. Two saves of the same year are not allowed: see pick()."""
    if not points:
        raise ToolError("Select at least one save.")
    points = sorted(points, key=lambda p: p["day"])
    if len({p["game"] for p in points}) > 1:
        raise ToolError("These saves belong to different games.")
    for a, b in zip(points, points[1:]):
        if a["day"] == b["day"]:
            raise ToolError(f"Two selected saves are from year {a['day']}: {a['name']} and {b['name']}. Use one of them.")
    last = points[-1]
    ids = sorted({e for p in points for e in p["empires"]}, key=lambda e: (e != last["player"], empire_name(e)))
    n = len(points)
    throne = imperium_of(points)
    series = {m: {e: [None] * n for e in ids} for m in METRICS}
    notes = {e: [""] * n for e in ids}
    detail = {e: dict(crew=[None] * n, cargo=[None] * n, spend={}, buildings={}, types={}, batteries={}, shields={}, relations={}) for e in ids}
    made = {}                                                # empire: (save number, research made, research per year)

    for i, p in enumerate(points):
        prev = points[i - 1] if i else None
        fleets, owned = {}, {}
        for s in p["ships"].values():
            fleets.setdefault(s[0], []).append(s)
        for planet, owner in p["colonies"].items():
            owned.setdefault(owner, []).append(planet)
        gained, gone, war_gone = Counter(), Counter(), Counter()
        if prev:
            for k, s in p["ships"].items():
                if k not in prev["ships"] or prev["ships"][k][0] != s[0]:
                    gained[s[0]] += 1
            for k, s in prev["ships"].items():
                if k not in p["ships"] or p["ships"][k][0] != s[0]:
                    gone[s[0]] += 1
                    war_gone[s[0]] += s[2]
            for e, text in colony_changes(prev["colonies"], p["colonies"],
                                          throne["submitted"] if throne and throne["first"] == i else ()).items():
                notes[e][i] = text
        for e in ids:
            x = p["empires"].get(e)
            fleet, planets = fleets.get(e, []), owned.get(e, [])
            if not x or not (x["alive"] or planets or fleet):
                continue                                     # gone: its lines end
            armed = [s for s in fleet if s[2]]
            crew, cargo = sum(s[5] for s in fleet), sum(s[6] for s in fleet)
            known = sum(x["techs"].values()) + x["progress"]
            total = known
            if e in made and made[e][0] == i - 1:
                total = made[e][1] + (made[e][2] + x["research"]) / 2 * (p["day"] - prev["day"])
            made[e] = (i, total, x["research"])
            home = {p["system_of"].get(c) for c in planets}
            v = dict(
                colonies=len(planets), systems=len(home), share=100 * len(home) / max(1, p["systems"]),
                pops=x["pop"] + crew + cargo, working=x["working"], idle=x["pop"] - x["working"], shipped=crew + cargo,
                automated=x["automated"], industry=x["industry"], research=x["research"], prosperity=x["prosperity"],
                techs=len(x["techs"]), tech_value=known, research_made=total,
                ip_income=x["income"], ip_capacity=x["capacity"],
                ip_spent=sum(a for c, a in x["spend"].items() if c != "idle_espionage"),
                power=sum(s[3] for s in armed), fleet_value=sum(s[4] for s in fleet),
                ships=len(fleet), warships=len(armed),
                xp=sum(s[7] for s in armed) / len(armed) if armed else None,
                xp_best=max((s[7] for s in fleet), default=None),
                ships_built=gained[e] if prev else None, ships_gone=gone[e] if prev else None,
                warships_gone=war_gone[e] if prev else None)
            if "fire" in x:                                  # not in files exported before version 0.6.0
                v.update(def_fire=x["fire"], def_shield=x["shield"], def_batteries=sum(x["batteries"].values()),
                         def_shields=sum(x["shields"].values()), def_cover=100 * x["covered"] / len(planets) if planets else None)
            for size in HULL_SIZES:
                v["ships_" + size] = sum(1 for s in fleet if s[1] == size)
            if e in p["senate"]["candidates"]:
                backers = {w for w, c in p["senate"]["votes"].items() if c == e} | {e}
                v["seats"] = len(backers)
                v["backing"] = sum(p["empires"][w]["pop"] for w in backers if w in p["empires"])
            for m, value in v.items():
                series[m][e][i] = None if value is None else num(value)
            d = detail[e]
            d["crew"][i], d["cargo"][i] = crew, cargo
            for c, amount in x["spend"].items():
                row = d["spend"].setdefault(group_of(c, SPEND_GROUPS), [0] * n)
                row[i] = num(row[i] + amount)
            for b, count in x["buildings"].items():
                d["types"].setdefault(b, [0] * n)[i] = count
                d["buildings"].setdefault(building_group(b), [0] * n)[i] += count
            for kind in ("batteries", "shields"):            # all marks of one type together
                for b, count in x.get(kind, {}).items():
                    d[kind].setdefault(building_name(split_mark(b)[0]), [0] * n)[i] += count
            for other, warmth in x["relations"].items():
                d["relations"].setdefault(other, [None] * n)[i] = warmth

    names = {t: label for p in points for t, label in p["tech_names"].items()}
    for e, d in detail.items():
        seen = {}
        for i, p in enumerate(points):
            for t, cost in (p["empires"].get(e) or {"techs": {}})["techs"].items():
                if t not in seen:
                    seen[t] = dict(name=names.get(t) or nice(t), cost=cost, by=p["day"],
                                   after=points[i - 1]["day"] if i else None)
        d["techs"] = list(seen.values())
        d["types"] = [dict(name=building_name(b), group=building_group(b), counts=row)
                      for b, row in sorted(d["types"].items(), key=lambda kv: (-kv[1][-1], kv[0]))]
        for groups, key in ((SPEND_GROUPS, "spend"), (BUILDING_GROUPS, "buildings")):
            d[key] = {g: d[key][g] for g in [*groups, OTHER] if g in d[key]}

    return dict(
        days=[p["day"] for p in points],
        saves=[dict(name=p["name"], date=p["date"], auto=p["auto"]) for p in points],
        groups=dict(spend=[*SPEND_GROUPS, OTHER], buildings=[*BUILDING_GROUPS, OTHER]),
        player=last["player"], met=last["met"], size=last["size"], mod=last["mod"],
        empires=[dict(id=e, name=empire_name(e), color=last["colors"].get(e) or [.6, .6, .6],
                      alive=bool((last["empires"].get(e) or {}).get("alive"))) for e in ids],
        metrics=[dict(key=k, label=m[0], group=m[1], decimals=m[2], help=m[3]) for k, m in METRICS.items()
                 if any(v for row in series[k].values() for v in row)],
        series=series, notes=notes, wars=wars_of(points), imperium=throne,
        events=events_of(points, throne), detail=detail)


def wars_of(points):
    """All wars known from any save. A later save knows better how a war went and when it ended."""
    found = {}
    for p in points:
        for w in p["wars"]:
            found[(min(w["a"], w["b"]), max(w["a"], w["b"]), w["start"])] = dict(w, seen=p["day"])
    last = points[-1]["day"]
    for w in found.values():
        w["open"] = w["end"] is None and w["seen"] == last
        if w["end"] is None:            # still on, or forgotten by later saves: known to last at least this long
            w["end"] = w["seen"]
    return sorted(found.values(), key=lambda w: (w["start"], w["a"], w["b"]))


def imperium_of(points):
    """The declared Imperium: {declarer, start, end, open, against, submitted, first}, or None.
    `first` is the number of the first save that shows it."""
    first = next((i for i, p in enumerate(points) if p["senate"]["imperium"]), None)
    if first is None:
        return None
    p = points[first]
    who = p["senate"]["imperium"]
    alive = {e for e, x in p["empires"].items() if x["alive"]}
    # files exported before version 0.8.0 don't list the opponents: then it is everyone who is left
    against = p["senate"].get("against") or sorted(alive - {who})
    submitted = []
    if first:
        before = points[first - 1]
        for e, x in before["empires"].items():
            if x["alive"] and e not in alive and e != who and e not in against:
                heirs = Counter(p["colonies"].get(c) for c, o in before["colonies"].items() if o == e)
                if heirs and heirs.most_common(1)[0][0] == who:
                    submitted.append(e)
    end, still = p["day"], True
    for q in points[first:]:
        still = q["senate"]["imperium"] == who and not q["senate"].get("resolved") and not q["victory"].get("winner")
        end = q["day"]
        if not still:
            break
    return dict(declarer=who, start=p["senate"].get("since") or p["day"], end=end, open=still,
                against=against, submitted=sorted(submitted), first=first)


def events_of(points, throne=None):
    """Moments worth a marker: {day, kind, empires, text}. When the save doesn't store the exact year,
    `day` is the year of the first save that shows it."""
    out = []

    def add(day, kind, empires, text):
        out.append(dict(day=day, kind=kind, empires=empires, text=text))

    formed = next((p["senate"]["formed"] for p in points if p["senate"]["formed"]), None)
    if formed:
        add(formed, "senate", [], "The Galactic Senate formed")
    if throne:
        names = lambda ids: ", ".join(map(empire_name, ids))
        add(throne["start"], "imperium", [], f"{empire_name(throne['declarer'])} declared the Imperium" + (
            f"; submitted: {names(throne['submitted'])}" if throne["submitted"] else "") + (
            f"; against it: {names(throne['against'])}" if throne["against"] else ""))
    for i, (a, b) in enumerate(zip(points, points[1:]), 1):
        for e, x in a["empires"].items():
            if throne and i == throne["first"] and e in throne["submitted"]:
                continue                                     # not conquered: part of the event above
            if x["alive"] and not (b["empires"].get(e) or {}).get("alive"):
                heirs = Counter(b["colonies"].get(c) for c, o in a["colonies"].items() if o == e)
                heir = next((h for h, _ in heirs.most_common() if h not in (None, e)), None)
                add(b["day"], "eliminated", [e], empire_name(e) + " is gone" + (
                    f"; most of its last colonies went to {empire_name(heir)}" if heir else ""))
            owner = b["colonies"].get(x["capital"])
            if x["capital"] and a["colonies"].get(x["capital"]) == e and owner not in (None, e):
                add(b["day"], "capital", [e, owner], f"{empire_name(owner)} took the capital of {empire_name(e)}")
    won = next((p["victory"] for p in points if p["victory"].get("winner")), None)
    if won:
        add(num(won.get("day")), "victory", [], f"{empire_name(won['winner'])} won: {nice(won.get('condition') or '')}")
    return sorted(out, key=lambda e: e["day"])


# ---------------------------------------------------------------- export

def to_json(points):
    """The points as one small file that extract() reads back."""
    return stats_file.pack(points)


def to_csv(built):
    keys = [m["key"] for m in built["metrics"]]
    rows = [["year", "save", "saved_at", "empire"] + keys]
    for i, day in enumerate(built["days"]):
        for e in built["empires"]:
            values = [built["series"][k][e["id"]][i] for k in keys]
            if any(v is not None for v in values):
                rows.append([day, built["saves"][i]["name"], built["saves"][i]["date"], e["name"]] +
                            ["" if v is None else v for v in values])

    def cell(v):
        if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
            v = "'" + v                                      # a spreadsheet would run it as a formula
        v = str(v)
        return '"' + v.replace('"', '""') + '"' if any(c in v for c in ',"\n') else v
    return "\r\n".join(",".join(map(cell, r)) for r in rows) + "\r\n"


# ---------------------------------------------------------------- session for the web page
# The page adds files one by one; the points stay here, so they don't travel back and forth.
_points = []


def session_add(text, name, linked=False):
    """Returns how many new saves the file held (0: already loaded)."""
    have = {(p["game"], p["day"], p["date"], p["name"]) for p in _points}
    new = [p for p in extract(text, name, linked) if (p["game"], p["day"], p["date"], p["name"]) not in have]
    _points.extend(new)
    return len(new)


def session_games():
    return games(_points)


def session_run(last):
    """The saves of the run that ends in save `last`."""
    idx = [i for i, p in enumerate(_points) if p["game"] == _points[last]["game"]]
    return [idx[j] for j in pick([_points[i] for i in idx], idx.index(last))]


def session_build(indexes):
    return build([_points[i] for i in indexes])


def session_export(indexes, kind):
    chosen = sorted((_points[i] for i in indexes), key=lambda p: p["day"])
    return to_csv(build(chosen)) if kind == "csv" else to_json(chosen)


def session_clear():
    _points.clear()
