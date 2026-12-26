#!/usr/bin/env python3
"""sim.py - rolls the dice for unit-against-unit combat.

  echo '{"system":"40k","mode":"shoot","a":{...},"b":{...}}' | sim.py

Reads one JSON job on stdin. Prints one JSON object per line: {"p": 0.25} progress lines, then {"result": {...}}
or {"error": "..."}. No model is involved: every number comes from simulated dice.
The unit stats are the caller's; the rules below are this file's reading of the two dice systems.

System "40k" (hit, wound, save, damage)
  hit    unmodified 1 misses, unmodified 6 is a critical hit; modifiers are capped at +1/-1
  wound  S >= 2T 2+, S > T 3+, S = T 4+, S < T 5+, 2S <= T 6+; unmodified 6 is a critical wound; capped at +1/-1
  save   armour worsened by AP, or the invulnerable save if better; unmodified 1 fails
  damage goes on one model at a time, wounded model first; damage left over when a model dies is lost
System "opr" (Quality, Defense, Tough)
  hit    roll Quality or better; 6 always hits, 1 always misses
  block  roll Defense or better, made harder by AP; 6 always blocks, 1 always fails; an unblocked hit is 1 wound

System "hh" (Horus Heresy) is in hh.py: units come from the book pages, with one weapon used per model.

Modes: shoot (A's ranged weapons at B), melee (A's melee weapons at B), fight (both sides over several rounds).
Standard library only.
"""
import json
import math
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hh  # noqa: E402

rnd = random.random
MAX_ITER = 50000
TIME_LIMIT = 45.0


class Bad(ValueError):
    pass


def d6():
    return int(rnd() * 6) + 1


DICE = re.compile(r"^(?:(\d{0,2})[dD]([36]))?(?:(^|\+)(\d{1,3}))?$")


def parse_dice(v, what):
    """'4', 'D6', '2D3+1' -> (number of dice, sides, plus)"""
    t = str(v if v is not None else "").replace(" ", "")
    m = DICE.match(t)
    if not t or not m or (m.group(2) and m.group(4) and m.group(3) != "+"):
        raise Bad("%s should look like 3, D6 or 2D3+1 (got '%s')" % (what, t[:20]))
    return (int(m.group(1) or 1) if m.group(2) else 0, int(m.group(2) or 0), int(m.group(4) or 0))


def roll(d, die=d6):
    n, sides, plus = d
    for _ in range(n):
        plus += die() if sides == 6 else int(rnd() * sides) + 1
    return plus


def num(v, what, lo, hi, default=None):
    if v in (None, "", "-"):
        if default is None:
            raise Bad("%s is missing" % what)
        return default
    m = re.fullmatch(r"([+-]?\d{1,3})(?:\+|\"|\u201d)?", str(v).strip())
    if not m or not lo <= int(m.group(1)) <= hi:
        raise Bad("%s should be a number from %d to %d (got '%s')" % (what, lo, hi, str(v)[:20]))
    return int(m.group(1))


# keyword -> pattern. Anything else the user types is reported back as not simulated.
KW = [("sustained", r"sustained hits (d3|d6|\d)"), ("lethal", r"lethal hits"), ("dev", r"devastating wounds"),
      ("twin", r"twin[- ]linked"), ("torrent", r"torrent"), ("rapid", r"rapid fire (\d+)"), ("melta", r"melta (\d+)"),
      ("anti", r"anti-?[a-z ]* ?([2-6])\+"), ("heavy", r"heavy"), ("lance", r"lance"), ("nocover", r"ignores? cover"),
      ("rr_hit", r"re-?roll (?:all )?hits"), ("rr_hit1", r"re-?roll hits? (?:of )?1s?"),
      ("rr_wound", r"re-?roll (?:all )?wounds"), ("rr_wound1", r"re-?roll wounds? (?:of )?1s?"),
      ("hitmod", r"([+-]1) to hit"), ("woundmod", r"([+-]1) to wound"), ("blast", r"blast(?: ?\(?(\d+)\)?)?"),
      ("deadly", r"deadly ?\(?(\d+)\)?"), ("rending", r"rending"), ("reliable", r"reliable")]
KW = [(k, re.compile(p)) for k, p in KW]
ONLY = {"40k": {"deadly", "rending", "reliable"}, "opr": {"sustained", "lethal", "dev", "twin", "torrent", "rapid", "melta", "anti",
        "heavy", "lance", "nocover", "woundmod", "rr_wound", "rr_wound1"}}   # keywords that do nothing in that system


def parse_keywords(text, system, unknown):
    out = {}
    for part in re.split(r"[,;\[\]\n]+", str(text or "")):
        p = part.strip().lower()
        if not p or p == "-":
            continue
        for k, rx in KW:
            m = rx.fullmatch(p)
            if m and k not in ONLY[system]:
                g = m.group(1) if m.groups() else None
                if k == "sustained":
                    out[k] = parse_dice(g, "Sustained Hits")
                else:
                    out[k] = int(g) if g else (0 if k == "blast" else 1)
                break
        else:
            unknown.add(part.strip()[:60])
    if system == "opr" and out.get("blast") == 0:
        raise Bad("Blast needs a number here, like Blast(3)")
    return out


def parse_unit(u, system, label, unknown):
    if not isinstance(u, dict):
        raise Bad("%s has no stats" % label)
    name = str(u.get("name") or label)[:80]
    w = lambda f: "%s: %s" % (name, f)
    opr = system == "opr"
    r = {"name": name, "models": num(u.get("models"), w("models"), 1, 100),
         "T": 0 if opr else num(u.get("T"), w("Toughness"), 1, 30),
         "Sv": num(u.get("Sv"), w("Defense" if opr else "Save"), 2, 7),
         "W": num(u.get("W"), w("Tough" if opr else "Wounds"), 1, 60, 1 if opr else None),
         "M": num(u.get("M"), w("Move"), 0, 40, 6), "inv": num(u.get("inv"), w("invulnerable save"), 2, 7, 7),
         "fnp": num(u.get("fnp"), w("ignore-damage roll"), 2, 7, 7), "minus": 1 if u.get("minus1dmg") else 0,
         "points": num(u.get("points"), w("points"), 0, 999, 0) if str(u.get("points") or "").strip() not in ("",) and len(str(u.get("points")).strip()) <= 3
         else int(re.sub(r"\D", "", str(u.get("points") or "0")) or 0),
         "plan": "shoot" if u.get("plan") == "shoot" else "charge", "weapons": []}
    for i, x in enumerate((u.get("weapons") or [])[:20]):
        wn = str(x.get("name") or "weapon %d" % (i + 1))[:60]
        ww = lambda f: "%s, %s: %s" % (name, wn, f)
        kind = "melee" if x.get("kind") == "melee" else "ranged"
        kw = parse_keywords(x.get("keywords"), system, unknown)
        auto = "torrent" in kw
        r["weapons"].append({
            "name": wn, "kind": kind, "count": num(x.get("count"), ww("how many"), 0, 200, r["models"]),
            "range": 0 if kind == "melee" else num(x.get("range"), ww("range"), 1, 200),
            "A": parse_dice(x.get("A"), ww("attacks")), "skill": 2 if auto else num(x.get("skill"), ww("Quality" if opr else "hit roll"), 2, 6),
            "S": 0 if opr else num(x.get("S"), ww("Strength"), 1, 40), "AP": abs(num(x.get("AP"), ww("AP"), -10, 10, 0)),
            "D": (0, 0, 1) if opr else parse_dice(x.get("D"), ww("damage")), "kw": kw})
    return r


class Side:
    """One unit during one simulated battle."""
    __slots__ = ("u", "alive", "hurt", "die")

    def __init__(self, u):
        self.u, self.alive, self.hurt, self.die = u, u["models"], 0, u.get("die", d6)

    def left(self):
        return self.alive * self.u["W"] - self.hurt

    def take(self, dmg, ignore_ok=True):
        """dmg points on one model; what is left over when it dies is lost. Returns the wounds really lost."""
        if self.alive <= 0:
            return 0
        u = self.u
        if u["fnp"] < 7 and ignore_ok:
            f = u["fnp"]
            dmg = sum(1 for _ in range(dmg) if self.die() < f)
        done = min(dmg, u["W"] - self.hurt)
        self.hurt += done
        if self.hurt >= u["W"]:
            self.alive -= 1
            self.hurt = 0
        return done


def carriers(w, side):
    """How many of this weapon are still in the fight: the carriers of special weapons are the last to die."""
    n0, alive = side.u["models"], side.alive
    return min(w["count"], alive) if w["count"] <= n0 else math.ceil(w["count"] * alive / n0)


def wound_need(s, t):
    return 2 if s >= 2 * t else 3 if s > t else 4 if s == t else 6 if 2 * s <= t else 5


def attack_40k(w, att, dfn, opt, tally):
    kw, u, die = w["kw"], dfn.u, att.die
    ranged = w["kind"] == "ranged"
    half = ranged and opt["dist"] <= w["range"] / 2
    cover = opt["cover"] if ranged and "nocover" not in kw else ""
    hm = kw.get("hitmod", 0) + (1 if "heavy" in kw and opt["still"] else 0) - (1 if cover == "hit" else 0)
    hm = max(-1, min(1, hm))
    wm = max(-1, min(1, kw.get("woundmod", 0) + (1 if "lance" in kw and opt["charged"] else 0)))
    need_h, need_w = w["skill"] - hm, wound_need(w["S"], u["T"]) - wm
    crit_w = kw.get("anti", 6)
    sv = u["Sv"] + w["AP"]
    if cover == "save" and not (w["AP"] == 0 and u["Sv"] <= 3):
        sv -= 1
    sv = max(2, min(sv, u["inv"]))
    rrh, rrh1 = "rr_hit" in kw, "rr_hit1" in kw
    rrw, rrw1 = "rr_wound" in kw or "twin" in kw, "rr_wound1" in kw
    torrent, lethal, sus, dev = "torrent" in kw, "lethal" in kw, kw.get("sustained"), "dev" in kw
    melta = kw.get("melta", 0) if half else 0
    extra = (kw.get("rapid", 0) if half else 0) + (dfn.alive // 5 if "blast" in kw else 0)
    atts = hits = wounds = through = dealt = 0
    for _ in range(carriers(w, att)):
        n = roll(w["A"], die) + extra
        atts += n
        to_wound = auto = 0
        if torrent:
            to_wound = n
        else:
            for _ in range(n):
                r = die()
                if (rrh and r != 6 and (r == 1 or r < need_h)) or (rrh1 and r == 1):
                    r = die()
                if r == 6:
                    if lethal:
                        auto += 1
                    else:
                        to_wound += 1
                    if sus:
                        to_wound += roll(sus, die)
                elif r != 1 and r >= need_h:
                    to_wound += 1
        hits += to_wound + auto
        normal, crits = auto, 0
        for _ in range(to_wound):
            r = die()
            if (rrw and r < crit_w and (r == 1 or r < need_w)) or (rrw1 and r == 1):
                r = die()
            if r >= crit_w:
                if dev:
                    crits += 1
                else:
                    normal += 1
            elif r != 1 and r >= need_w:
                normal += 1
        wounds += normal + crits
        unsaved = 0
        for _ in range(normal):
            r = dfn.die()
            if r == 1 or r < sv:
                unsaved += 1
        through += unsaved + crits
        for _ in range(unsaved + crits):
            dealt += dfn.take(max(1, roll(w["D"], die) + melta - u["minus"]))
    for k, v in zip(("attacks", "hits", "wounds", "unsaved", "damage"), (atts, hits, wounds, through, dealt)):
        tally[k] += v
    return dealt


def attack_opr(w, att, dfn, opt, tally):
    kw, u, die = w["kw"], dfn.u, att.die
    need = 2 if "reliable" in kw else w["skill"]
    mod = kw.get("hitmod", 0)
    cover = 1 if opt["cover"] and w["kind"] == "ranged" else 0
    atts = hits = through = dealt = 0
    rend, blast, deadly = "rending" in kw, kw.get("blast", 0), kw.get("deadly", 1)
    models = max(1, dfn.alive)
    for _ in range(carriers(w, att)):
        n = roll(w["A"], die)
        atts += n
        for _ in range(n):
            r = die()
            if ("rr_hit" in kw and r != 6 and (r == 1 or r + mod < need)) or ("rr_hit1" in kw and r == 1):
                r = die()
            if r != 6 and (r == 1 or r + mod < need):
                continue
            ap = max(w["AP"], 4) if rend and r == 6 else w["AP"]
            for _ in range(min(blast, models) if blast else 1):
                hits += 1
                b = dfn.die()
                if b == 6 or (b != 1 and b - ap + cover >= u["Sv"]):
                    continue
                through += 1
                dealt += dfn.take(deadly)
    for k, v in zip(("attacks", "hits", "wounds", "unsaved", "damage"), (atts, hits, through, through, dealt)):
        tally[k] += v
    return dealt


def volley(fn, kind, att, dfn, opt, tallies):
    total = 0
    if dfn.alive <= 0:
        return 0
    att_now = Side(att.u)          # all of a unit's weapons fire together, so count carriers once
    att_now.alive = att.alive
    for i, w in enumerate(att.u["weapons"]):
        if w["kind"] == kind and (kind == "melee" or opt["dist"] <= w["range"]) and dfn.alive > 0:
            total += fn(w, att_now, dfn, opt, tallies[i])
    return total


def one_fight(fn, system, a, b, job, stats):
    """Both units take turns on open ground in a straight line. Returns (winner, rounds used, sides)."""
    sides = [Side(a), Side(b)]
    dist, engaged = float(job["dist"]), False
    first = job["first"] if job["first"] in (0, 1) else int(rnd() * 2)
    for rnd_no in range(1, job["rounds"] + 1):
        for who in (first, 1 - first):
            me, foe = sides[who], sides[1 - who]
            u = me.u
            ranges = [w["range"] for w in u["weapons"] if w["kind"] == "ranged"]
            melee = any(w["kind"] == "melee" for w in u["weapons"])
            wants = u["plan"] == "charge" and melee
            charged = False
            still = True
            if not engaged:
                if system == "opr" and wants and dist <= 2 * u["M"]:
                    dist, engaged, charged = 0.0, True, True       # a charge uses the whole activation
                else:
                    target = 1.0 if wants else (max(ranges) if ranges else 1.0)
                    if dist > target:
                        still = False
                        dist = max(target, dist - u["M"])
                    opt = {"dist": dist, "cover": job["cover"], "still": still, "charged": False}
                    stats["dmg"][who]["shooting"] += volley(fn, "ranged", me, foe, opt, stats["tally"][who])
                    if foe.alive <= 0:
                        return who, rnd_no, sides
                    if system == "40k" and wants and dist <= 12 and me.die() + me.die() >= dist - 1:
                        dist, engaged, charged = 0.0, True, True
            if engaged:
                opt = {"dist": 0, "cover": "", "still": False, "charged": charged}
                stats["dmg"][who]["melee"] += volley(fn, "melee", me, foe, opt, stats["tally"][who])
                if foe.alive <= 0:
                    return who, rnd_no, sides
                opt = dict(opt, charged=False)
                stats["dmg"][1 - who]["melee"] += volley(fn, "melee", foe, me, opt, stats["tally"][1 - who])
                if me.alive <= 0:
                    return 1 - who, rnd_no, sides
    return None, job["rounds"], sides


def new_tally(u):
    return [dict(attacks=0, hits=0, wounds=0, unsaved=0, damage=0) for _ in u["weapons"]]


def tally_out(u, t, n):
    return [dict(name=w["name"], kind=w["kind"], **{k: round(v / n, 3) for k, v in x.items()}) for w, x in zip(u["weapons"], t) if x["attacks"]]


def spread(vals, n):
    vals = sorted(vals)
    pick = lambda q: vals[min(n - 1, int(q * n))]
    return {"mean": round(sum(vals) / n, 3), "low": pick(.1), "median": pick(.5), "high": pick(.9)}


def hist(vals, n, top):
    c = [0] * (top + 1)
    for v in vals:
        c[v] += 1
    return [round(x / n, 5) for x in c]


def simulate(job, progress=lambda p: None):
    if job.get("system") == "hh":
        t0 = time.time()
        try:
            return hh.run_job(job, hh.load(job["ref"]) if isinstance(job.get("ref"), str) else job["ref"], spread, hist, lambda: time.time() - t0 > TIME_LIMIT, progress)
        except hh.Bad as e:
            raise Bad(str(e))
    system = "opr" if job.get("system") == "opr" else "40k"
    mode = job.get("mode") if job.get("mode") in ("shoot", "melee", "fight") else "shoot"
    unknown = set()
    a, b = parse_unit(job.get("a"), system, "Attacker", unknown), parse_unit(job.get("b"), system, "Defender", unknown)
    luck = hh.curse(job, a, b)
    cover = job.get("cover") if job.get("cover") in ("save", "hit") else ""
    n = num(job.get("iterations"), "number of battles", 100, 10 ** 6, 5000) if len(str(job.get("iterations", ""))) <= 3 else int(job["iterations"])
    n = max(100, min(MAX_ITER, n))
    j = {"dist": num(job.get("distance"), "distance", 0, 100, 12), "rounds": num(job.get("rounds"), "rounds", 1, 12, 5),
         "cover": cover, "first": {"a": 0, "b": 1}.get(job.get("first"), -1)}
    if job.get("seed") is not None:
        random.seed(int(job["seed"]))
    fn = attack_opr if system == "opr" else attack_40k
    out = {"system": system, "brendan": luck, "mode": mode, "a": a["name"], "b": b["name"], "ignored": sorted(unknown)}
    t0, step, done = time.time(), max(25, n // 100), 0
    if mode != "fight":
        kind = "melee" if mode == "melee" else "ranged"
        ws = [w for w in a["weapons"] if w["kind"] == kind]
        if not ws:
            raise Bad("%s has no %s weapons" % (a["name"], kind))
        if kind == "ranged" and all(w["range"] < j["dist"] for w in ws):
            raise Bad("Nothing %s has can reach %d inches" % (a["name"], j["dist"]))
        opt = {"dist": j["dist"], "cover": cover, "still": bool(job.get("still")), "charged": bool(job.get("charged"))}
        tl, dmg, dead = new_tally(a), [], []
        for i in range(n):
            s = Side(b)
            dmg.append(volley(fn, kind, Side(a), s, opt, tl))
            dead.append(b["models"] - s.alive)
            done += 1
            if done % step == 0:
                progress(done / n)
                if time.time() - t0 > TIME_LIMIT:
                    break
        out.update(n=done, damage=spread(dmg, done), killed=spread(dead, done), wipe=round(sum(1 for x in dead if x == b["models"]) / done, 5),
                   killed_hist=hist(dead, done, b["models"]), weapons=tally_out(a, tl, done))
        if a["points"] and b["points"]:
            out["points_killed"] = round(b["points"] * out["damage"]["mean"] / (b["models"] * b["W"]), 1)
            out["return_pct"] = round(100 * out["points_killed"] / a["points"], 1)
        return out
    if not a["weapons"] and not b["weapons"]:
        raise Bad("Neither unit has a weapon")
    stats = {"tally": [new_tally(a), new_tally(b)], "dmg": [dict(shooting=0, melee=0), dict(shooting=0, melee=0)]}
    wins, rounds, left = [0, 0, 0], [], ([], [])
    ended = [0] * (j["rounds"] + 1)
    for i in range(n):
        w, r, sides = one_fight(fn, system, a, b, j, stats)
        wins[2 if w is None else w] += 1
        if w is not None:
            ended[r] += 1
        rounds.append(r)
        left[0].append(sides[0].alive)
        left[1].append(sides[1].alive)
        done += 1
        if done % step == 0:
            progress(done / n)
            if time.time() - t0 > TIME_LIMIT:
                break
    out.update(n=done, win_a=round(wins[0] / done, 5), win_b=round(wins[1] / done, 5), neither=round(wins[2] / done, 5),
               margin=round(196 * math.sqrt(.25 / done), 2), rounds=spread(rounds, done), ended=[round(x / done, 5) for x in ended[1:]],
               left_a=spread(left[0], done), left_b=spread(left[1], done),
               left_a_hist=hist(left[0], done, a["models"]), left_b_hist=hist(left[1], done, b["models"]),
               dmg_a={k: round(v / done, 2) for k, v in stats["dmg"][0].items()},
               dmg_b={k: round(v / done, 2) for k, v in stats["dmg"][1].items()},
               weapons_a=tally_out(a, stats["tally"][0], done), weapons_b=tally_out(b, stats["tally"][1], done))
    return out


def main():
    emit = lambda o: print(json.dumps(o), flush=True)
    try:
        job = json.loads(sys.stdin.read(200000))
        if not isinstance(job, dict):
            raise Bad("bad request")
        emit({"result": simulate(job, lambda p: emit({"p": round(p, 3)}))})
    except (Bad, ValueError, TypeError, AttributeError) as e:
        emit({"error": str(e) if isinstance(e, Bad) else "Those stats could not be read (%s)" % type(e).__name__})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
