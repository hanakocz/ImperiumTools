"""Galaxy reshaper: lay a save's star systems out as a flat galaxy and rebuild every starlane.

Shapes
  disc    systems spread evenly over a flat disc
  spiral  a central bulge plus spiral arms (one arm per home system by default)

What it changes
  - galaxy.systems.*.position / layout_3d / layout_flat (the y spread stays small)
  - galaxy.starlanes: rebuilt from scratch; nearby systems are linked, blue lanes never
    cross each other, every system is reachable over blue lanes, no dead ends
  - travel days follow lane length (scaled so the blue average matches the source save)
  - red lanes (Voidfarer Drive): random shortcuts where the blue route is much longer -
    between neighbouring arms, around bottlenecks or across the galaxy; as many as the source had
  - systems with home_species are spread evenly: an equal-angle ring when that fits
    (one home per arm, or <= 6 homes on a disc), otherwise an even spread over the shape
  - warden systems (guardian_tier) are placed after the lanes exist: never next to a home,
    weak ones ~2-3 lanes from the nearest home, strong ones ~4+ (and physically farther),
    kept apart from each other and shared out between players. Homes always come first.
  - ships flying along a lane are stopped at the system they left (their routes are gone)
  - lane_blocks / lane_boosts / lane_slows entries on lanes that no longer exist are dropped
  - save_slot is set to the output name, so saving in game does not overwrite the source

Everything else (planets, colonies, fleets, diplomacy, ...) is left alone. It is meant for
fresh (turn 0) saves: in a game in progress colonized systems get scattered across the map.

Spiral arm thickness
  default         vanilla-like galaxy size; arms get as wide as needed to hold the systems
                  (thin on small maps, ~2-3 systems wide on big ones)
  arm_systems N   arms about N systems wide; the galaxy shrinks or grows to fit, and arms
                  always keep a clear gap between them. Fewer arms also gives thicker arms.

The same save, options and seed always give the same result (also in the browser version).
"""
import heapq, itertools, math, random, re, struct, zlib
from types import SimpleNamespace

from .savefmt import ToolError, load_save, dump_save, version_warnings, game_progress, progress_text

# Reference scale: 61 systems fit nicely in a radius of ~1650 (vanilla "large" spans about +-1450).
REF_SYSTEMS = 61
REF_RADIUS = {"spiral": 1650.0, "disc": 1500.0}
PACKING = 2.0                    # random packing at min spacing d needs ~2 d^2 per system
ARM_SPREAD = 1.7                 # arm scatter is cut off at +-1.7 sigma (crisp edges)

# name: (default, help, min, max, step). The CLI and the web page are both built from this table;
# values outside min..max are refused (the web form also uses min/max/step for its inputs).
OPTIONS = {
    "shape":          ("spiral", "disc = even spread over a disc; spiral = bulge plus spiral arms", None, None, None),
    "seed":           (1, "different seed = different layout", 0, 2**31 - 1, 1),
    "arms":           (0, "spiral arms; 0 = one per home system (4 if that is <2 or >8)", 0, 12, 1),
    "arm_systems":    (0.0, "spiral: about how many systems wide an arm is (1.5 = thin paths, 3-4 = thick arms); 0 = automatic", 0.0, 10.0, 0.5),
    "twist":          (0.95, "spiral: how far arms wind, in half-turns from core to rim", 0.2, 3.0, 0.05),
    "arm_scatter":    (0.0, "spiral, expert: raw sideways scatter (sigma, in map units) of systems around an arm's centre line; "
                            "0 = automatic. Ignored when arm_systems is set", 0.0, 1000.0, 5.0),
    "core":           (0.13, "spiral: share of systems in the central bulge", 0.0, 0.6, 0.01),
    "radius":         (0.0, "galaxy radius; 0 = scale with the number of systems", 0.0, 20000.0, 50.0),
    "spacing":        (190.0, "minimum distance between systems", 60.0, 600.0, 10.0),
    "thickness":      (70.0, "vertical scatter (sigma) at the centre; the rim gets ~30%", 0.0, 500.0, 5.0),
    "home_radius":    (0.62, "home systems sit at this fraction of the radius", 0.1, 0.95, 0.01),
    "lanes":          (4.0, "target average lanes per system", 2.0, 8.0, 0.1),
    "max_lane":       (520.0, "longest normal blue lane", 150.0, 3000.0, 10.0),
    "home_lanes":     (4, "minimum lanes at a home system", 1, 10, 1),
    "max_lanes":      (10, "maximum lanes at any system", 3, 20, 1),
    "red":            (-1, "number of red lanes; -1 = same as the source save", -1, 100, 1),
    "red_min_detour": (1.3, "a red lane needs a blue route >= this x its length; bigger detours are picked more often", 1.0, 20.0, 0.1),
    "red_reach":      (1.0, "longest red lane as a fraction of the galaxy diameter", 0.1, 1.0, 0.05),
    "red_days_mult":  (1.0, "multiplier on red lane days (1 = same speed per distance as blue)", 0.1, 10.0, 0.1),
    "mean_days":      (0.0, "average blue travel days; 0 = same as the source save", 0.0, 100.0, 0.5),
    "min_days":       (3, "shortest travel time of any lane, in days", 1, 50, 1),
    "midgame":        (False, "allow a save that is not at turn 0 (colonized systems get scattered)", None, None, None),
}

TIER_RANK = {"weak": 0, "minor": 0, "normal": 1, "medium": 1, "moderate": 1,
             "strong": 2, "major": 2, "elite": 3, "ancient": 3}


def arm_band(arm_width):         # full width of an arm band (average over its length)
    return 2 * ARM_SPREAD * 1.2 * arm_width


def arm_offset(rng, arm_width, t):
    """Sideways offset from the arm centre line: triangular, so arms have clear edges."""
    return (rng.random() + rng.random() - 1.0) * ARM_SPREAD * arm_width * (0.8 + 0.8 * t)


def spiral_area(R, arms, twist, arm_width, spacing, core_share):
    """Rough area a spiral covers: bulge + arms (length x effective width)."""
    core_r = 0.23 * R
    width = max(spacing * 1.15, arm_band(arm_width))
    length, steps = 0.0, 200
    for i in range(steps):
        t0, t1 = i / steps, (i + 1) / steps
        r0, r1 = core_r + t0 * (R - core_r), core_r + t1 * (R - core_r)
        da = twist * math.pi / steps
        length += math.hypot(r1 - r0, (r0 + r1) / 2 * da)
    return math.pi * core_r ** 2 + arms * length * width


def galaxy_radius(A, n, arms, custom_width):
    scale = math.sqrt(n / REF_SYSTEMS)
    if A.shape == "disc":
        return REF_RADIUS["disc"] * scale * A.spacing / 190.0
    per_system = PACKING * A.spacing ** 2      # area one system needs inside an arm
    if not custom_width:
        # keep a vanilla-like galaxy size; arms get as thick as they need to be to hold the systems
        R = REF_RADIUS["spiral"] * scale * A.spacing / 190.0
        lo, hi = 1.0, 5000.0
        for _ in range(60):
            mid = (lo + hi) / 2
            if spiral_area(R, arms, A.twist, mid, A.spacing, A.core) < per_system * n: lo = mid
            else: hi = mid
        A.arm_width = max(A.arm_width, hi)
        return R
    lo, hi = 100.0, 50000.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if spiral_area(mid, arms, A.twist, A.arm_width, A.spacing, A.core) < per_system * n: lo = mid
        else: hi = mid
    # arms must not melt together: at 60% radius the gap between arm centres >= 2 x arm width
    width = max(A.spacing * 1.15, arm_band(A.arm_width))
    return max(lo, 2.0 * width * arms / (2 * math.pi * 0.6))


def natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def lane_key(a, b):
    return tuple(sorted((a, b), key=natural))


def make_options(**overrides):
    unknown = set(overrides) - set(OPTIONS)
    if unknown:
        raise ToolError(f"Unknown option(s): {', '.join(sorted(unknown))}")
    A = SimpleNamespace(**{k: v[0] for k, v in OPTIONS.items()})
    for k, v in overrides.items():
        if v is None: continue
        default = OPTIONS[k][0]
        try:
            v = type(default)(v) if not isinstance(default, bool) else bool(v)
        except (TypeError, ValueError):
            raise ToolError(f"Option {k}: {v!r} is not a valid {type(default).__name__}")
        lo, hi = OPTIONS[k][2], OPTIONS[k][3]
        if lo is not None and not (lo <= v <= hi):
            raise ToolError(f"Option {k}: {v} is outside the allowed range {lo:g} to {hi:g}.")
        setattr(A, k, v)
    if A.home_lanes > A.max_lanes:
        raise ToolError(f"home_lanes ({A.home_lanes}) cannot be more than max_lanes ({A.max_lanes}).")
    if A.shape not in ("disc", "spiral"):
        raise ToolError("shape must be 'disc' or 'spiral'")
    return A


def option_table():
    """The options as a list, for building forms: [{name, default, type, help, min, max, step}]."""
    return [{"name": k, "default": v[0], "type": type(v[0]).__name__, "help": v[1],
             "min": v[2], "max": v[3], "step": v[4]} for k, v in OPTIONS.items()]


def inspect(save_text):
    """Quick facts about a save, for showing before running (and the turn-0 check)."""
    d, _ = load_save(save_text)
    S = d["galaxy"]["systems"]
    lanes = d["galaxy"].get("starlanes", {})
    tiers = {}
    for s in S.values():
        if s.get("guardian_tier"): tiers[s["guardian_tier"]] = tiers.get(s["guardian_tier"], 0) + 1
    return {
        "systems": len(S),
        "homes": sum(1 for s in S.values() if s.get("home_species")),
        "wardens": tiers,
        "blue_lanes": sum(1 for l in lanes.values() if l.get("type") == "blue"),
        "red_lanes": sum(1 for l in lanes.values() if l.get("type") == "red"),
        "galaxy_size": d.get("galaxy_size"),
        "progress": game_progress(d),
        "warnings": version_warnings(d),
    }


def run(save_text, slot_name, **options):
    """Reshape a save. Returns dict(save_text, report=[lines], warnings=[lines], map=viewer data).

    slot_name: the in-game save name (the output file name without .json).
    Raises ToolError for problems the user has to fix.
    """
    A = make_options(**options)
    d, trailing = load_save(save_text)
    warnings = version_warnings(d)
    prog = game_progress(d)
    if not prog["fresh"]:
        msg = ("This save is not at the start of a game (" + progress_text(prog) + "). Reshaping moves "
               "every system, so colonized systems get scattered across the galaxy.")
        if not A.midgame:
            raise ToolError(msg + " Allow mid-game saves to continue anyway.")
        warnings.append(msg)

    log = []
    A.arm_width = A.arm_scatter               # internal name for the arm scatter (sigma)
    custom_width = bool(A.arm_systems or A.arm_width)
    if A.arm_systems: A.arm_width = A.arm_systems * 1.25 * A.spacing / arm_band(1.0)
    A.arm_width = A.arm_width or 55.0
    rng = random.Random(A.seed)

    S = d["galaxy"]["systems"]
    old_lanes = d["galaxy"]["starlanes"]
    ids = sorted(S, key=natural)
    n = len(ids)
    if n < 3:
        raise ToolError("This save has fewer than 3 systems.")
    homes = [k for k in ids if S[k].get("home_species")]
    others = [k for k in ids if k not in homes]

    old_blue_days = [l["base_travel_days"] for l in old_lanes.values() if l.get("type") == "blue"]
    mean_days = A.mean_days or (sum(old_blue_days) / len(old_blue_days) if old_blue_days else 10.0)
    n_red = A.red if A.red >= 0 else sum(1 for l in old_lanes.values() if l.get("type") == "red")

    n_arms = A.arms or (len(homes) if 2 <= len(homes) <= 8 else 4)
    R = A.radius or galaxy_radius(A, n, n_arms, custom_width)

    # ---- place systems -------------------------------------------------------
    def y_at(r):
        s = A.thickness * (1.0 - 0.7 * min(r / R, 1.0))
        return max(-2.5 * s, min(2.5 * s, rng.gauss(0, s)))

    def arm_point(arm, t, core_r):
        r = core_r + t * (R - core_r)
        a = arm * 2 * math.pi / n_arms + A.twist * math.pi * t
        return r * math.cos(a), r * math.sin(a), r, a

    def shape_sample(core_r):
        """One random point from the galaxy's shape (used to spread homes)."""
        if A.shape == "disc":
            r = R * math.sqrt(rng.random()); a = rng.random() * 2 * math.pi
            return r * math.cos(a), r * math.sin(a)
        t = rng.random()
        cx, cz, r, a = arm_point(rng.randrange(n_arms), t, core_r)
        off = arm_offset(rng, A.arm_width, t)
        return cx + math.cos(a) * off, cz + math.sin(a) * off

    def home_spots(core_r):
        """Even home positions: an exact ring when that is fair, else a centroidal spread."""
        k = len(homes)
        if k == 0: return []
        if A.shape == "spiral" and k == n_arms or A.shape == "disc" and k <= 6:
            spots = []
            for i in range(k):
                if A.shape == "spiral":
                    t = (A.home_radius * R - core_r) / (R - core_r)
                    x, z, _, _ = arm_point(i, t, core_r)
                else:
                    a = i * 2 * math.pi / k
                    x, z = A.home_radius * R * math.cos(a), A.home_radius * R * math.sin(a)
                spots.append((x, z))
            return spots
        # Lloyd relaxation (k-means) over points of the shape, away from the very centre
        smp = [p for p in (shape_sample(core_r) for _ in range(6000)) if 0.3 * R < math.hypot(*p) < 0.85 * R]
        cen = [smp[0]]
        while len(cen) < k:   # farthest-point start
            cen.append(max(smp, key=lambda p: min(math.hypot(p[0]-c[0], p[1]-c[1]) for c in cen)))
        for _ in range(40):
            groups = [[] for _ in cen]
            for p in smp:
                groups[min(range(k), key=lambda i: (p[0]-cen[i][0])**2 + (p[1]-cen[i][1])**2)].append(p)
            cen = [(sum(p[0] for p in g)/len(g), sum(p[1] for p in g)/len(g)) if g else cen[i] for i, g in enumerate(groups)]
        # snap onto the shape (centroids can fall between spiral arms)
        return [min(smp, key=lambda p: (p[0]-c[0])**2 + (p[1]-c[1])**2) for c in cen]

    def place(spacing):
        pts, home_idx = [], []
        def free(x, z): return all(math.hypot(x - p[0], z - p[2]) >= spacing for p in pts)
        core_r = max(R * 0.23, A.spacing * math.sqrt(max(1, round(n * A.core))) * 0.75)
        for x, z in home_spots(core_r):
            if not free(x, z): return None
            pts.append((x, y_at(math.hypot(x, z)) * 0.3, z)); home_idx.append(len(pts) - 1)
        if A.shape == "disc":
            # best-candidate sampling: each new system goes where it is farthest from the rest
            while len(pts) < n:
                best = None
                for _ in range(40):
                    r = R * math.sqrt(rng.random()); a = rng.random() * 2 * math.pi
                    x, z = r * math.cos(a), r * math.sin(a)
                    g = min((math.hypot(x - p[0], z - p[2]) for p in pts), default=1e9)
                    if best is None or g > best[0]: best = (g, x, z)
                if best[0] < spacing * 0.75: return None
                pts.append((best[1], y_at(math.hypot(best[1], best[2])), best[2]))
        else:
            n_core = round(n * A.core)
            n_arm = n - len(homes) - n_core
            per_arm = max(1, math.ceil(n_arm / n_arms))
            tries = stuck = 0
            while len(pts) < n:
                tries += 1; stuck += 1
                if tries > 50000: return None
                if len(pts) < len(homes) + n_core:
                    r = core_r * math.sqrt(rng.random()); a = rng.random() * 2 * math.pi
                    x, z = r * math.cos(a), r * math.sin(a)
                else:
                    j = len(pts) - len(homes) - n_core
                    t = min(1.0, (j // n_arms + rng.random()) / per_arm)
                    arm = j % n_arms
                    if stuck > 300:            # its slice of the arm is full: anywhere on any arm
                        t, arm = rng.random(), rng.randrange(n_arms)
                    cx, cz, r, a = arm_point(arm, t, core_r)
                    off = arm_offset(rng, A.arm_width, t)
                    along = rng.gauss(0, 30)
                    x = cx - math.sin(a) * along + math.cos(a) * off
                    z = cz + math.cos(a) * along + math.sin(a) * off
                    if math.hypot(x, z) > R * 1.05: continue
                if free(x, z):
                    pts.append((x, y_at(math.hypot(x, z)), z)); stuck = 0
        return pts, home_idx

    spacing = A.spacing
    for _ in range(12):
        placed = place(spacing)
        if placed: break
        spacing *= 0.92
    else:
        raise ToolError("Could not place the systems; try a larger radius or a smaller spacing.")
    pts, home_idx = placed

    # Non-home systems first get placeholder slots; which real system sits in which slot is
    # decided after the lanes exist (wardens by distance from homes, the rest at random).
    pos = {h: pts[home_idx[i]] for i, h in enumerate(homes)}
    for k, i in zip(others, [i for i in range(n) if i not in home_idx]):
        pos[k] = pts[i]

    # ---- lanes ---------------------------------------------------------------
    def d2(a, b): return math.hypot(pos[a][0] - pos[b][0], pos[a][2] - pos[b][2])
    def d3(a, b): return math.dist(pos[a], pos[b])

    def crosses(a, b, c, e):
        if len({a, b, c, e}) < 4: return False
        def o(p, q, r): return (pos[q][0]-pos[p][0])*(pos[r][2]-pos[p][2]) - (pos[q][2]-pos[p][2])*(pos[r][0]-pos[p][0])
        return o(a, b, c) * o(a, b, e) < 0 and o(c, e, a) * o(c, e, b) < 0

    def dist_to_lane(k, a, b):
        ax, az, bx, bz = pos[a][0], pos[a][2], pos[b][0], pos[b][2]
        px, pz = pos[k][0], pos[k][2]
        L2 = (bx-ax)**2 + (bz-az)**2 or 1e-9
        t = max(0.0, min(1.0, ((px-ax)*(bx-ax) + (pz-az)*(bz-az)) / L2))
        return math.hypot(px - ax - t*(bx-ax), pz - az - t*(bz-az))

    def grazes_star(a, b, gap=90.0):
        return any(dist_to_lane(k, a, b) < gap for k in ids if k not in (a, b))

    edges, deg, adj = set(), {k: 0 for k in ids}, {k: set() for k in ids}
    parent = {k: k for k in ids}
    def find(k):
        while parent[k] != k: parent[k] = parent[parent[k]]; k = parent[k]
        return k
    def add(a, b):
        edges.add(lane_key(a, b)); deg[a] += 1; deg[b] += 1
        adj[a].add(b); adj[b].add(a); parent[find(a)] = find(b)
    def crosses_any(a, b): return any(crosses(a, b, x, y) for x, y in edges)

    # Gabriel graph: link a-b when no other system sits in the circle with diameter a-b (planar)
    gabriel = []
    for a, b in itertools.combinations(ids, 2):
        mx, mz, rr = (pos[a][0]+pos[b][0])/2, (pos[a][2]+pos[b][2])/2, d2(a, b)/2
        if all(math.hypot(pos[k][0]-mx, pos[k][2]-mz) >= rr for k in ids if k != a and k != b):
            gabriel.append((d2(a, b), a, b))
    gabriel.sort()
    # 1) spanning tree: everything reachable
    for L, a, b in gabriel:
        if find(a) != find(b): add(a, b)
    # 2) short Gabriel lanes that do not graze another star
    for L, a, b in gabriel:
        if lane_key(a, b) in edges or L > A.max_lane: continue
        if deg[a] >= A.max_lanes or deg[b] >= A.max_lanes or grazes_star(a, b): continue
        add(a, b)
    # 3) more non-crossing lanes, shortest first, up to the target density
    for L, a, b in sorted((d2(a, b), a, b) for a, b in itertools.combinations(ids, 2)):
        if 2 * len(edges) / n >= A.lanes or L > A.max_lane * 1.2: break
        if lane_key(a, b) in edges or deg[a] >= A.max_lanes - 1 or deg[b] >= A.max_lanes - 1: continue
        if grazes_star(a, b) or crosses_any(a, b): continue
        add(a, b)
    # 4) no dead ends, and homes get their minimum
    def top_up(k, need, reach, strict=True):
        for L, m in sorted((d2(k, m), m) for m in ids if m != k):
            if deg[k] >= need or L > A.max_lane * reach: break
            if lane_key(k, m) in edges or deg[m] >= A.max_lanes: continue
            if (strict and grazes_star(k, m)) or crosses_any(k, m): continue
            add(k, m)
    for k in ids:
        if deg[k] < 2: top_up(k, 2, 1.6)
    for h in homes: top_up(h, A.home_lanes, 1.4)
    # last resort: longer lanes that may pass close to a star (still never crossing)
    for k in ids:
        if deg[k] < 2: top_up(k, 2, 4.0, strict=False)
    for h in homes: top_up(h, A.home_lanes, 4.0, strict=False)

    # red lanes: shortcuts where the blue route is much longer than the red lane.
    # Picked one by one at random, weighted by how much they save given the lanes so far,
    # so they bridge neighbouring arms, bypass bottlenecks, and sometimes cross the galaxy.
    def blue_dist(s0):
        D = {s0: 0.0}; q = [(0.0, s0)]
        while q:
            c, u = heapq.heappop(q)
            if c > D[u]: continue
            for v in adj[u]:
                w = c + d3(u, v)
                if w < D.get(v, 1e18): D[v] = w; heapq.heappush(q, (w, v))
        return D
    reds = []
    if n_red:
        ix = {k: i for i, k in enumerate(ids)}
        D = [[0.0] * n for _ in ids]
        for k in ids:
            dk = blue_dist(k); row = D[ix[k]]
            for m, v in dk.items(): row[ix[m]] = v
        min_len = max(1.2 * A.max_lane, 2.5 * spacing)
        max_len = 2 * R * A.red_reach
        cands = []
        for a, b in itertools.combinations(others, 2):
            L = d3(a, b)
            if not (min_len <= L <= max_len) or b in adj[a]: continue
            if any(dist_to_lane(h, a, b) < 150 for h in homes): continue
            if grazes_star(a, b, gap=45.0): continue
            cands.append((L, a, b))
        used = []
        while len(reds) < n_red:
            pool, weights = [], []
            for L, a, b in cands:
                detour = D[ix[a]][ix[b]] / L
                if detour < A.red_min_detour: continue
                if deg[a] >= A.max_lanes or deg[b] >= A.max_lanes: continue
                if any(d2(a, u) < 2 * spacing or d2(b, u) < 2 * spacing for u in used): continue
                if any(crosses(a, b, x, y) for x, y in reds): continue
                pool.append((L, a, b)); weights.append((detour - 1.0) ** 2)
            if not pool: break
            L, a, b = rng.choices(pool, weights)[0]
            reds.append(lane_key(a, b)); used += [a, b]; deg[a] += 1; deg[b] += 1
            # all-pairs update with the new lane: d(u,v) = min(d, d(u,a)+L+d(b,v), d(u,b)+L+d(a,v))
            ia, ib, Lr = ix[a], ix[b], L * A.red_days_mult
            Da, Db = D[ia][:], D[ib][:]
            for u in range(n):
                du_a, du_b, row = Da[u], Db[u], D[u]
                for v in range(n):
                    w = min(du_a + Lr + Db[v], du_b + Lr + Da[v])
                    if w < row[v]: row[v] = w
        if len(reds) < n_red:
            warnings.append(f"Placed {len(reds)} of {n_red} red lanes (no more suitable pairs).")

    # ---- put systems into slots: wardens by tier, then everything else at random ----------
    wardens = [k for k in others if S[k].get("guardian_tier")]
    plain = [k for k in others if not S[k].get("guardian_tier")]

    def bfs(src_list):
        H = {k: 0 for k in src_list}; q = list(src_list); i = 0
        while i < len(q):
            u = q[i]; i += 1
            for v in adj[u]:
                if v not in H: H[v] = H[u] + 1; q.append(v)
        return H
    hop_home = bfs(homes) if homes else {k: 0 for k in ids}
    owner = {}                                 # nearest home of every slot (by lanes)
    if homes:
        hh = {h: bfs([h]) for h in homes}
        for k in ids:
            owner[k] = min(homes, key=lambda h: (hh[h].get(k, 1e9), h))
    max_hop = max(hop_home.values()) if hop_home else 0

    def target_hops(tier):
        r = TIER_RANK.get(tier, 1)
        return min(max_hop, [2, 3, 4, 5][min(r, 3)] + (1 if r >= 2 and max_hop >= 7 else 0))

    # strongest first: they have the fewest good spots
    wardens.sort(key=lambda k: (-TIER_RANK.get(S[k]["guardian_tier"], 1), rng.random()))
    free_slots = set(others)
    chosen = {}                                # warden system -> slot
    per_home = {h: 0 for h in homes}
    hop_cache = {}
    for w in wardens:
        tier = S[w]["guardian_tier"]
        tgt = min(max_hop, target_hops(tier) + (1 if rng.random() < 0.35 else 0))   # a little variety
        placed_slots = list(chosen.values())
        for c in placed_slots:
            if c not in hop_cache: hop_cache[c] = bfs([c])
        best = None
        for sl in sorted(free_slots, key=natural):               # fixed order: same seed, same map
            hop = hop_home.get(sl, 0)
            if homes and hop < 2 and max_hop >= 2: continue      # never next to a capital
            score = -3.0 * abs(hop - tgt)
            if placed_slots:                                      # keep wardens apart
                gap = min(hop_cache[c].get(sl, 99) for c in placed_slots)
                score += 1.5 * min(gap, 4)
            if homes:                                             # share them out between players
                score -= 2.0 * per_home[owner[sl]]
            if homes and TIER_RANK.get(tier, 1) >= 1:             # stronger: also physically farther
                score += min(d2(sl, h) for h in homes) / (3 * spacing)
            score += rng.random() * 0.5
            if best is None or score > best[0]: best = (score, sl)
        if best is None:                                          # tiny map: anything free
            best = (0, rng.choice(sorted(free_slots, key=natural)))
        chosen[w] = best[1]; free_slots.discard(best[1])
        if homes: per_home[owner[best[1]]] += 1
    rest = sorted(free_slots, key=natural); rng.shuffle(rest)
    perm = {h: h for h in homes}
    perm.update({sl: w for w, sl in chosen.items()})
    perm.update(dict(zip(rest, plain)))
    # relabel everything built on slot labels
    new_pos = {perm[k]: v for k, v in pos.items()}
    pos.clear(); pos.update(new_pos)
    edges = {lane_key(perm[a], perm[b]) for a, b in edges}
    reds = [lane_key(perm[a], perm[b]) for a, b in reds]
    new_adj = {perm[k]: {perm[v] for v in vs} for k, vs in adj.items()}
    adj.clear(); adj.update(new_adj)
    new_deg = {perm[k]: v for k, v in deg.items()}
    deg.clear(); deg.update(new_deg)
    hop_home = {perm[k]: v for k, v in hop_home.items()}

    # ---- travel days ---------------------------------------------------------
    unit = (sum(d3(a, b) for a, b in edges) / len(edges)) / mean_days
    lanes = {}
    for a, b in edges:
        lanes[f"{a}|{b}"] = {"base_travel_days": max(A.min_days, round(d3(a, b) / unit)),
                             "system_a": a, "system_b": b, "type": "blue"}
    for a, b in reds:
        lanes[f"{a}|{b}"] = {"base_travel_days": max(A.min_days, round(d3(a, b) / unit * A.red_days_mult)),
                             "system_a": a, "system_b": b, "type": "red"}
    lanes = dict(sorted(lanes.items()))

    # ---- write into the save -------------------------------------------------
    for k in ids:
        # 3 decimals: the game keeps 32-bit floats anyway, and rounding hides last-bit differences
        # between math libraries (browser vs desktop), so a seed gives the same file everywhere
        x, y, z = (round(c, 3) for c in pos[k])
        S[k]["position"] = [x, y, z]
        S[k]["layout_3d"] = [x, y, z]
        S[k]["layout_flat"] = [x, 0.0, z]
    d["galaxy"]["starlanes"] = lanes

    stopped = 0
    for sh in d.get("ships", {}).values():
        if sh.get("in_transit") or (sh.get("movement_order") or {}).get("type") == "starlane":
            sh["in_transit"] = False; sh["movement_order"] = {}; stopped += 1
    def lane_alive(a, b): return f"{a}|{b}" in lanes or f"{b}|{a}" in lanes
    dropped = 0
    for key in ("lane_blocks", "lane_boosts", "lane_slows"):
        tab = d.get(key)
        if not isinstance(tab, dict): continue
        for k in list(tab):
            v = tab[k]
            pair = None
            if "|" in k: pair = k.split("|", 1)
            elif isinstance(v, dict) and "system_id" in v and "target" in v: pair = (v["system_id"], v["target"])
            elif isinstance(v, dict) and "system_a" in v and "system_b" in v: pair = (v["system_a"], v["system_b"])
            if pair is None or not lane_alive(*pair):
                del tab[k]; dropped += 1

    d["save_slot"] = slot_name

    # ---- report --------------------------------------------------------------
    cr = sum(1 for p, q in itertools.combinations(edges, 2) if crosses(*p, *q))
    days = [l["base_travel_days"] for l in lanes.values() if l["type"] == "blue"]
    ys = [p[1] for p in pos.values()]
    log.append(f"shape {A.shape}" + (f", {n_arms} arms (width {A.arm_width:.0f}, ~{arm_band(A.arm_width) / (1.25 * A.spacing):.1f} systems)" if A.shape == "spiral" else "") +
               f", seed {A.seed}, {n} systems, radius {R:.0f}, spacing {spacing:.0f}, y {min(ys):.0f}..{max(ys):.0f}")
    log.append(f"blue lanes {len(edges)} (crossings {cr}), red lanes {len(reds)}, "
               f"lanes per system {min(deg.values())}-{max(deg.values())} avg {2*len(lanes)/n:.1f}")
    log.append(f"blue days {min(days)}-{max(days)}, mean {sum(days)/len(days):.1f} (source mean {mean_days:.1f})")
    for a, b in reds[:8]:
        log.append(f"red {a}|{b}: {lanes[a+'|'+b]['base_travel_days']} days, blue route {round(blue_dist(a)[b] / unit)} days")
    if len(reds) > 8: log.append(f"... and {len(reds) - 8} more red lanes")
    if homes:
        hd = {h: blue_dist(h) for h in homes}
        far = [round(hd[h][o] / unit) for h, o in itertools.combinations(homes, 2)]
        log.append(f"homes {len(homes)}: lanes {sorted(deg[h] for h in homes)}"
                   + (f", days between homes {min(far)}-{max(far)}" if far else ""))
    if wardens:
        by_tier = {}
        for w in wardens: by_tier.setdefault(S[w]["guardian_tier"], []).append(hop_home.get(w))
        wh = {w: bfs([w]) for w in wardens}
        gaps = [min(wh[w].get(o, 99) for o in wardens if o != w) for w in wardens] if len(wardens) > 1 else []
        log.append("wardens: lanes from nearest home " + ", ".join(f"{t} {sorted(v)}" for t, v in sorted(by_tier.items()))
                   + (f"; lanes to nearest other warden {min(gaps)}-{max(gaps)}" if gaps else ""))
        if homes:
            near = {h: 0 for h in homes}
            for w in wardens: near[min(homes, key=lambda h: (bfs([h]).get(w, 1e9), h))] += 1
            log.append(f"wardens nearest each home: {sorted(near.values())}")
    if stopped: log.append(f"stopped {stopped} ships that were flying along lanes (they wait at the system they left)")
    if dropped: log.append(f"dropped {dropped} lane block/boost/slow entries on lanes that no longer exist")

    view = {
        "radius": R,
        "systems": [{"id": k, "name": S[k].get("name", ""), "x": pos[k][0], "y": pos[k][1], "z": pos[k][2],
                     "home": S[k].get("home_species") or "", "warden": S[k].get("guardian_tier") or "",
                     "star": S[k].get("star_type") or ""}
                    for k in ids],
        "lanes": [{"a": l["system_a"], "b": l["system_b"], "type": l["type"], "days": l["base_travel_days"]}
                  for l in lanes.values()],
    }
    return {"save_text": dump_save(d, trailing), "report": log, "warnings": warnings, "map": view}


def preview_png(view, W=900):
    """Top-down PNG of a run's map: homes yellow, weak wardens orange, stronger wardens magenta."""
    R = view["radius"]
    pos = {s["id"]: s for s in view["systems"]}
    img = [bytearray(b"\x0c\x0e\x18" * W) for _ in range(W)]
    sc = (W / 2 - 30) / (R * 1.08)
    def px(k): return int(W / 2 + pos[k]["x"] * sc), int(W / 2 - pos[k]["z"] * sc)
    def put(x, y, c):
        if 0 <= x < W and 0 <= y < W: img[y][3*x:3*x+3] = bytes(c)
    def line(p, q, c):
        m = max(abs(q[0]-p[0]), abs(q[1]-p[1]), 1)
        for i in range(m + 1): put(p[0] + (q[0]-p[0]) * i // m, p[1] + (q[1]-p[1]) * i // m, c)
    def dot(p, r, c):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if dx*dx + dy*dy <= r*r: put(p[0]+dx, p[1]+dy, c)
    for l in view["lanes"]:
        line(px(l["a"]), px(l["b"]), (230, 70, 70) if l["type"] == "red" else (80, 130, 220))
    for s in view["systems"]:
        if s["home"]: dot(px(s["id"]), 7, (255, 210, 60))
        elif s["warden"]: dot(px(s["id"]), 6, (255, 140, 40) if TIER_RANK.get(s["warden"], 1) == 0 else (220, 40, 200))
        else: dot(px(s["id"]), 4, (235, 235, 235))
    rows = b"".join(b"\x00" + bytes(r) for r in img)
    def chunk(t, data): return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, W, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
