"""web.py - what server.py answers at home, answered inside the visitor's own browser. Nothing here sends anything anywhere."""
import json
import re

import hh
import sim

REFS = {}       # game id -> catalogue


class Bad(ValueError):
    pass


def number(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else hh.to_int(v)


def clean(ref):
    """The file comes from wherever the visitor got it, so numbers are made numbers and ids plain before the page shows them."""
    if not isinstance(ref, dict) or ref.get("format") != "rules-lab-reference":
        raise Bad("That is not a Rules Lab reference file. Download it from the Reference page of your own Rules Lab.")
    if ref.get("v") != 1:
        raise Bad("That file was made by a newer Rules Lab than this page. Reload the page and try again.")
    if not re.fullmatch(r"[0-9a-f]{12}", str(ref["game"]["id"])) or ref["game"]["dice"] not in ("hh", "40k", "opr", "none"):
        raise Bad("That file is damaged.")
    ref["game"] = {"id": ref["game"]["id"], "name": str(ref["game"]["name"])[:60], "dice": ref["game"]["dice"]}
    costs = lambda ps: [p.update(cost=number(p.get("cost", 0))) for p in ps]
    for b in ref["books"]:
        if not re.fullmatch(r"[0-9a-z]{1,24}", str(b["id"])):
            raise Bad("That file is damaged.")
        for u in b["units"]:
            u.update(page=number(u["page"]), points=number(u["points"]))
            for t in u["types"]:
                t["n"] = number(t["n"])
            for x in u["extra"]:
                x.update(max=number(x["max"]), points=number(x["points"]))
            for g in u["gear"]:
                g["count"] = number(g["count"])
            for o in u["options"]:
                costs(o.get("pick") or [])
                if "cost" in o:
                    o["cost"] = number(o["cost"])
        for w in b["weapons"]:
            w.update(page=number(w["page"]), kind="melee" if w["kind"] == "melee" else "ranged")
        for l in b["lists"].values():
            costs(l)
    for x in ref["rules"]:
        x["sim"] = x["sim"] if x.get("sim") in ("yes", "no", "quiet", "yours") else ""
    ref["errata"] = {k: number((ref.get("errata") or {}).get(k, 0)) for k in ("applied", "check")}
    return ref


def load(text):
    """-> the cleaned file and the units for the menus, as JSON."""
    try:
        ref = clean(json.loads(text))
        cat = hh.from_reference(ref) if ref["game"]["dice"] == "hh" else None
        units = hh.unit_list(cat, ref["game"]["id"]) if cat else []
    except Bad:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        raise Bad("That file is damaged or cut off. Download it again.")
    REFS[ref["game"]["id"]] = cat
    return json.dumps({"ref": ref, "sheets": units})


def drop(gid):
    REFS.pop(gid, None)


def owner(bid):
    cat = next((c for c in REFS.values() if c and bid in c.books), None)
    if not cat:
        raise Bad("Load your reference file first.")
    return cat


def loadout(text):
    d = json.loads(text)
    return json.dumps(hh.unit_card(owner(str(d.get("bid"))), d))


def run(text, progress):
    job = json.loads(text)
    if job.get("system") == "hh":
        job["ref"] = owner(str((job.get("a") or {}).get("bid")))
    return json.dumps(sim.simulate(job, lambda p: progress(round(p, 3))))


def call(op, text, progress):
    """-> JSON {"ok": ...} or {"error": ...}"""
    try:
        got = {"load": load, "loadout": loadout, "drop": drop}[op](text) if op != "run" else run(text, progress)
        return '{"ok":%s}' % (got or "true")
    except (Bad, hh.Bad, sim.Bad) as e:
        return json.dumps({"error": str(e)})
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        return json.dumps({"error": "Those numbers could not be read (%s)" % type(e).__name__})
