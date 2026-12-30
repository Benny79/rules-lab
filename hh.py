"""hh.py - Horus Heresy (third edition): what a unit may carry at once, and the dice.

Part 1, the loadout: takes a unit as sheets.py read it from the book and the player's picks, applies them one option at a
time and refuses what the page does not allow. Something exchanged away is gone, so it can neither be fired nor swapped again.
Part 2, the dice: each model uses one ranged weapon and one melee weapon, the way the rulebook says, not everything it owns.
Standard library only, no model involved.
"""
import collections
import difflib
import json
import random
import re

from sheets import FIX, MOUNT, NUMS, key, list_key, stem, things, tidy   # noqa: F401

rnd = random.random
NEED = ("M", "WS", "BS", "S", "T", "W", "I", "A", "SAV")
NEEDV = ("M", "BS", "F", "Sd", "R", "HP")


class Bad(ValueError):
    pass


def d6():
    return int(rnd() * 6) + 1


ONE = 1.3 / 6       # Brendan's dice: a 1 comes up 30% more often than it should (21.7% instead of 16.7%)


def brendan():
    x = rnd()
    return 1 if x < ONE else 2 + int((x - ONE) / (1 - ONE) * 5)


def curse(job, a, b):
    """The house joke: whichever side Brendan plays rolls every one of its dice with his luck."""
    who = job.get("brendan") if job.get("brendan") in ("a", "b") else ""
    for side, u in (("a", a), ("b", b)):
        u["die"] = brendan if side == who else d6
    return who


# ================================================================ part 1: what can be carried
def mkey(name):
    """Like key(), but a sponson gun and a hull gun of the same make stay different items."""
    t = tidy(name)
    m = MOUNT.search(t)
    return (re.sub(r"[^a-z]", "", m[0].lower()) if m else "") + key(t)


def plural(t):
    return bool(re.search(r"[^s]s$", tidy(t)))


GROUPS = {"power": "sword axe maul lance blade glaive stave staff", "force": "sword axe maul staff stave glaive", "charnabal": "sabre tabar glaive sword",
          "frost": "blade sword axe claw", "chain": "sword axe", "caedere": "", "perdition": ""}


KNOWN = re.compile(r"^(?:(?:frag|krak|rad|stasis) grenades?|searchlights?|(?:.* )?(?:scanner|vox|vexilla|standard|auspex|familiar|controller|dozer blade|shields?|signum|vox relay|interlock|array|"
                   r"cameleoline|furnace|spheres?|shriekers?|narthecium|servo-arm|flare launchers?|teleportation transponder|diffraction field|jump packs?)|icon.*|cognis-signum|nuncio-vox|smoke.*|blast-?charger|none)$", re.I)


class Catalogue:
    """The weapons and wargear lists of all books of one game. Same page first, then the same book, then the others."""

    def __init__(self, books, effects=None, extras=None):
        self.books, self.effects, self.extras = books, effects or {}, extras or {}
        self.idx, self.lists = {}, {}
        for bid, b in books.items():
            ix = self.idx[bid] = collections.OrderedDict()
            for w in b["weapons"]:
                base = re.sub(r"\s*[-\u2013]\s*[A-Z]\w+( \w+)?$", "", w["name"]) if "(Secondary)" in w["name"] else w["name"]
                ix.setdefault(key(base), []).append(dict(w, name=base, profile=w["profile"] or (w["name"][len(base):].strip(" -\u2013"))))
            self.lists[bid] = {list_key(k).rstrip("s"): (k, v) for k, v in b["lists"].items()}
        self.fill_gaps()
        self.fill_stats()
        self.cache = {}

    def printed(self, bid, page):
        """The number printed on a page; the file itself counts its cover too."""
        try:
            return page - int(self.books[bid].get("front") or 0)
        except (KeyError, TypeError, ValueError):
            return page


    def fill_stats(self):
        """The Astartes and Hereticus books share their unit pages: a number lost in one scan is read from the other."""
        by = collections.defaultdict(list)
        for b in self.books.values():
            for u in b["units"]:
                for t in u["types"]:
                    by[(stem(t["name"]), u["vehicle"])].append((u, t))
        for ts in by.values():
            for u, t in ts:
                for u2, t2 in ts:
                    same = u2["points"] == u["points"] or stem(u2["title"]) == stem(u["title"])
                    if t2 is not t and same and all(t["stats"][k] == v for k, v in t2["stats"].items() if k in t["stats"]):
                        for k, v in t2["stats"].items():
                            t["stats"].setdefault(k, v)

    def known(self, name, bid, page):
        return bool(KNOWN.search(name)) and len(name) < 40 or bool(self.rows(name, bid, page)) or bool(re.fullmatch(r"(?:.*[- ])?combi-\w+", name, re.I))

    def split(self, name, bid, page):
        """'Banestrike bolter Bolt pistol' (a lost bullet) -> both, when both halves are known."""
        if self.rows(name, bid, page):
            return [name]
        for m in re.finditer(r"\s+(?=[A-Z])", name):
            a, b = name[:m.start()], name[m.end():]
            if self.known(a, bid, page) and self.known(b, bid, page):
                return [a] + self.split(b, bid, page)
        return [name]

    def fill_gaps(self):
        """The same weapon is printed in several books: a cell one scan lost is taken from another."""
        by = collections.defaultdict(list)
        for ix in self.idx.values():
            for k, ps in ix.items():
                for p in ps:
                    by[(k, key(p["profile"]), p["kind"])].append(p)
        for ps in by.values():
            for p in ps:
                for f in ("R", "FP", "RS", "AP", "D", "IM", "AM", "SM"):
                    if p.get(f) == "":
                        p[f] = next((q[f] for q in ps if q.get(f)), "")
        for ps in by.values():
            for p in ps:
                p["unsure"] = []
                for f, v in (("AP", "-"), ("SM", "S"), ("AM", "A"), ("IM", "I"), ("FP", "1"), ("D", "1")):
                    if p.get(f) == "":
                        p[f] = v
                        p["unsure"].append(f)

    def order(self, bid):
        return [bid] + [b for b in self.idx if b != bid]

    def rows(self, name, bid, page):
        k = key(re.sub(r"\s*\(.*$", "", name) if "(" in name and not MOUNT.match(name) else name)
        for b in self.order(bid):
            ps = self.idx.get(b, {}).get(k)
            if ps:
                pages = [p["page"] for p in ps]
                pg = page if b == bid and page in pages else max(set(pages), key=pages.count) if b != bid else pages[-1]
                seen, out = set(), []
                for p in ps:
                    if p["page"] == pg and (p["profile"], p["kind"]) not in seen:
                        seen.add((p["profile"], p["kind"]))
                        out.append(p)
                return out
        return []

    def weapon(self, name, bid, page):
        """-> list of alternatives, each a list of profiles. Empty = not a weapon the books give numbers for."""
        ck = (key(name), bid, page)
        if ck not in self.cache:
            self.cache[ck] = self._weapon(name, bid, page)
        return self.cache[ck]

    def _weapon(self, name, bid, page):
        rows = self.rows(name, bid, page)
        if rows:
            return [rows]
        k = key(name)
        m = re.match(r"(?:.*\s)?combi-(\w+)$", MOUNT.sub("", tidy(name)).lower().strip())
        if m:                                       # bolter and a second weapon in one body
            first = self.rows("bolter", bid, page)
            for b in self.order(bid):
                sec = [p for kk, ps in self.idx[b].items() if kk.startswith(m[1][:4]) and "secondary" in kk for p in ps]
                if sec and first:
                    pg = sec[0]["page"]
                    return [[dict(p, profile="Bolter", combi=1) for p in first] +
                            [dict(p, profile=re.sub(r"\s*\(Secondary\)", "", p["name"]) + (" " + p["profile"] if p["profile"] else ""), combi=2) for p in sec if p["page"] == pg]]
        m = re.match(r"([a-z]+)weapon$", k) or re.match(r"(frost)blade", k)
        if m and GROUPS.get(m[1]):
            alts = []
            for t in GROUPS[m[1]].split():
                r = self.rows("%s %s" % (m[1], t), bid, page)
                if r:
                    alts.append(r)
            if alts:
                return alts
        for b in self.order(bid):                   # one misread letter
            near = difflib.get_close_matches(k, list(self.idx[b]), 1, .93) if len(k) > 6 else []
            if near:
                return [self.rows(self.idx[b][near[0]][0]["name"], b, page)]
        return []

    def list_items(self, name, bid):
        k = list_key(name).rstrip("s")
        for b in self.order(bid):
            ls = self.lists.get(b, {})
            hit = ls.get(k) or next((ls[x] for x in difflib.get_close_matches(k, list(ls), 1, .9)), None)
            if hit:
                return hit[1]
        return []


def heading(t):
    t = t.title() if t.isupper() else t
    return nice(re.sub(r"(?<=[A-Za-z])'S\b", "'s", re.sub(r" (Of|In|On|The|And|With)\b", lambda m: m[0].lower(), t)))


def label(add):
    c = collections.Counter(nice(re.sub(r"(?<![s'])s$", "", x)) if add.count(x) > 1 else nice(x) for x in add)
    return ", ".join("%d x %s" % (n, x) if n > 1 else x for x, n in c.items())


def nice(t):
    t = re.sub(r"\((\w+)/ ?(\w+)\)", r"(\1, \2)", t)
    t = re.sub(r"[':~*;.,\s]+$", "", tidy(t))
    return t[:1].upper() + t[1:]


def expand(u, cat, bid):
    """The page's options with the wargear lists filled in; 'X and/or Y' becomes one option for each."""
    out, names = [], [t["name"] for t in u["types"]]
    for oi, o in enumerate(u["options"]):
        if not o["ok"] or o["kind"] == "promote":
            continue
        who, needs, ch = o["who"], [], []
        for n in o["needs"]:
            m = re.match(r"items? from the (.+?) list", n)
            if any(stem(x) == stem("%s with %s" % (who, n)) for x in names):
                who = "%s with %s" % (who, n)       # 'Chosen with Jump Pack' is a kind of model, not something carried
            else:
                needs.append([a for q in cat.list_items(m[1], bid) for a in q["add"]] if m else [n])
        for p in o["pick"]:
            if "list" in p:
                for q in cat.list_items(p["list"], bid):
                    only = re.search(r"\(([^)]*?) only\)?$", " and ".join(q["add"]))
                    add = [re.sub(r"\s*\([^)]*? only\)?$", "", x) for x in q["add"]]
                    ch.append({"label": label(add), "add": add, "cost": q["cost"] + p["cost"], "each": True, "only": only[1] if only else "", "list": nice(p["list"])})
            else:
                add = [x for x in p["add"] if len(x) < 70]
                if add:
                    ch.append({"label": label(add), "add": add, "cost": p["cost"], "only": "", "weight": p.get("weight", 1), "list": "", "drop": p.get("drop")})
        if not ch:
            continue
        base = {"text": o["text"], "who": who, "must": o.get("must", False), "once": o.get("once", False), "lacks": [a for q in cat.list_items(o["lacks"], bid) for a in q["add"]] if o.get("lacks") else [], "limit": o["limit"], "per": o.get("per", 0), "needs": needs, "kind": o["kind"], "choices": ch, "all": o.get("all", False),
                "flat": o.get("flat", False), "cap": o.get("cap", 0), "many": o.get("many", False), "singly": o.get("singly", False)}
        drops = o["alts"] if o.get("alts") else [[d] for d in dict.fromkeys(o["drop"])] if o["kind"] == "swap" and (o.get("either") or o.get("any_of")) else [o.get("drop", [])]
        for n, d in enumerate(drops):
            out.append(dict(base, id="%d.%d" % (oi, n), drop=d))
    return out


def who_ok(who, name, names):
    if not who:
        return True
    w, t = stem(who), stem(name)
    if w == t:
        return True
    if any(stem(x) == w for x in names):
        return False
    return len(names) == 1 or set(w.split()) <= set(t.split()) or set(t.split()) <= set(w.split())


def find(items, name):
    """Index of a carried item, by its full name with mount, else by what it is."""
    k = mkey(name)
    for i, x in enumerate(items):
        if mkey(x) == k:
            return i
    k2 = key(name)
    if k == k2:                 # the option names no mount
        for i, x in enumerate(items):
            if key(x) == k2:
                return i
    near = difflib.get_close_matches(k2, [key(x) for x in items], 1, .9)
    return next((i for i, x in enumerate(items) if near and key(x) == near[0]), -1)


def cannot(o, m, names, choice=None):
    """Why this model may not take the option now; '' when it may."""
    t = names[m["t"]]
    if not who_ok(o["who"], t, names):
        return "only for: " + o["who"]
    if o["cap"]:
        w = choice.get("weight", 1) if choice else 1
        return "" if m["took"].get(o["id"], 0) + w <= o["cap"] else "both arms are used"
    if m["took"].get(o["id"]) and not o["many"] and (not o["singly"] or o["once"]):
        return "already taken"
    if choice and choice["only"] and not who_ok(choice["only"], t, names):
        return "only for: " + choice["only"]
    for n in o["needs"]:
        if all(find(m["items"], x) < 0 for x in n):
            return "needs: " + (n[0] if len(n) == 1 else "an item from that list") if n else "needs something the scan lost"
    if any(find(m["items"], x) >= 0 for x in o["lacks"]):
        return "only without another weapon"
    if o["kind"] == "swap":
        if not choice and any(c.get("drop") for c in o["choices"]):
            return "" if any(not cannot(o, m, names, c) for c in o["choices"]) else "no longer has what is exchanged"
        for n in (choice or {}).get("drop") or o["drop"]:
            if find(m["items"], n) < 0:
                return "doesn't have: " + n
    return ""


def give(o, c, m):
    if o["kind"] == "swap":
        lost = c.get("drop") or o["drop"]
        for d in dict.fromkeys(lost):
            many = not o["singly"] and (plural(d) or lost.count(d) > 1)
            while True:
                i = find(m["items"], d)
                if i < 0:
                    break
                m["items"].pop(i)
                if not many:
                    break
    m["items"] += c["add"]
    m["took"][o["id"]] = m["took"].get(o["id"], 0) + (c.get("weight", 1) if o["cap"] else 1)


def allowed(o, models, names):
    """How many models of the unit may take this option in all (before looking at what they carry)."""
    can = sum(1 for m in models if who_ok(o["who"], names[m["t"]], names))
    if o["cap"]:
        return o["cap"]
    if o["per"]:
        return min(can, len(models) // o["per"] * max(1, o["limit"]))
    n = min(can, o["limit"]) if o["limit"] else can
    if o["singly"]:
        return n if o["once"] else n * 4
    return n * len(o["choices"]) if o["many"] else n


def apply(opts, picks, u, counts, skip=None, split=lambda x: [x]):
    """-> (models, picks that were legal, complaints, cost)"""
    names = [t["name"] for t in u["types"]]
    models = []
    for ti, n in enumerate(counts):
        items = []
        for g in u["gear"]:
            if g["name"].lower() != "none" and (not g["who"] or any(who_ok(w, names[ti], names) for w in g["who"])):
                nm = re.sub(r"^(?:One|Two|Three|Four)\s+(?!pair)", "", g["name"], flags=re.I)
                items += split(nm) * g["count"]
        models += [{"t": ti, "items": list(items), "took": {}} for _ in range(n)]
    byid = {o["id"]: o for o in opts}
    todo = [[p[0], int(p[1]), int(p[2])] for p in picks if p[0] in byid and p[0] != skip and 0 <= int(p[1]) < len(byid[p[0]]["choices"]) and int(p[2]) > 0]
    todo.sort(key=lambda p: [o["id"] for o in opts].index(p[0]))
    used, done, cost = collections.Counter(), [], 0
    moved = True
    while moved and any(p[2] for p in todo):
        moved = False
        for p in todo:
            o = byid[p[0]]
            c, top = o["choices"][p[1]], allowed(o, models, names)
            while p[2] and used[p[0]] + (c.get("weight", 1) if o["cap"] else 1) <= top:
                free = [m for m in models if not cannot(o, m, names, c)]
                if o["many"] and not o["cap"]:
                    free = [m for m in free if all(find(m["items"], a) < 0 for a in c["add"])]
                if not free or o["all"] and len(free) < sum(1 for m in models if who_ok(o["who"], names[m["t"]], names)):
                    break
                for m in (free if o["all"] else [min(free, key=lambda m: len(m["took"]))]):
                    give(o, c, m)
                    used[p[0]] += c.get("weight", 1) if o["cap"] else 1
                    cost += 0 if o["all"] and o["flat"] and not c.get("each") else c["cost"]
                cost += c["cost"] if o["all"] and o["flat"] and not c.get("each") else 0
                p[2] = 0 if o["all"] else p[2] - 1
                d = next((d for d in done if d[:2] == p[:2]), None)
                if not d:
                    d = [p[0], p[1], 0]
                    done.append(d)
                d[2] += 1 if not o["all"] else len(free)
                moved = True
    bad = []
    for p in todo:
        if p[2]:
            o = byid[p[0]]
            why = "the unit's limit is reached" if used[p[0]] >= allowed(o, models, names) else next((w for w in (cannot(o, m, names, o["choices"][p[1]]) for m in models if who_ok(o["who"], names[m["t"]], names)) if w), "nobody can take it")
            bad.append("%s: %s" % (o["choices"][p[1]]["label"], why))
    return models, done, bad, cost


def types_of(u):
    """Fills in the model counts and what may be added. A type with no printed count is a variant (jump pack, other armour)."""
    ty = u["types"]
    lo = [t["n"] for t in ty]
    if not sum(lo):
        lo = [1] + [0] * (len(ty) - 1)
    hi, names = list(lo), [t["name"] for t in ty]
    for e in u["extra"]:
        for i, n in enumerate(names):
            if who_ok(e["type"], n, names):
                hi[i] += e["max"]
                break
    total = sum(hi)
    if any(not t["n"] for t in ty):
        hi = [total if not t["n"] or len(ty) > 1 else h for t, h in zip(ty, hi)]
        lo = [0 if len(ty) > 1 else x for x in lo]
        for o in u["options"]:
            for i, n in enumerate(names):
                if o.get("kind") == "promote" and stem(o["to"]) == stem(n):
                    hi[i] = 1
    start = [t["n"] for t in ty] if sum(t["n"] for t in ty) else [1] + [0] * (len(ty) - 1)
    return start, lo, hi, total


def unit_rules(u):
    """Special rules for each type: the page prints a type's name above the rules that are only its own."""
    names = [t["name"] for t in u["types"]]
    out, cur = {n: [] for n in names}, None
    for r in u["rules"]:
        r = re.sub(r"^([A-Za-z ]+?) (\d\+?\))", r"\1 (\2", tidy(r))         # a bracket the scan lost: "Shrouded 6+)"
        nxt = None
        for n in sorted(names, key=len, reverse=True):
            if len(names) > 1 and re.search(r"(?:^|\s)%ss?$" % re.escape(n), r, re.I):
                nxt, r = n, re.sub(r"\s*%ss?$" % re.escape(n), "", r, flags=re.I)
                break
        for n in names if cur is None else [cur]:
            if r and r.lower() != "none":
                out[n].append(r[:60])
        cur = nxt or cur
    return out


def unit_types(u):
    names, out = [t["name"] for t in u["types"]], {}
    for n in names:
        l = next((x.split(":", 1)[1] for x in u["type_line"] if ":" in x and stem(x.split(":", 1)[0]) == stem(n)), None) or (u["type_line"][0].split(":")[-1] if u["type_line"] else "")
        out[n] = tidy(l)[:60]
    return out


def loadout(cat, bid, u, build):
    """The unit card: counts, options with how many may still be taken, what each model ends up with, and the points."""
    build = build if isinstance(build, dict) else {}
    start, lo, hi, total = types_of(u)
    want = build.get("counts") if isinstance(build.get("counts"), list) and len(build["counts"]) == len(start) else start
    try:
        counts = [max(l, min(h, int(x))) for x, l, h in zip(want, lo, hi)]
        picks = [[str(p[0]), int(p[1]), max(0, min(100, int(p[2])))] for p in (build.get("picks") or [])[:200]]
    except (TypeError, ValueError, IndexError):
        raise Bad("Those picks could not be read")
    notes = []
    while sum(counts) > total:                      # variants replace the printed model, they do not add to it
        counts[max((i for i in range(len(counts)) if counts[i]), key=lambda i: (want[i] == start[i], counts[i]))] -= 1
    if not sum(counts):
        counts = list(start)
    opts = expand(u, cat, bid)
    if "picks" not in build:                        # what the unit must have, so it starts out complete
        picks = [[o["id"], 0, 2 if o["cap"] else 1] for o in opts if o["must"]]
    split = lambda x: cat.split(x, bid, u["page"])
    models, done, bad, cost = apply(opts, picks, u, counts, split=split)
    names = [t["name"] for t in u["types"]]
    over = build.get("stats") if isinstance(build.get("stats"), dict) else {}
    show = []
    for o in opts:
        others, _, _, _ = apply(opts, done, u, counts, skip=o["id"], split=split)
        top = allowed(o, others, names)
        mine = [[d[1], d[2]] for d in done if d[0] == o["id"]]
        whys = [cannot(o, m, names) for m in others]
        free = sum(1 for w in whys if not w)
        if o["singly"]:
            free = max([sum(1 for x in m["items"] if key(x) == key(o["drop"][0])) for m in others] or [0])
        n = min(top, free if not (o["many"] or o["cap"]) else top if free else 0)
        if o["all"] and free < sum(1 for m in others if who_ok(o["who"], names[m["t"]], names)):
            n = 0
        why = ""
        if n <= 0:
            why = next((w for w in whys if w and not w.startswith("only for")), "") or next((w for w in whys if w), "") or ("one for every %d models" % o["per"] if o["per"] else "not possible now")
        ch = [{"label": c["label"], "cost": c["cost"], "w": c.get("weight", 1), "off": bool(c["only"]) and not any(who_ok(c["only"], x, names) for x in names)} for c in o["choices"]]
        show.append({"id": o["id"], "text": o["text"].split("\n")[0], "drop": o["drop"], "max": n, "why": why, "picks": mine, "choices": ch, "all": o["all"], "cap": o["cap"]})
    ur, ut = unit_rules(u), unit_types(u)
    types = []
    for i, t in enumerate(u["types"]):
        st = dict(t["stats"])
        lost = [f for f in (NEEDV if u["vehicle"] else NEED) if f not in st]
        for f, v in (over.get(str(i)) or {}).items():
            if f in lost and re.fullmatch(r"\d{1,2}\+?", str(v).strip()):
                st[f] = str(v).strip()
        types.append({"name": nice(t["name"]), "n": counts[i], "min": lo[i], "max": hi[i], "stats": st, "lost": lost, "type": ut[t["name"]], "rules": ur[t["name"]]})
    groups = collections.OrderedDict()
    for m in models:
        groups.setdefault((m["t"], tuple(sorted(m["items"], key=str.lower))), []).append(m)
    gs = []
    for (t, items), ms in groups.items():
        c = collections.Counter(nice(x) for x in items)
        gs.append({"t": t, "n": len(ms), "type": nice(names[t]), "items": ["%s%s" % (x, " x%d" % k if k > 1 else "") for x, k in c.items()], "raw": list(items)})
    base = u["points"] + sum(e["points"] * max(0, sum(counts) - sum(start)) for e in u["extra"][:1])
    for o in u["options"]:
        if o["ok"] and o["kind"] == "promote":
            i = next((i for i, x in enumerate(names) if stem(x) == stem(o["to"])), -1)
            if i >= 0 and not u["types"][i]["n"]:
                cost += o["cost"] * counts[i]
    notes += ["Still to pick: " + o["text"].split("\n")[0] for o in opts if o["must"] and not any(d[0] == o["id"] for d in done)]
    left = [o["text"] for o in u["options"] if not o["ok"] and len(re.findall(r"[a-z]{3}", o["text"])) > 6 and "Access Points" not in o["text"]]
    if any(not t["n"] for t in u["types"]) and len(u["types"]) > 1:
        notes.append("This page has more than one kind of model without a printed count each. Set how many of each you have; the points for swapping one kind for another are not added.")
    return {"title": heading(u["title"]), "page": u["page"], "printed": cat.printed(bid, u["page"]), "bid": bid, "vehicle": u["vehicle"], "points": base + cost, "types": types,
            "options": show, "groups": gs, "bad": bad, "notes": notes, "left_out": left, "build": {"counts": counts, "picks": done, "stats": over}, "extra": u["extra"],
            "buy": [c["label"] for o in opts for c in o["choices"]]}


# ================================================================ part 2: the dice
RULE = re.compile(r"(breaching|rending|critical hit|shred|poisoned|heavy|ordnance|impact|deflagrate|reaping blow|limited|blast|template|armour-?\s?bane|armour-?breaker|melta|"
                  r"overload|pistol|detonation|combi|shot selector|barrage|skyfi\.?re|rapid tracking|precision|panic|pinning|suppressive|stun|shock|phage|force|duellist's edge|"
                  r"aflame|power hungry|conduit|macro-auspex|shield-breaker|thunderstrike)\b\s*(?:\(?([^(),]*?)(?:\)|(?=\s+[A-Z][a-z]{3})|$|,))?", re.I)
SILENT = {"barrage", "skyfire", "rapid tracking", "combi", "pistol"}
DONE = {"breaching", "rending", "critical hit", "shred", "poisoned", "heavy", "ordnance", "impact", "deflagrate", "reaping blow", "limited", "blast", "template", "armourbane",
        "armour-breaker", "melta", "overload", "detonation", "shot selector", "shock"}
CHARS = {"IM", "AM", "SM", "RS", "FP", "AP", "D", "R", "A", "S", "I"}


def mount(name):
    """Where a vehicle carries a weapon -> (kind, the arcs it is printed with), or None"""
    m = re.match(r"\W*(Hull|Dorsal|Sponson|Turret|Pintle|Centreline|Co-?axial)\s*(?:\(([^)]*)\))?\s*Mounted", tidy(name), re.I)
    if not m:
        return None
    kind = m[1].lower().replace("-", "")
    if kind == "coaxial":
        return kind, m[2] or ""
    arcs = {x for x in ("Front", "Rear", "Left", "Right") if x.lower() in (m[2] or "").lower()}
    return kind, arcs | {"Left", "Right"} if "side" in (m[2] or "").lower() else arcs


def bears(w, arc):
    """How many copies of a weapon can fire at a target in these arcs. arc is None when nobody looks at facings (the simulator)."""
    n = w["count"]
    if arc is None or not w.get("mount"):
        return n
    kind, own = w["mount"]
    if kind == "sponson":
        return n if own & arc else 0 if own else (n + 1) // 2 * ("L" in arc) + n // 2 * ("R" in arc)
    if kind == "centreline":
        return n if "Centre" in arc else 0
    if kind == "dorsal" and "Near" in arc:
        return 0
    return n if kind in ("turret", "pintle") or not own or own & arc else 0


def weapon_rules(special):
    out = {}
    text = ", ".join(special)
    for m in RULE.finditer(text):
        k = m[1].lower().replace("fi.re", "fire").replace("armour bane", "armourbane").replace("armour-bane", "armourbane").replace("armourbreaker", "armour-breaker").replace("armour breaker", "armour-breaker")
        v = (m[2] or "").strip()
        if k in ("heavy", "ordnance", "impact"):
            out[k] = [x.replace("lM", "IM") for x in v.split() if x.replace("lM", "IM") in CHARS]
        elif k == "blast":
            n = re.search(r"\d+|S", v)
            out[k] = int(n[0].replace("S", "5")) if n else 3
        elif k == "template":
            out[k] = 2 if "hell" in v.lower() else 1
        elif k == "force":      # the Characteristic that a Willpower Check doubles
            out[k] = {"strength": "S", "firepower": "FP", "attacks": "A", "damage": "D"}.get(v.lower(), v.upper() if v.upper() in ("D", "S", "A", "AP", "FP") else "D")
        elif k == "phage":
            out[k] = [x for x in re.findall(r"WS|BS|[MSTIA]", v)] or ["T"]
        elif k == "shock":      # the statuses it causes, by their number on the Vehicle Damage Table
            out[k] = {i for i, x in enumerate(("stun", "pin", "suppress")) if x in v.lower()} or {0}
        else:
            n = re.search(r"\d+|S", v)
            out[k] = int(n[0].replace("S", "5")) if n else 0
    if re.search(r"\bMdta\b", text):
        out["melta"] = int(re.search(r"Mdta \((\d+)", text)[1])
    for k, v in (("breaching", 6), ("rending", 6), ("critical hit", 6), ("shred", 6), ("poisoned", 6), ("melta", 6), ("armour-breaker", 6)):
        if k in out and not out[k]:
            out[k] = v
    return out


def to_int(v, dflt=0):
    m = re.search(r"-?\d+", str(v))
    return int(m[0]) if m else dflt


def profile(p, cat=None):
    """One printed profile in numbers."""
    r = weapon_rules(p["special"])
    q = {"fx": effects_of(p["special"], cat) if cat else [], "label": re.sub(r"[^\w)]+$", "", p["profile"]) + ('"' if re.search(r"\d-\d+$|^\d+$", p["profile"]) else ""), "kind": p["kind"], "look": weapon_look(p, r), "rules": r, "assault": any(re.match(r"assault", t, re.I) for t in p["traits"]), "combi": p.get("combi", 0),
         "AP": 99 if p["AP"] in ("-", "") else abs(to_int(p["AP"], 99)), "D": max(1, to_int(p["D"], 1))}
    if p["kind"] == "ranged":
        rg = p["R"]
        if not rg and "template" in r:
            rg = "Template"
        q["lo"] = to_int(rg.split("-")[0]) if re.fullmatch(r"\d+-\d+", rg) else 0
        q["R"] = 8 if rg == "Template" else to_int(rg.split("-")[-1])
        if rg == "Template":
            r.setdefault("template", 1)
        m = re.fullmatch(r"(\d?)D([36])", str(p["FP"]).strip(), re.I)
        if m:           # rolled for each weapon when it fires; the average decides which weapon is worth using
            q["roll"] = (int(m[1] or 1), int(m[2]))
        q["FP"], q["S"] = q["roll"][0] * (q["roll"][1] + 1) // 2 if m else max(1, to_int(p["FP"], 1)), to_int(p["RS"])
        return q if q["R"] and q["S"] else None
    q["IM"], q["AM"], q["SM"] = p["IM"], p["AM"], p["SM"]
    return q


BASIC = {"name": "Fists and feet", "melee": [{"fx": [], "label": "", "kind": "melee", "rules": {}, "assault": False, "combi": 0, "AP": 99, "D": 1, "IM": "I", "AM": "A", "SM": "S"}], "ranged": [], "pistol": False}
QUIET = re.compile(r"line|vanguard|support unit|bulky|deep strike|infiltrate|outflank|move through cover|officer of the line|slow and purposeful|light transport|assault vehicle|expendable|none|"
                   r"heedless|implacable advance|firestorm|firing protocols|feel no pain|eternal warrior|shrouded|fury of the legion|impact\b|explodes|orbital assault|impact reactive|battlesmith|auto[- ]?repair|reaping|(?:the )?dreams of the death wolf", re.I)
UNIT_DONE = {"bulky", "feel no pain", "eternal warrior", "shrouded", "firing protocols", "fury of the legion", "implacable advance", "firestorm", "impact", "reaping blow", "the dreams of the death wolf"}


def simulated(rid, kinds):
    """What the dice do with a rule: "yes", "quiet" (left out on purpose: it hardly touches a fight between two units) or "no"."""
    k = rid.replace("armour breaker", "armour-breaker")
    if "weapon" in kinds and k in DONE or "unit" in kinds and k in UNIT_DONE:
        return "yes"
    if "weapon" in kinds and k in SILENT | {"combi", "pistol"}:
        return "yes" if k in ("combi", "pistol") else "quiet"
    return "quiet" if "unit" in kinds and QUIET.match(k) else "no" if {"unit", "weapon"} & set(kinds) else ""


def mended(x):
    """What scans do to a capital I: "lncandor", "lnfantry". Ids stay as they are."""
    if isinstance(x, str):
        x = re.sub(r"^Lord'?s ?bane\b.{0,40}$", "Lordsbane", x, flags=re.I)          # with the start of its own story behind it
        return re.sub(r"(?<![A-Za-z])l(?=[nm][a-z]{2})", "I", x)
    if isinstance(x, list):
        return [mended(y) for y in x]
    return {k: v if k == "id" else mended(v) for k, v in x.items()} if isinstance(x, dict) else x


def from_reference(ref):
    """The reference file (reference.py) -> what the loadout and the dice work with."""
    books = {b["id"]: dict(b, units=mended(b["units"]), weapons=mended(b["weapons"])) for b in ref["books"]}
    for b in books.values():
        for w in b["weapons"]:          # two rules run together where the scan lost a bracket: "Breaching (5+ Overload (1)"
            w["special"] = [y for r in w.get("special") or () for y in re.sub(r"\((\w\+) (?=[A-Z])", r"(\1)\n", r).split("\n")]
    return Catalogue(books, {x["id"]: x["effects"] for x in ref["rules"] if x.get("effects")}, ref.get("extras"))


def rule_key(t):
    t = re.sub(r"^l(?=[mn][a-z])", "I", tidy(t))
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\s*\(.*$|\s+\d\+?\)?$", "", t).lower().replace("'", "")).strip()


def effects_of(rules, cat):
    """The player's own effects for the rules named here -> [(when, stat, set or add, amount)]"""
    out = []
    for r in rules if cat.effects else ():
        for e in cat.effects.get(rule_key(r), ()):
            v = e["by"][1:]
            v = to_int(re.sub(r"^[^(]*", "", r), 1) if v == "X" else int(v)
            out.append((e["when"], e["stat"], e["by"][0] == "=", -v if e["by"][0] == "-" else v))
    return out


def better(v, by):
    """AP or a save improved by so many steps: 6 is the weakest, 2 the best."""
    v = 7 if v > 6 else v
    v -= by
    return 99 if v > 6 else max(2, v)


BODY = {"M": "M", "T": "T", "W": "W", "Sv": "Sv", "INV": "inv", "FNP": "fnp"}


def body(g, fx):
    for _, stat, put, v in fx:
        for k in ("inv_s", "inv_m") if stat == "INV" else (BODY[stat],):
            if stat in ("INV", "FNP"):
                g[k] = min(g[k], v)
            elif stat == "Sv":
                g[k] = v if put else min(7, better(g[k], v))
            else:
                g[k] = max(1, v if put else g[k] + v)


def fighter(cat, card):
    """The loadout card -> what the dice need. Collects what is not simulated."""
    skipped, groups, unsure = set(), [], set()
    for g in card["groups"]:
        t = card["types"][g["t"]]
        st = t["stats"]
        lost = [f for f in t["lost"] if f not in st]
        if lost:
            raise Bad("%s: the scan of page %d lost %s for %s. Fill it in on the unit card." % (card["title"], card["printed"], ", ".join({"SAV": "Sv", "Sd": "Side"}.get(f, f) for f in lost), t["name"]))
        veh = card["vehicle"]
        kind = t["type"].lower()
        rules = {}
        for r in t["rules"]:
            m = re.match(r"([A-Za-z' -]+?)\s*(?:\(([^)]*)\)?)?$", r)
            if m:
                rules[m[1].strip().lower().replace("lmplacable", "implacable")] = m[2] or ""
            if not QUIET.match(r.replace("lm", "Im", 1) if r.startswith("lm") else r):
                if rule_key(r) not in cat.effects:
                    skipped.add(re.sub(r"\s*\(.*", "", r)[:40])
        weapons, extra = collections.OrderedDict(), set()
        inv_s = inv_m = to_int(st.get("INV"), 7)
        for name in g["raw"]:
            low = name.lower()
            for sh, a, b in cat.extras.get("shields", ()):
                if sh in low:
                    inv_s, inv_m = min(inv_s, a), min(inv_m, b)
            k = mkey(name)
            if k in weapons:
                weapons[k]["count"] += 1
                continue
            alts = []
            for rows in cat.weapon(name, card["bid"], card["page"]):
                # special shells are printed with the gun but have to be bought first
                locked = lambda l: l and find(g["raw"], l) < 0 and (bool(difflib.get_close_matches(key(l), [key(b) for b in card["buy"]], 1, .88)) or any(l.lower() in x.lower() for x in card["left_out"]))
                ps = [x for x in (profile(r, cat) for r in rows if not locked(re.sub(r"\W+$", "", r["profile"]))) if x]
                for p in ps:
                    for r in p["rules"]:
                        if r not in DONE and r not in SILENT and rule_key(r) not in cat.effects:
                            skipped.add(r.capitalize())
                for p in rows:
                    if p["unsure"]:
                        unsure.add("%s (%s)" % (p["name"], ", ".join(p["unsure"])))
                rs, ms = [p for p in ps if p["kind"] == "ranged"], [p for p in ps if p["kind"] == "melee"]
                if rs or ms:
                    alts.append({"name": nice(rows[0]["name"]) if len(cat.weapon(name, card["bid"], card["page"])) > 1 else nice(MOUNT.sub("", tidy(name))), "ranged": rs, "melee": ms, "pistol": any("pistol" in p["rules"] for p in rs)})
            if alts:
                weapons[k] = {"alts": alts, "count": 1, "mount": mount(name) if veh else None}
            elif "ymira class stasis bomb" in low:
                extra.add("stasis")
            elif not KNOWN.search(name):
                skipped.add("%s (no numbers found for it)" % nice(name)[:40])
            for sh, a in (("flare shield", "flare"), ("ion shield", "ion"), ("ionic flare shield", "ion")):
                if sh in low:
                    extra.add(a)
            if "ion gauntlet shield" in low:
                inv_m = min(inv_m, 5)
        for w in weapons.values():
            if w["mount"] and w["mount"][0] == "coaxial":       # fires where the weapon it is linked to fires
                k = next((x for x in g["raw"] if key(MOUNT.sub("", tidy(x))) == key(w["mount"][1])), None)
                w["mount"] = mount(k) if k else None
        num = lambda f, d=0: to_int(st.get(f), d)
        walker, knight = "walker" in kind, veh and "knight" in kind
        groups.append({"n": g["n"], "name": t["name"], "veh": veh, "fights": not veh or knight, "tough": "super-heavy" in kind, "flare": "flare" in extra, "ion": "ion" in extra, "hard": walker or "automata" in kind, "kind_": kind,
                       "M": num("M"), "WS": num("WS", 1), "BS": num("BS"), "S": num("S"), "T": num("T"), "W": num("HP" if veh else "W", 1), "I": num("I", 1), "A": num("A"),
                       "Sv": num("SAV", 7) or 7, "inv_s": inv_s, "inv_m": inv_m, "F": num("F"), "Sd": num("Sd"), "R": num("R"),
                       "bulk": to_int(rules.get("bulky"), 1), "fp": max(1, to_int(rules.get("firing protocols"), 1)), "all": veh or walker,
                       "fnp": to_int(rules["feel no pain"], 7) if "feel no pain" in rules else 7, "shroud": to_int(rules["shrouded"], 7) if "shrouded" in rules else 7,
                       "ew": to_int(rules["eternal warrior"], 1) if "eternal warrior" in rules else 0, "implacable": "implacable advance" in rules, "firestorm": "firestorm" in rules,
                       "fury": "fury of the legion" in rules, "dreams": cat.extras.get("death_strike") if any("dreams of the death wolf" in r for r in rules) else None, "stasis": "stasis" in extra, "impact": [x for x in rules.get("impact", "").replace("lM", "IM").split() if x in CHARS],
                       "reap": to_int(rules["reaping blow"], 1) if "reaping blow" in rules else 0, "weapons": list(weapons.values())})
        fx = effects_of(t["rules"], cat)
        body(groups[-1], [f for f in fx if f[0] == "always" and f[1] in BODY])
        groups[-1]["fx"] = [f for f in fx if f[1] not in BODY]
    big = sorted(range(len(groups)), key=lambda i: (len(groups) > 1 and bool(re.search(r"sergeant|champion|master|prime|centurion|praetor", groups[i]["name"], re.I)), -groups[i]["n"]))
    return {"name": card["title"], "groups": [groups[i] for i in big], "models": sum(g["n"] for g in groups), "points": card["points"], "skipped": skipped, "unsure": unsure, "plan": "charge"}


class Side:
    """One unit in one battle. The first groups die first, so ordinary models go before specialists and leaders."""
    __slots__ = ("u", "n", "hurt", "status", "used", "die", "glances", "shock", "scars", "at", "parked")

    def __init__(self, u):
        self.u, self.n, self.hurt, self.status, self.used, self.die = u, [g["n"] for g in u["groups"]], 0, set(), {}, u.get("die", d6)
        self.glances, self.shock = [], set()
        self.at, self.parked = None, 0      # the group that is hit out of turn (Precision, or a wounded model), and the wounds of the one whose turn it was
        self.scars = {}         # wounds of a model that fights apart from its unit, for when its turn comes: {group: wounds}

    def alive(self):
        return sum(self.n)

    def front(self):
        if self.at is not None and self.n[self.at]:
            return self.at
        if self.scars and not self.hurt:        # a model that already lost Wounds comes first, unless it is a Commander
            for i in self.scars:
                if self.n[i] and not self.u["groups"][i].get("cmd"):
                    self.look_at(i)
                    return i
        for i, n in enumerate(self.n):
            if n:
                if self.scars and i in self.scars:
                    self.hurt = self.scars.pop(i)
                return i
        return -1

    def look_at(self, i):
        """The next wounds go to a model of this group."""
        if i != self.front_():
            self.at, self.parked, self.hurt = i, self.hurt, self.scars.pop(i, 0)

    def front_(self):
        return next((i for i, n in enumerate(self.n) if n), -1) if self.at is None else self.at

    def release(self):
        """Back to the owner's order."""
        if self.at is not None:
            if self.hurt and self.n[self.at]:
                self.scars[self.at] = self.hurt
            self.at, self.hurt, self.parked = None, self.parked, 0

    def most(self, f):
        """The value most of the unit has; the higher one on a tie."""
        c = {}
        for g, n in zip(self.u["groups"], self.n):
            if n:
                c[g[f]] = c.get(g[f], 0) + n
        return max(c, key=lambda v: (c[v], v)) if c else 0

    def bulk(self):
        return sum(g["bulk"] * n for g, n in zip(self.u["groups"], self.n))

    def slot(self, i):
        """The number of the model that is hit next; only a board knows it."""
        return None

    def lose(self, dmg):
        i = self.front()
        if i < 0:
            return 0
        g = self.u["groups"][i]
        done = min(dmg, g["W"] - self.hurt)
        self.hurt += done
        if self.hurt >= g["W"]:
            self.n[i] -= 1
            self.hurt = 0
            if self.at is not None:
                self.at, self.hurt, self.parked = None, self.parked, 0
        return done


RANGED_NEED = {1: 6, 2: 5, 3: 4, 4: 3, 5: 2, 6: 2, 7: 2, 8: 2, 9: 2}
RANGED_CRIT = {6: 6, 7: 5, 8: 4, 9: 3}
SNAP = {10: 2, 9: 3, 8: 3, 7: 4, 6: 4, 5: 5, 4: 5, 3: 6, 2: 6}
MELEE = [None, "4666666666", "2456666666", "2345566666", "2234555666", "2233455556", "2223345555", "2223334555", "2222333455", "2222333345", "2222233334"]


def hit_need(bs, snap):
    """(needed, critical from); 0 needed = automatic, 7 = cannot"""
    if bs <= 0:
        return 7, 7
    if snap:
        return SNAP.get(min(bs, 10), 7), 7
    return (0, 7) if bs >= 10 else (RANGED_NEED[bs], RANGED_CRIT.get(bs, 7))


def melee_need(ws, foe):
    return int(MELEE[max(1, min(10, ws))][max(1, min(10, foe)) - 1])


def wound_need(s, t):
    d = t - s
    return 7 if d >= 4 else 6 if d >= 2 else max(2, 4 + d)


def marker(kind, size, n, ctx):
    """How many models of n are under a template or blast marker. The player says how many a small one catches."""
    if ctx.get("mark"):             # on a board the models themselves are counted
        return max(1, min(n, ctx["mark"](kind, size)))
    c = ctx["clump"]
    if kind == "template":
        c = c * 2 if size > 1 else c
    else:
        c = c if size <= 3 else round(c * 2) if size <= 5 else c * 3
    return max(1, min(n, c))


def ready(p, g, ctx, melee, name=""):
    """A profile with the bonuses that apply right now: stationary, charging, outnumbered, and the player's own effects."""
    q = ready_plain(p, g, ctx, melee, name)
    fx = g["fx"] + p["fx"]
    if fx:
        q.update(WS=g["WS"], BS=g["BS"])
        for when, stat, put, v in fx:
            if when == "always" or when == "melee" and melee or when == "shoot" and not melee or when == "charge" and melee and ctx["charged"] or when == "still" and not melee and ctx["still"]:
                k = "n" if stat == "A" else stat
                if k == "AP":
                    q[k] = v if put else better(q[k], v)
                elif k in q:
                    q[k] = max(1, min(10 if k in ("WS", "BS") else 99, v if put else q[k] + v))
    return q


def weapon_look(p, rules):
    """How a weapon looks on the Battlefield, from its printed traits: flame, laser or tracer; fist, power or blade."""
    t = " ".join(p["traits"]).lower()
    if p["kind"] == "ranged":
        return "flame" if "template" in rules or re.search(r"flame|phosphex", t) else "laser" if re.search(r"\blas\b|volkite|plasma|melta|conversion|disintegrator|particle|graviton|\barc\b", t) else "tracer"
    if re.search(r"thunder|power fist|chainfist", p["name"], re.I):
        return "fist"
    return "power" if re.search(r"\bpower\b|psychic", t) else "blade"


def ready_plain(p, g, ctx, melee, name=""):
    r = p["rules"]
    if g.get("rend") and not melee and "blast" not in r:       # Fated Shots
        r = dict(r, rending=min(r.get("rending", 7), g["rend"]))
    sharp = min(g.get("prec") or 7, (g.get("prec_m") or 7) if melee else 7, (g.get("song") or 7) if melee and "achea" in name.lower() else 7)
    if sharp < 7:
        r = dict(r, precision=min(r.get("precision") or 7, sharp))
    q = ready_basic(p, g, ctx, melee, name, r)
    if "force" in r and g.get("forced"):
        k = {"FP": "n", "A": "n"}.get(r["force"], r["force"])
        q[k] = 2 if k == "AP" else q[k] * 2
    return q


def ready_basic(p, g, ctx, melee, name, r):
    q = {"D": p["D"], "AP": p["AP"], "rules": r, "p": p}
    if not melee:
        fp, s = p["FP"], p["S"]
        heavy = list(r.get("heavy", ()))
        if g["fury"] and re.search(r"\bbolter$", name, re.I) and not re.search(r"combi|heavy|twin", name, re.I):
            heavy.append("FP")
        if ctx["still"]:
            for x in heavy:
                if x == "FP": fp += 1
                elif x == "RS": s += 1
                elif x == "D": q["D"] += 1
                elif x == "AP": q["AP"] = 6 if q["AP"] == 99 else max(1, q["AP"] - 1)
            for x in r.get("ordnance", ()):
                if x == "FP": fp *= 2
                elif x == "RS": s *= 2
                elif x == "D": q["D"] *= 2
                elif x == "AP": q["AP"] = 2
        q["n"], q["S"] = fp, s
        return q
    imp = (list(r.get("impact", ())) + g["impact"]) if ctx["charged"] else []
    bump = lambda k: 1 if any(x in imp for x in k) else 0
    mod = lambda v, base: base if v in ("A", "S", "I") else base * int(v[1:]) if v[0] == "x" else base + int(v) if v[0] in "+-" else int(v)
    q["n"] = max(1, mod(p["AM"], g["A"]) + bump(("A", "AM")) + (max(g["reap"], r.get("reaping blow", 0)) if ctx["outnumbered"] else 0))
    q["S"] = max(1, mod(p["SM"], g["S"]) + bump(("S", "SM")))
    q["I"] = max(1, mod(p["IM"], g["I"]) + bump(("I", "IM")))
    if bump(("AP",)):
        q["AP"] = 6 if q["AP"] == 99 else max(1, q["AP"] - 1)
    q["D"] += bump(("D",))
    return q


def can_use(p, foe, ctx, melee):
    veh = foe.u["groups"][max(0, foe.front())]["veh"]
    if "detonation" in p["rules"] and not veh:
        return False
    if melee:
        return True
    if ctx.get("blind") and "barrage" not in p["rules"]:         # out of sight: only weapons with Barrage
        return False
    return p["lo"] <= ctx["dist"] <= p["R"] and (not ctx["volley"] or p["assault"] or ctx["g"]["implacable"] and "heavy" not in p["rules"] and "ordnance" not in p["rules"])


def armour_save(f, ctx, melee):
    """The Invulnerable Save of a vehicle. An ion shield is 5+ in front and 6+ elsewhere; ctx["ion"] is what rotating it changed."""
    if melee:
        return f["inv_m"]
    if not f["ion"] or ctx.get("burst"):        # an explosion is no Shooting Attack
        return f["inv_s"]
    v = (5 if ctx["face"] == "F" else 6) - (ctx.get("ion", 0) if ctx["face"] == "F" else 0)
    return min(f["inv_s"], v if v <= 6 else 7)


def value(q, g, foe, ctx, melee):
    """Average models' worth of damage by one model with this profile; used only to choose the weapon."""
    r, i = q["rules"], foe.front()
    f = foe.u["groups"][i]
    crit = min(r.get("critical hit", 7), 7)
    if melee:
        need = melee_need(q.get("WS", g["WS"]), 1 if not f["fights"] else foe.most("WS"))
    else:
        need, c2 = hit_need(q.get("BS", g["BS"]), ctx["snap"])
        crit = min(crit, c2)
    if "template" in r:
        need, crit = 0, 7
    ph = 1 if need == 0 else max(0, 7 - need) / 6
    pc = max(0, 7 - max(crit, need)) / 6
    pr = max(0, 7 - max(r.get("rending", 7), need)) / 6
    if ctx.get("blind") and "blast" in r:       # no Hit Test: one marker in three stays put, the others mostly drift off
        ph, pc, pr = .45, 0, 0
    n = q["n"]
    if "blast" in r:
        n *= marker("blast", r["blast"], foe.alive(), ctx)
    elif "template" in r:
        n *= marker("template", r["template"], foe.alive(), ctx)
    if f["veh"]:
        av = f["R"] if melee else f[ctx["face"]]
        pen = max(0, min(6, 6 - (av - q["S"]))) / 6
        gl = 1 / 6 if 1 <= av - q["S"] <= 6 else 0
        close = "melta" in r and ctx["dist"] <= r["melta"]
        if ("armourbane" in r or close) and not f["flare"]:
            pen, gl = min(1, pen + gl), 0
        inv = armour_save(f, ctx, melee)
        return n * ph * (pen * min(f["W"], q["D"] * (2 if close else 1)) + gl * .3) / f["W"] * ((inv - 1) / 6 if inv < 7 else 1)
    wn = wound_need(q["S"], foe.most("T"))
    if "poisoned" in r:
        wn = min(wn, 6 if f["hard"] else r["poisoned"])
    auto = max(pc, pr)
    pw = max(0, 7 - wn) / 6
    inv = f["inv_m" if melee else "inv_s"]
    fail = lambda ap: min((f["Sv"] - 1) / 6 if ap > f["Sv"] else 1, (inv - 1) / 6 if inv < 7 else 1)
    b = r.get("breaching", 5 if "shot selector" in r else 7)
    pb = max(0, 7 - max(b, wn)) / 6
    dm = lambda d: min(f["W"], max(1, d - f["ew"]) if f["ew"] else d) / f["W"]
    out = n * ((ph - auto) * ((pw - pb) * fail(q["AP"]) + pb * fail(min(2, q["AP"]))) * dm(q["D"] + (.3 if "shred" in r else 0)) + auto * fail(min(2, q["AP"]) if b <= 6 else q["AP"]) * dm(q["D"] + (1 if pc else 0)))
    if "overload" in r and not melee and not g["veh"]:
        own = (g["Sv"] - 1) / 6 if q["AP"] > g["Sv"] else 1
        out -= q["n"] * r["overload"] / 6 * max(0, 7 - wound_need(q["S"], g["T"])) / 6 * min(own, (g["inv_s"] - 1) / 6 if g["inv_s"] < 7 else 1) * min(g["W"], q["D"]) / g["W"]
    return out


def best(profiles, g, gi, foe, ctx, melee, side, w):
    """The best usable profile, or both halves of a combi-weapon. -> (value, [(ready profile, label)])"""
    c = []
    for p in profiles:
        if not can_use(p, foe, ctx, melee) or "limited" in p["rules"] and side.used.get((gi, id(p)), 0) >= max(1, p["rules"]["limited"]):
            continue
        q = ready(p, g, ctx, melee, w["name"])
        c.append((value(q, g, foe, ctx, melee), q, w["name"] + (", " + p["label"].lower() if p["label"] else "")))
    if not c:
        return 0, []
    if any(q["p"]["combi"] for _, q, _ in c):
        c = [max(x, key=lambda y: y[0]) for x in ([y for y in c if y[1]["p"]["combi"] == 1], [y for y in c if y[1]["p"]["combi"] == 2]) if x]
        return sum(x[0] for x in c), [(x[1], x[2]) for x in c if x[0] > 0]
    v, q, l = max(c, key=lambda x: (x[0], x[1].get("I", 0)))
    return v, [(q, l)]


def choose(g, gi, foe, ctx, melee, side):
    """Which weapons one model of this group uses: the rule that was missing. -> [(profile, label, copies)]"""
    f = "melee" if melee else "ranged"
    c = []
    for wi, w in enumerate(g["weapons"]):
        n, light, cx = w["count"], None, ctx
        if not melee and ctx.get("only") is not None and wi not in ctx["only"]:
            continue
        if g["veh"] and not melee:
            n = bears(w, ctx.get("arc"))
            side_arm = bool(w.get("mount")) and w["mount"][0] in ("pintle", "sponson")      # always Defensive Weapons; others are with S 6 or less (Rulebook 218)
            if ctx.get("defensive"):
                light = lambda p: side_arm or p["S"] <= 6
            if ctx["volley"]:           # a pintle weapon has the Assault Trait, and so has every Defensive Weapon of a Knight
                light, cx = lambda p: p["assault"] or bool(w.get("mount")) and w["mount"][0] == "pintle" or g["fights"] and (side_arm or p["S"] <= 6), dict(ctx, volley=False)
        a = [best(x[f] if light is None else [p for p in x[f] if light(p)], g, gi, foe, cx, melee, side, x) + (x["pistol"],) for x in w["alts"] if x[f]] if n else []
        if a:
            v, ps, pis = max(a, key=lambda y: y[0])
            if ps and ctx.get("air") and not melee:         # a flyer on a Drop Mission: Snap Shots, except with Skyfire
                for q, _ in ps:
                    q["snap"] = ctx["snap"] or "skyfire" not in q["rules"]
            if ps and ctx.get("split"):         # fire at several targets: only Defensive Weapons don't make Snap Shots
                for q, _ in ps:
                    q["snap"] = ctx["snap"] or not (side_arm or q["p"]["S"] <= 6)
            if ps:
                c.append((v, ps, pis, n))
    if melee:
        if not c or max(c, key=lambda y: y[0])[0] <= 0:
            v, ps = best(BASIC["melee"], g, gi, foe, ctx, True, side, BASIC)
            c = c + [(v, ps, False, 1)] if ps else c
        return [(q, l, 1) for q, l in max(c, key=lambda y: y[0])[1]] if c else []
    if not c:
        return []
    if g["all"]:                                    # vehicles and walkers use everything they have
        return [(q, l, n) for v, ps, _, n in c for q, l in ps if v > 0]
    c.sort(key=lambda y: -y[0])
    if g["fp"] > 1:                                 # so many different weapons
        return [(q, l, 1) for v, ps, _, n in c[:g["fp"]] for q, l in ps if v > 0]
    pistols = [x for x in c if x[2] for _ in range(min(2, x[3]))][:2]
    if len(pistols) == 2 and sum(x[0] for x in pistols) > c[0][0]:
        return [(q, l, 1) for x in pistols for q, l in x[1] if x[0] > 0]
    return [(q, l, 1) for q, l in c[0][1]] if c[0][0] > 0 else []


def dice(xs):
    return " ".join(map(str, xs))


def strike(q, tests, g, foe, ctx, melee, own, tally):
    """All attacks with one profile by one group. tests = number of hit rolls (or templates)."""
    if tests <= 0 or foe.alive() <= 0:
        return 0
    h = hit_rolls(q, tests, g, foe, ctx, melee, own, tally)
    aim, n = ctx.pop("aimed", None), 0
    if sum(h) or not aim or not sum(aim):
        n = resolve(q["S"], q["AP"], q["D"], q["rules"], *h, foe, dict(ctx, g=g), melee, tally)
    if aim and sum(aim) and foe.alive() > 0:
        if ctx.get("log"):
            ctx["log"]("%d Precision Hit%s: the attacker picks the model" % (sum(aim), "" if sum(aim) == 1 else "s"), 335)
        n += resolve(q["S"], q["AP"], q["D"], q["rules"], *aim, foe, dict(ctx, g=g, aim=True), melee, tally)
    return n


def hit_rolls(q, tests, g, foe, ctx, melee, own, tally):
    """-> (plain, critical, rending) hits"""
    r, die, log, seen = q["rules"], ctx["die"], ctx.get("log"), []
    f0 = foe.u["groups"][foe.front()]
    crit, rend = r.get("critical hit", 7), r.get("rending", 7)
    if melee:
        need = melee_need(q.get("WS", g["WS"]), 1 if not f0["fights"] else ctx.get("foe_ws") or foe.most("WS"))
    else:
        need, c2 = hit_need(q.get("BS", g["BS"]), q.get("snap", ctx["snap"]))
        crit = min(crit, c2)
    if ctx.get("sure"):         # Every Strike Foreseen
        need = min(need, 2)
    rolls = ctx.get("rolls")        # for the page: one 1 or 0 for each Hit Test
    if rolls is not None and "template" not in r and not 1 <= need <= 6:
        rolls += [int(need == 0)] * tests
    over, mis = r.get("overload", 0) if not melee else 0, 0
    per = marker("blast", r["blast"], foe.alive(), ctx) if "blast" in r else 1
    sharp = r["precision"] or 6 if ctx.get("pick") and "precision" in r and not {"blast", "barrage", "template", "reaping blow"} & set(r) and (melee or not q.get("snap", ctx["snap"])) and foe.alive() > 1 else 7
    ctx["aimed"] = aim = [0, 0, 0]
    plain = crits = rends = 0
    drift = ctx.get("drift") if "blast" in r else None          # on a board a Blast Marker that misses comes down somewhere else
    if drift and ctx.get("blind"):
        got = drift(q, 0, tests, r.get("barrage") or 1)
        plain = sum(got)
        if rolls is not None:
            rolls += [int(x > 0) for x in got]
        if log:
            log("Out of Line of Sight: no Hit Tests, an Indirect Scatter Roll for each Blast Marker. %d Hit%s on the target" % (plain, "" if plain == 1 else "s"), 326)
        tally["attacks"] += tests
        tally["hits"] += plain
        return plain, 0, 0
    if "template" in r:
        each = ctx["flames"](ctx["gi"], r["template"], q["n"]) if ctx.get("flames") else None      # on a board every model lays its own template
        plain = sum(each) if each is not None else tests * marker("template", r["template"], foe.alive(), ctx)
        if over:
            mis = sum(1 for _ in range(tests) if die() <= over)
        if log:
            log("Hits: no Hit Tests, a Template each%s = %d Hits" % ("" if each is None else " (models under each: %s)" % dice(each), plain), 194)
    elif need == 0:
        crits = tests * per
    elif need <= 6:
        for _ in range(tests):
            x = die()
            if log:
                seen.append(x)
            if x <= over:
                mis += 1
            if x >= 5 and "shock" in r and (f0["veh"] or "walker" in f0["kind_"]):
                foe.shock |= r["shock"]
            if rolls is not None:
                rolls.append(int(x >= need))
            if x >= need and x >= sharp:
                aim[1 if x >= crit else 2 if x >= rend else 0] += 1
            elif x >= need:
                if x >= crit:
                    crits += per
                elif x >= rend:
                    rends += per
                else:
                    plain += per
    if log and "template" not in r:
        how = "WS %d against WS %d" % (q.get("WS", g["WS"]), 1 if not f0["fights"] else ctx.get("foe_ws") or foe.most("WS")) if melee else "BS %d%s" % (q.get("BS", g["BS"]), ", Snap Shots" if q.get("snap", ctx["snap"]) else "")
        log("Hit Tests: %s, %s. Rolled %s = %d Hit%s%s" % (how, "automatic" if need == 0 else "can't hit" if need > 6 else "need %d+" % need, dice(seen) or "nothing", plain + crits + rends + sum(aim), "" if plain + crits + rends + sum(aim) == 1 else "s",
            (", %d of them Precision (%d+)" % (sum(aim), sharp) if sum(aim) else "") + (", %d of them Critical" % (crits + aim[1]) if crits + aim[1] else "") + (", %d of them Rending" % (rends + aim[2]) if rends + aim[2] else "") + (", %d under each marker" % per if per > 1 else "") + (", %d Misfire" % mis if mis else "")), 195 if melee else 194)
    if drift:
        good = tests if need == 0 else (plain + crits + rends) // per
        plain += sum(drift(q, good, tests - good, 0))
    tally["attacks"] += tests
    tally["hits"] += plain + crits + rends + sum(aim)
    if mis:
        own["mis"].append((q, mis))
    return plain, crits, rends


def resolve(S, AP, D, r, plain, crits, rends, foe, ctx, melee, tally, note=True):
    """Wound Tests, saves and damage, or armour penetration against a vehicle."""
    dealt, die, guard_die = 0, ctx["die"], foe.die       # the shooter rolls to wound, the target rolls its saves
    f0 = foe.u["groups"][foe.front()]
    if f0["veh"]:
        av, log, ev = f0["R"] if melee else f0[ctx["face"]], ctx.get("log"), ctx.get("ev")
        close = not melee and "melta" in r and ctx["dist"] <= r["melta"]
        bane = ("armourbane" in r or close) and not f0["flare"]
        inv, cov, seen, pens, gl = armour_save(f0, ctx, melee), 7, [], [], 0
        if not melee and ctx["cover"]:
            cov = ctx["cover"] if isinstance(ctx["cover"], int) else ctx["cover"](foe) or 7
        need = min(inv, cov)
        for k in range(plain + crits + rends):
            x = die()
            seen.append(x)
            if x + S > av or x + S == av and bane:
                pens.append(D + (1 if plain <= k < plain + crits else 0))
            else:
                gl += x + S == av
                if ev is not None and x + S < av:
                    ev.append((foe, foe.slot(foe.front()), "b"))
        tally["wounds"] += len(pens)
        if log and seen:
            log("Armour Penetration Tests: S %d against %s Armour %d%s. Rolled %s = %d Penetrating Hit%s, %d Glancing Hit%s" % (S, {"F": "Front", "Sd": "Side", "R": "Rear"}["R" if melee or f0["fights"] and ctx["face"] == "Sd" else ctx["face"]], av,
                ", equal counts as penetrating" if bane else "", dice(seen), len(pens), "" if len(pens) == 1 else "s", gl, "" if gl == 1 else "s"), 220)
        foe.glances += [inv if f0["ion"] else 7] * gl       # rolled for at the very end, see wear()
        for dmg in pens:
            if foe.alive() <= 0:
                break
            if ctx.get("voids") and ctx["voids"].voids:
                ctx["voids"].voids -= 1
                if log:
                    log("Void Shield: the Penetrating Hit is stopped, %d left" % ctx["voids"].voids, "Liber Astartes 311")
                continue
            said = "Penetrating Hit (Damage %d) on %s with %d of %d Hull Points left: " % (dmg, foe.name(foe.front()) if hasattr(foe, "name") else f0["name"], f0["W"] - foe.hurt, f0["W"]) if log else ""
            if need <= 6:
                x = guard_die()
                said += "%s Save %d+, rolled %d" % ("Invulnerable" if need == inv else "Cover", need, x) if log else ""
                if x >= need:
                    if ev is not None:
                        ev.append((foe, foe.slot(foe.front()), "i" if need == inv else "c"))
                    if log:
                        log("Saves: " + said + ", saved", 250)
                    continue
                said += ", failed. "
            if "armour-breaker" in r:
                x = die()
                dmg += x >= r["armour-breaker"]
                said += "Armour-breaker %d+, rolled %d. " % (r["armour-breaker"], x) if log else ""
            if close:
                dmg *= 2
            if f0["ew"]:
                dmg = max(1, dmg - f0["ew"])
            tally["unsaved"] += 1
            n = foe.lose(dmg)
            dealt += n
            if log:
                log("Saves: " + said + "%d Hull Point%s lost%s" % (n, "" if n == 1 else "s", "" if foe.alive() else ", Removed as a Casualty"), 250)
        tally["damage"] += dealt
        return dealt
    return saves(wound_rolls(S, AP, D, r, plain, crits, rends, foe, ctx, melee, tally), r, foe, ctx, melee, tally)


TABLE = ("Impaired Sensors: Stunned", "Broken Motors: Pinned", "Weapons Damaged: Suppressed")


def wear(foe, die=d6, log=None):
    """The end of an attack on a vehicle (Step 11, or Step 10 of an Initiative Step): one roll on the Vehicle Damage Table for each
    Glancing Hit, and what Shock causes. -> Hull Points lost"""
    gl, shock, lost = foe.glances, foe.shock, 0
    foe.glances, foe.shock = [], set()
    f = foe.u["groups"][foe.front()]
    if foe.alive() <= 0:
        return 0
    for inv in gl if f["veh"] else ():
        if inv <= 6:
            x = foe.die()
            if x >= inv:
                if log:
                    log("Glancing Hit: Invulnerable Save %d+, rolled %d, discarded" % (inv, x), 221)
                continue
        if f["tough"]:
            lost += foe.lose(1)
            if log:
                log("Glancing Hit on a Super-heavy: no roll, 1 Hull Point lost", 223)
        else:
            x = die()
            s = (x - 1) // 2
            if s in foe.status:
                lost += foe.lose(1)
            if log:
                log("Glancing Hit, Vehicle Damage Table: rolled %d, %s%s" % (x, TABLE[s], ". It already has that Status, so 1 Hull Point is lost" if s in foe.status else ""), 221)
            foe.status.add(s)
        if foe.alive() <= 0:
            return lost
    if shock - foe.status and log:
        log("Shock: a Hit Test of 5 or 6 before modifiers, so the target gets the Status %s" % " and ".join(TABLE[i].split(": ")[1] for i in sorted(shock - foe.status)), 336)
    foe.status |= shock
    return lost


def wound_rolls(S, AP, D, r, plain, crits, rends, foe, ctx, melee, tally):
    """-> the wounds as (AP, damage), the unmodified ones first: a changed wound goes to a group of its own that is resolved after them"""
    die, log, f0 = ctx["die"], ctx.get("log"), foe.u["groups"][foe.front()]
    T = ctx.get("foe_t") or foe.most("T")
    wn = wound_need(S, T)
    if "poisoned" in r:
        wn = min(wn, 6 if f0["hard"] else r["poisoned"])
    hate = melee and any(h in f0.get("kind", "") for h in ctx.get("g", {}).get("hate", ()))
    breach, shred = r.get("breaching", 5 if "shot selector" in r else 7), r.get("shred", 7)
    seen, out, special = [], [], []
    for k in range(plain + crits + rends):
        x = die() if k < plain else 6
        if k < plain:
            seen.append(x)
            if x == 1 or x + (1 if hate else 0) < wn:
                continue
        ap = 2 if x >= breach and AP > 2 else AP
        dmg = D + (1 if x >= shred else 0) + (1 if plain <= k < plain + crits else 0)
        (out if ap == AP and dmg == D else special).append((ap, dmg))
    tally["wounds"] += len(out) + len(special)
    if log and plain + crits + rends:
        log("Wound Tests: S %d against T %d, %s%s. Rolled %s%s = %d wound%s%s" % (S, T, "can't wound" if wn > 6 else "need %d+" % wn, ", +1 for Hatred" if hate else "", dice(seen) or "nothing", " and %d automatic" % (crits + rends) if crits + rends else "", len(out) + len(special),
            "" if len(out) + len(special) == 1 else "s", ", %d changed by %s" % (len(special), " and ".join([w for w, y in (("Breaching %d+ (AP 2)" % breach, breach <= 6), ("Shred %d+ (+1 Damage)" % shred, shred <= 6), ("a Critical Hit (+1 Damage)", crits)) if y])) if special else ""), 197)
    return out + special


def saves(wounds, r, foe, ctx, melee, tally):
    """One wound at a time on the Target Model the owner picked, until it is gone; then the next."""
    dealt, unsaved, guard_die, log, ev, treated = 0, 0, foe.die, ctx.get("log"), ctx.get("ev"), None        # ev: who saved, and how, for the page
    for ap, dmg in wounds:
        if ctx.get("aim") and foe.at is None and foe.alive() > 0:
            t = ctx["pick"](foe)
            if t is not None:
                foe.look_at(t)
        i = foe.front()
        if i < 0:
            if log:
                log("The remaining wounds are lost: nobody is left", 250)
            break
        g = foe.u["groups"][i]
        arm, inv, cov = g["Sv"] if ap > g["Sv"] else 7, g["inv_m" if melee else "inv_s"], 7
        if not melee and ctx["cover"]:
            cov = ctx["cover"] if isinstance(ctx["cover"], int) else ctx["cover"](foe) or 7
        need = min(arm, inv, cov)
        kind = "Armour" if need == arm else "Invulnerable" if need == inv else "Cover"
        said = "wound (AP %s, Damage %d) on %s with %d of %d Wounds left: " % (ap if ap < 99 else "-", dmg, foe.name(i) if hasattr(foe, "name") else g["name"], g["W"] - foe.hurt, g["W"]) if log else ""
        if need <= 6:
            x = guard_die()
            said += "%s Save %d+, rolled %d" % (kind, need, x) if log else ""
            if x >= need:
                if ev is not None:
                    ev.append((foe, foe.slot(i), kind[0].lower()))
                if log:
                    log("Saves: " + said + ", saved", 250)
                continue
            said += ", failed. " if log else ""
        elif log:
            said += "no save possible. "
        shroud = 7 if melee or ctx.get("bare") else g["shroud"]
        guard = min(g["fnp"], shroud)
        if guard <= 6:
            x = guard_die()
            said += "%s %d+, rolled %d. " % ("Shrouded" if shroud < g["fnp"] else "Feel No Pain", guard, x) if log else ""
            if x >= guard:
                if ev is not None:
                    ev.append((foe, foe.slot(i), "d"))
                if log:
                    log("Saves: " + said + "Discarded", 250)
                continue
        unsaved += 1
        if g["ew"]:
            dmg = max(1, dmg - g["ew"])
        n = foe.n[i]
        if ctx.get("medic") and "medic" not in str(g.get("traits")) and treated != (i, n):       # Medic!: one Recovery Test for each model
            treated = i, n
            x = guard_die()
            dmg -= x >= ctx["medic"]
            said += "Recovery Test %d+, rolled %d%s. " % (ctx["medic"], x, ": 1 Damage less" if x >= ctx["medic"] else "") if log else ""
        got = foe.lose(dmg) if dmg else 0
        dealt += got
        if log:
            log("Saves: " + said + ("Removed as a Casualty" if foe.n[i] < n else "%d Wound%s lost" % (got, "" if got == 1 else "s")), 250)
    if ctx.get("aim"):
        foe.release()
    tally["unsaved"] += unsaved
    tally["damage"] += dealt
    if unsaved and "deflagrate" in r and foe.alive() > 0:
        if log:
            log("Deflagrate: %d more Hit%s at S %d" % (unsaved, "" if unsaved == 1 else "s", r["deflagrate"]), 329)
        dealt += resolve(r["deflagrate"], 99, 1, {}, unsaved, 0, 0, foe, dict(ctx, foe_t=None), melee, tally)
    return dealt


def tab(stats, label):
    if label not in stats:
        stats[label] = dict(attacks=0, hits=0, wounds=0, unsaved=0, damage=0)
    return stats[label]


def shoot(me, foe, ctx, stats):
    """One Shooting Attack or Volley Attack by the whole unit."""
    total, own, plan = 0, {"mis": []}, []
    ctx = dict(ctx, volley=ctx.get("volley", False), die=me.die)
    who = ctx.get("who")            # on a board: [(group, models, distance)], only those that can reach
    for gi, n, dist, *face in who if who is not None else [(i, n, ctx["dist"]) for i, n in enumerate(me.n)]:
        g = me.u["groups"][gi]
        if n:
            c = dict(ctx, g=g, gi=gi, dist=dist, face=face[0] if face else ctx["face"], snap=ctx.get("snap", False) or ctx["volley"] and not g["firestorm"])
            for q, label, copies in choose(g, gi, foe, c, False, me):
                plan.append((g, gi, n * copies, q, label, c))
    spent = set()
    for g, gi, n, q, label, c in plan:
        if foe.alive() <= 0:
            break
        if "limited" in q["rules"] and (gi, id(q["p"])) not in spent:
            spent.add((gi, id(q["p"])))
            me.used[(gi, id(q["p"]))] = me.used.get((gi, id(q["p"])), 0) + 1
        tests, dice = n * q["n"], q["p"].get("roll")
        if dice:
            tests += sum(1 + int((me.die() - 1) // (6 // dice[1])) for _ in range(n * dice[0])) - n * q["p"]["FP"]
        if ctx.get("log"):
            ctx["log"]("Fire Group: %d x %s (%s), Firepower %s, S %d, AP %s, Damage %d%s" % (n, label, g["name"], "%sD%d each, %d in all" % (dice[0] if dice[0] > 1 else "", dice[1], tests) if dice else "%d each" % q["n"], q["S"], q["AP"] if q["AP"] < 99 else "-", q["D"], names(q["rules"])), 248)
        if ctx.get("used") is not None:
            c = dict(c, rolls=[])
            ctx["used"].append((gi, c["dist"], q["p"].get("look", "tracer"), q["n"], c["rolls"], c["face"]))
        total += strike(q, max(1, tests), g, foe, c, False, own, tab(stats, ("ranged", label)))
    for q, n in own["mis"]:                          # an overloaded weapon turns on its own unit
        if me.alive() > 0:
            f = me.u["groups"][me.front()]
            t = dict(attacks=0, hits=0, wounds=0, unsaved=0, damage=0)
            if ctx.get("log"):
                ctx["log"]("Overload: %d Misfire%s hit the shooting unit itself" % (n, "" if n == 1 else "s"), None)
            face = min(("F", "Sd", "R"), key=lambda k: f[k])
            resolve(q["S"], q["AP"], q["D"], q["rules"], n, 0, 0, me, dict(ctx, face=face, cover=0, foe_t=None), False, t)
            t["damage"] += wear(me, me.die, ctx.get("log"))
            stats["own"] = stats.get("own", 0) + t["damage"]
    return total + wear(foe, me.die, ctx.get("log"))


def words(x):
    """Capitals at the start of each word, also after a bracket."""
    return re.sub(r"(^|[ (-])([a-z])", lambda m: m[1] + m[2].upper(), x)


def names(rules):
    """The special rules of a weapon in words, for the record."""
    x = ["%s%s" % (words(k), "" if v is True or v in ((), [], "", 0) else " (%s)" % (", ".join(map(str, v)) if isinstance(v, (list, tuple)) else ", ".join(("Stunned", "Pinned", "Suppressed")[i] for i in sorted(v)) if isinstance(v, set) else v)) for k, v in rules.items() if k not in ("pistol",)]
    return "; " + ", ".join(x) if x else ""


def brawl(a, b, charged, sa, sb, slow=(False, False), hook=None, after=None, log=None, used=None, ev=None, miss=None, pick=None):
    """One round of combat between two units. charged = the number of the side that charged, or -1."""
    return melee_round([a, b], [0, 1], {charged}, [sa, sb], slow, None, hook, after, log, used, ev, miss, pick)


def melee_round(units, team, charged, stats, slow, aim=None, hook=None, after=None, log=None, used=None, ev=None, miss=None, pick=None):
    """One round of combat, Initiative Step by Initiative Step: models killed in an earlier step do not strike, everybody of one step does.
    units = Sides, team = 0 or 1 for each; aim(who) = the unit it strikes. slow = a unit with a status, which always strikes at step 1. On a
    board, hook(step, [groups that strike, per unit]) piles them in and says how many of each can strike, and after(step) takes the dead off."""
    alone = aim is None
    aim = aim or (lambda who: 1 - who)
    steps, out, start = [], [0] * len(units), [list(u.n) for u in units]
    bulk = lambda t: sum(u.bulk() for u, k in zip(units, team) if k == t)
    alive = lambda t: any(u.alive() for u, k in zip(units, team) if k == t)
    for who, me in enumerate(units):
        k = aim(who)
        if k is None or not units[k].alive():
            if not alone or not units[1 - who].n:
                continue
        foe = units[k]
        for gi, (g, n) in enumerate(zip(me.u["groups"], me.n)):
            if n and g["fights"]:
                ctx = {"charged": who in charged, "outnumbered": bulk(1 - team[who]) > bulk(team[who]), "dist": 0, "g": g, "still": False, "face": "R", "cover": 0, "clump": 3, "volley": False, "snap": False, "die": me.die, "log": log, "ev": ev, "pick": pick}
                for q, label, _ in choose(g, gi, foe, ctx, True, me):
                    steps.append((1 if slow[who] else q["I"], who, gi, g, q, label, ctx))
    for i, who, gi, g, q, label, ctx in steps:
        stats[who].setdefault("init", {}).setdefault(label, set()).add(i)
        if log:
            log("Declare Weapons: %d x %s with %s, Combat Initiative %d%s, %d Attack%s each, S %d, AP %s, Damage %d%s" % (units[who].n[gi], g["name"], label, i, " (set to 1 by a Status)" if slow[who] else "", q["n"], "" if q["n"] == 1 else "s", q["S"], q["AP"] if q["AP"] < 99 else "-", q["D"], names(q["rules"])), 264)
    dreams = [(1, w, gi, g) for w, u in enumerate(units) for gi, g in enumerate(u.u["groups"]) if g["dreams"] and u.n[gi]]
    for init in sorted({s[0] for s in steps} | {1 for _ in dreams}, reverse=True):
        if not alive(0) and not alive(1) or not (alive(0) and alive(1)) and not (init == 1 and dreams):
            break
        mine = [s for s in steps if s[0] == init]
        near = hook(init, [{s[2] for s in mine if s[1] == w} for w in range(len(units))]) if hook else None
        now = [(s, min(units[s[1]].n[s[2]], near[s[1]][s[2]]) if near else units[s[1]].n[s[2]]) for s in mine]        # same step: both sides strike
        for _, who, gi, g in dreams if init == 1 else ():                       # one attack for each model lost in the steps before this one
            ctx = {"charged": False, "outnumbered": False, "dist": 0, "g": g, "still": False, "face": "R", "cover": 0, "clump": 3, "volley": False, "snap": False, "die": units[who].die, "log": log, "ev": ev}
            now.append(((1, who, gi, g, ready(dict(g["dreams"], fx=[]), dict(g, reap=0), ctx, True), "Death strike", ctx), start[who][gi] - units[who].n[gi]))
            stats[who].setdefault("init", {})["Death strike"] = {1}
        at = {s[1]: aim(s[1]) for s, _ in now}
        now = [(s, n) for s, n in now if n and at[s[1]] is not None and units[at[s[1]]].alive() > 0]
        fixed = {w: dict(foe_ws=x.most("WS"), foe_t=x.most("T")) for w, k in at.items() if k is not None for x in [units[k]] if x.alive()}     # nobody leaves before the step is over
        big = [bulk(1 - t) > bulk(t) for t in team]
        todo = []
        for (_, who, gi, g, q, label, ctx), n in now:                           # every Hit Test, then every Wound Test, then the saves
            foe = units[at[who]]
            if ctx["outnumbered"] != big[who] and label != "Death strike":
                ctx = dict(ctx, outnumbered=big[who])
                q = ready(q["p"], g, ctx, True, label)
            c = dict(ctx, rolls=[] if miss else None, **fixed[who])
            if used:
                used[who].add(q["p"].get("look", "power" if label == "Death strike" else "blade"))
            if log:
                log("Strike Group: %d Engaged %s with %s, %d attacks" % (n, g["name"], label, n * q["n"]), 267)
            if foe.u["groups"][foe.front()]["veh"]:
                out[who] += strike(q, n * q["n"], g, foe, c, True, {"mis": []}, tab(stats[who], ("melee", label)))
            else:
                h = hit_rolls(q, n * q["n"], g, foe, c, True, {"mis": []}, tab(stats[who], ("melee", label)))
                sharp = c.pop("aimed")
                if sum(h) or not sum(sharp):
                    todo.append((who, g, q, label, c, h))
                if sum(sharp):
                    todo.append((who, g, q, label, dict(c, aim=True), tuple(sharp)))
            if miss:
                miss[who] += c["rolls"].count(0)
        for k, (who, g, q, label, c, h) in enumerate(todo):
            if log and sum(h):
                log("For %s with %s%s:" % (g["name"], label, ", %d Precision Hit%s" % (sum(h), "" if sum(h) == 1 else "s") if c.get("aim") else ""), 268)
            todo[k] = (who, g, q, label, c, wound_rolls(q["S"], q["AP"], q["D"], q["rules"], *h, units[at[who]], c, True, tab(stats[who], ("melee", label))))
        for who, g, q, label, c, w in todo:
            if w and units[at[who]].alive() > 0:
                out[who] += saves(w, q["rules"], units[at[who]], c, True, tab(stats[who], ("melee", label)))
        for w, k in at.items():
            if k is not None:
                out[w] += wear(units[k], units[w].die, log)
        if after:
            after(init)
    return out


def setup(total):
    return 1 if total <= 6 else 2 if total <= 9 else 3 if total <= 11 else 4 if total <= 13 else 5 if total <= 19 else 6


def low(me, f):
    return min(g[f] for g, n in zip(me.u["groups"], me.n) if n)


def reach(me):
    return max([p["R"] for g, n in zip(me.u["groups"], me.n) if n for w in g["weapons"] for x in w["alts"] for p in x["ranged"]] or [0])


def battle(ua, ub, job, st, dmg, log):
    """log["rounds"] gets a snapshot after each full round, log["first"] the first round of melee."""
    sides, dist, engaged = (Side(ua), Side(ub)), float(job["dist"]), False
    first = job["first"] if job["first"] in (0, 1) else int(rnd() * 2)
    base = {"cover": job["cover"], "clump": job["clump"], "face": job["face"], "charged": False, "outnumbered": False}
    for turn in range(1, job["rounds"] + 1):
        for who in (first, 1 - first):
            me, foe = sides[who], sides[1 - who]
            charged = -1
            if not engaged:
                veh = not me.u["groups"][0]["fights"]
                wants, still, rushed = me.u["plan"] == "charge" and not veh, True, False
                mv, far = low(me, "M"), reach(me)
                goal = 1.0 if wants else max(1.0, far)
                if dist > goal and mv:
                    still = False
                    if dist - mv > max(12 if wants else 0, far) and not veh:
                        rushed, mv = True, mv + low(me, "I")
                    dist = max(goal, dist - mv)
                if not rushed:
                    dmg[who]["shooting"] += shoot(me, foe, dict(base, dist=dist, still=still), st[who])
                    if foe.alive() <= 0 or me.alive() <= 0:
                        return (who if me.alive() > 0 else 1 - who), turn, sides
                    if wants and dist <= 12:
                        dist = max(0.0, dist - setup(low(me, "I") + low(me, "M")))
                        for s, t, w in ((me, foe, who), (foe, me, 1 - who)):
                            if s.alive() > 0 and t.alive() > 0:
                                dmg[w]["shooting"] += shoot(s, t, dict(base, dist=dist, still=False, volley=True), st[w])
                        if me.alive() <= 0 or foe.alive() <= 0:
                            return (who if me.alive() > 0 else 1 - who), turn, sides
                        stasis = any(g["stasis"] and k for g, k in zip(foe.u["groups"], foe.n))      # Ymira class stasis bombs: the lower dice counts
                        if (min if stasis else max)(me.die(), me.die()) >= dist:
                            dist, charged, engaged = 0.0, who, foe.u["groups"][0]["fights"]
            if engaged or charged >= 0:
                was = [s.alive() for s in sides]
                r = brawl(sides[0], sides[1], charged, st[0], st[1])
                if not log["first"]:
                    log["first"] = (turn, charged, r[0], r[1], was[1] - sides[1].alive(), was[0] - sides[0].alive())
                dmg[0]["melee"] += r[0]
                dmg[1]["melee"] += r[1]
                a, b = sides[0].alive(), sides[1].alive()
                if not a or not b:
                    return (None if not a and not b else 0 if a else 1), turn, sides
        for s in sides:
            s.status.clear()
        log["rounds"].append((sides[0].alive(), sides[1].alive(), sum(dmg[0].values()), sum(dmg[1].values())))
    return None, job["rounds"], sides


LEFT_OUT = ("morale, pinning and other statuses, reactions, challenges, psychic powers, characters who join, terrain, and who can see whom",)


def table(st, n):
    out = [dict(name=k[1], kind=k[0], **{x: round(v / n, 3) for x, v in t.items()}) for k, t in st.items() if isinstance(k, tuple) and t["attacks"]]
    for w in out:
        if w["kind"] == "melee" and w["name"] in st.get("init", {}):
            w["init"] = sorted(st["init"][w["name"]], reverse=True)
    return sorted(out, key=lambda w: (w["kind"] == "melee", -w["damage"]))


def simulate(job, spread, hist, clock, progress=lambda p: None):
    """Same answer shape as sim.py's other dice systems, so the page shows them alike."""
    mode = job.get("mode") if job.get("mode") in ("shoot", "melee", "fight") else "shoot"
    ua, ub = job["a"], job["b"]
    for u in (ua, ub):
        for g in u["groups"]:
            if g["n"] < 1:
                raise Bad("%s has no models" % u["name"])
    lim = lambda k, a, b, d: max(a, min(b, to_int(job.get(k), d)))
    n = lim("iterations", 100, 50000, 5000)
    cover = to_int(job.get("cover")) if str(job.get("cover")) in ("4", "5", "6") else 0
    j = {"dist": lim("distance", 0, 100, 12), "rounds": lim("rounds", 1, 12, 4), "cover": cover, "clump": lim("clump", 1, 20, 3),
         "face": job.get("face") if job.get("face") in ("F", "Sd", "R") else "F", "first": {"a": 0, "b": 1}.get(job.get("first"), -1)}
    if job.get("seed") is not None:
        random.seed(int(job["seed"]))
    luck = curse(job, ua, ub)
    skipped = sorted(set(ua["skipped"]) | set(ub["skipped"]))
    out = {"system": "hh", "brendan": luck, "mode": mode, "a": ua["name"], "b": ub["name"], "ignored": skipped, "left_out": LEFT_OUT[0], "unsure": sorted(set(ua["unsure"]) | set(ub["unsure"]))}
    uses = lambda u: any(x in p["rules"] for g in u["groups"] for w in g["weapons"] for a in w["alts"] for p in a["ranged"] for x in ("blast", "template"))
    out["clump"] = j["clump"] if mode != "melee" and (uses(ua) or mode == "fight" and uses(ub)) else 0
    step, done, wounds_b = max(25, n // 100), 0, sum(g["n"] * g["W"] for g in ub["groups"])
    if mode != "fight":
        st, dm, dead, charged = {}, [], [], bool(job.get("charged"))
        st2, back, lost = {}, [], []
        for i in range(n):
            a, b = Side(ua), Side(ub)
            if mode == "shoot":
                dm.append(shoot(a, b, {"dist": j["dist"], "still": bool(job.get("still")), "cover": cover, "clump": j["clump"], "face": j["face"], "charged": False, "outnumbered": False}, st))
            else:
                hit = brawl(a, b, 0 if charged else -1, st, st2)
                dm.append(hit[0])
                back.append(hit[1])
                lost.append(ua["models"] - a.alive())
            dead.append(ub["models"] - b.alive())
            if not i and not [k for k in st if isinstance(k, tuple)]:
                raise Bad(("Nothing %s has can hurt %s from %d inches" % (ua["name"], ub["name"], j["dist"])) if mode == "shoot" else "%s can't fight %s in melee" % (ua["name"], ub["name"]))
            done += 1
            if not done % step:
                progress(done / n)
                if clock():
                    break
        out.update(n=done, damage=spread(dm, done), killed=spread(dead, done), wipe=round(sum(1 for x in dead if x == ub["models"]) / done, 5), killed_hist=hist(dead, done, ub["models"]),
                   weapons=table(st, done), own=round(st.get("own", 0) / done, 2))
        if mode == "melee":
            out["back"] = {"damage": spread(back, done), "killed": spread(lost, done), "wipe": round(sum(1 for x in lost if x == ua["models"]) / done, 5),
                           "killed_hist": hist(lost, done, ua["models"]), "weapons": table(st2, done)}
        if ua["points"] and ub["points"]:
            out["points_killed"] = round(ub["points"] * out["damage"]["mean"] / wounds_b, 1)
            out["return_pct"] = round(100 * out["points_killed"] / ua["points"], 1)
        return out
    st, dm = ({}, {}), [dict(shooting=0, melee=0), dict(shooting=0, melee=0)]
    wins, rounds, left, ended = [0, 0, 0], [], ([], []), [0] * (j["rounds"] + 1)
    per, first = [[0] * 7 for _ in range(j["rounds"])], []
    for i in range(n):
        log, pa, pb = {"rounds": [], "first": None}, sum(dm[0].values()), sum(dm[1].values())
        w, r, s = battle(ua, ub, j, st, dm, log)
        end = (s[0].alive(), s[1].alive(), sum(dm[0].values()), sum(dm[1].values()))
        for k in range(j["rounds"]):                # a fight that is over keeps its last state
            a, b, da, db = log["rounds"][k] if k < len(log["rounds"]) else end
            for x, v in enumerate((a, b, da - pa, db - pb, not b and a > 0, not a and b > 0, 1 if k < r else 0)):
                per[k][x] += v
            pa, pb = da, db
        if log["first"]:
            first.append(log["first"])
        wins[2 if w is None else w] += 1
        if w is not None:
            ended[r] += 1
        rounds.append(r)
        left[0].append(s[0].alive())
        left[1].append(s[1].alive())
        done += 1
        if not done % step:
            progress(done / n)
            if clock():
                break
    out.update(n=done, win_a=round(wins[0] / done, 5), win_b=round(wins[1] / done, 5), neither=round(wins[2] / done, 5), margin=round(196 * (.25 / done) ** .5, 2),
               rounds=spread(rounds, done), ended=[round(x / done, 5) for x in ended[1:]], left_a=spread(left[0], done), left_b=spread(left[1], done),
               left_a_hist=hist(left[0], done, ua["models"]), left_b_hist=hist(left[1], done, ub["models"]),
               dmg_a={k: round(v / done, 2) for k, v in dm[0].items()}, dmg_b={k: round(v / done, 2) for k, v in dm[1].items()},
               weapons_a=table(st[0], done), weapons_b=table(st[1], done))
    out["by_round"] = [dict(zip(("left_a", "left_b", "dmg_a", "dmg_b", "won_a", "won_b", "going"), (round(x / done, 4) for x in p))) for p in per]
    if first:
        m = len(first)
        avg = lambda k: round(sum(f[k] for f in first) / m, 3)
        out["first_melee"] = {"chance": round(m / done, 4), "round": avg(0), "a_charged": round(sum(f[1] == 0 for f in first) / m, 4), "b_charged": round(sum(f[1] == 1 for f in first) / m, 4),
                              "dmg_a": avg(2), "dmg_b": avg(3), "kills_a": avg(4), "kills_b": avg(5),
                              "better_a": round(sum(f[2] > f[3] for f in first) / m, 4), "better_b": round(sum(f[3] > f[2] for f in first) / m, 4)}
    return out


def run_job(job, books, spread, hist, clock, progress):
    """job["a"] and ["b"] name a unit by book and place, with its build."""
    cat = books if isinstance(books, Catalogue) else from_reference(books) if "format" in books else Catalogue(books)
    books = cat.books
    for s in "ab":
        x = job.get(s) or {}
        us = (books.get(x.get("bid")) or {}).get("units") or []
        if not isinstance(x.get("i"), int) or not 0 <= x["i"] < len(us):
            raise Bad("Pick a unit for the %s first" % {"a": "attacker", "b": "defender"}[s])
        card = loadout(cat, x["bid"], us[x["i"]], x.get("build"))
        if card["bad"]:
            raise Bad("%s: %s" % (card["title"], card["bad"][0]))
        job[s] = fighter(cat, card)
        job[s]["plan"] = "shoot" if x.get("plan") == "shoot" else "charge"
    return simulate(job, spread, hist, clock, progress)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def unit_card(cat, d):
    """What the page asks for a unit: {"bid", "i", "build"} -> the card, with the errata and the player's changes to this unit."""
    us = (cat.books.get(str(d.get("bid"))) or {}).get("units") or []
    if not isinstance(d.get("i"), int) or not 0 <= d["i"] < len(us):
        raise Bad("that unit is gone; pick it again")
    u = us[d["i"]]
    card = loadout(cat, str(d["bid"]), u, d.get("build"))
    card.update(i=d["i"], uid=u.get("id"), log=[x for x in u.get("log") or [] if x["by"] != "book"], check=u.get("check") or [])
    for k in ("buy", "extra"):
        card.pop(k)
    for g in card["groups"]:
        g.pop("raw")
    return card


def unit_list(cat, gid):
    return [{"bid": bid, "i": i, "gid": gid, "name": heading(u["title"]), "page": u["page"], "printed": cat.printed(bid, u["page"]), "faction": u.get("faction", ""), "check": []}
            for bid, b in cat.books.items() for i, u in enumerate(b["units"])]
