"""sheets.py - reads Horus Heresy unit pages and weapon tables out of a PDF by where each word sits on the page.

Plain code, no model. Nothing is guessed: a cell that is not printed stays empty, and an option whose wording is not
understood is kept as text and marked, so the simulator can say it was left out.
"""
import html
import re
import shutil
import subprocess

STATS = ["M", "WS", "BS", "S", "T", "W", "I", "A", "LD", "CL", "WP", "IN", "SAV", "INV"]
FIX = {"SAY": "SAV", "s": "S", "w": "W", "ws": "WS", "l": "I", "1": "I", "|": "I", "lN": "IN", "ID": "LD", "Ws": "WS", "Bs": "BS", "bs": "BS", "SAv": "SAV", "a": "A", "WF": "WP", "Cl": "CL", "CI": "CL", "Ld": "LD", "Wil": "WP", "Int": "IN", "Sv": "SAV", "Inv": "INV"}


VERSION = 5         # raise it when the parser improves: every book is then read again


def read_words(pdf, limits=None, total=0, tick=lambda done: None):
    """[(width, height, [[x0, y0, x1, y1, word], ...]), ...] one entry per page. In steps when the page count is known."""
    if total > 40:
        out = []
        for a in range(1, total + 1, 40):
            out += _words(pdf, limits, ["-f", str(a), "-l", str(min(total, a + 39))])
            tick(min(total, a + 39))
        return out
    return _words(pdf, limits, [])


def _words(pdf, limits, span):
    exe = shutil.which("pdftotext")
    if not exe:
        raise RuntimeError("PDF reading is not installed on the server (poppler-utils)")
    r = subprocess.run([exe, "-bbox", "-enc", "UTF-8", "-q"] + span + [pdf, "-"], capture_output=True, timeout=900, preexec_fn=limits)
    out = []
    for l in r.stdout.decode("utf-8", "replace").split("\n"):
        m = re.search(r'<page width="([\d.]+)" height="([\d.]+)"', l)
        if m:
            out.append((float(m[1]), float(m[2]), []))
            continue
        m = re.search(r'<word xMin="([\d.-]+)" yMin="([\d.-]+)" xMax="([\d.-]+)" yMax="([\d.-]+)">(.*?)</word>', l)
        if m and out and (re.search(r"[A-Za-z0-9\u2022]", m[5]) or re.fullmatch(r"[-\u2013\u2014]+|\.{2,}|\u00b7|\*|\+", html.unescape(m[5]))) and "\\" not in m[5]:
            out[-1][2].append([float(x) for x in m.groups()[:4]] + [html.unescape(m[5])])
    return out


# ---------------------------------------------------------------- words -> rows
def rows(ws, tol=4.5):
    out = []
    for w in sorted(ws, key=lambda q: ((q[1] + q[3]) / 2, q[0])):
        c = (w[1] + w[3]) / 2
        for r in out[-6:]:
            if abs(r[0] - c) <= tol:
                r[1].append(w)
                break
        else:
            out.append([c, [w]])
    for r in out:
        r[1].sort(key=lambda q: q[0])
    return out


def text(r):
    return " ".join(w[4] for w in r[1])


def tidy(t):
    t = re.sub(r"\s+", " ", str(t).replace("\u2019", "'").replace("\u2018", "'")).strip()
    t = re.sub(r"\b[CG]am(bi|bat)\b", lambda m: "Com" + m[1], t).replace("Cambi-", "Combi-").replace("cambi-", "combi-")
    for a, b in (("flame r", "flamer"), ("as cannon", "ascannon"), ("W Eapons", "Weapons"), ("P Intle", "Pintle"), ("C Ybertheurgic", "Cybertheurgic")):
        t = re.sub(r"%s\b" % a, b, t)
    t = re.sub(r"\bof(?=[A-Z])", "of ", t)
    t = re.sub(r"\bof(?=(?:lightning|jump|power|force|falax)\b)", "of ", t)
    t = re.sub(r"(?<![A-Za-z])[}\]](?=[a-zA-Z]{2})", "J", re.sub(r"\b0(?=[A-Z]{3})", "O", t))
    return re.sub(r"\bPrag grenades", "Frag grenades", re.sub(r"\blf\b", "If", t))


MOUNT = re.compile(r"\b(?:(?:hull|sponson|turret|pintle|centreline|arm|carapace|torso|dorsal|co-?axial)(?:\s*\([^)]*\))?\s+mounted|hull\s*\([^)]*\))\s*", re.I)


def key(name):
    """One spelling per item: 'Two Sponson Mounted heavy bolters', 'Heavy bolter' -> 'heavy bolter'."""
    t = MOUNT.sub("", tidy(name)).lower().replace("-", " ")
    t = re.sub(r"^(?:the|an?|one|two|three|four|six)\s+", "", re.sub(r"[^a-z0-9 ()]", "", t).strip())
    t = re.sub(r"^(?:pair of|paired|pair)\s+", "pair of ", t)
    return re.sub(r"\s+", "", re.sub(r"(?<=[a-z]{3})(?<!s)s\b", "", t))


def list_key(name):
    return re.sub(r"mounted|[^a-z]", "", name.lower())


NUMS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10}


def cell(v):
    v = str(v).strip().lstrip(".").replace("O", "0").replace("l", "1").replace("\u2013", "-").replace("\u2014", "-")
    v = re.sub(r"^[Ss](?=\+|$)", "5", v)
    m = re.fullmatch(r"\+?(\d{1,2})\+?|-", v)
    return v if m else ""


# ---------------------------------------------------------------- one unit page
def stat_table(rs):
    """Finds the characteristics header and the rows under it -> [{"name", "stats"}], index of the first row after."""
    for i, r in enumerate(rs):
        toks = [(FIX.get(w[4].strip("|"), w[4]), (w[0] + w[2]) / 2) for w in r[1]]
        hit = [(t, x) for t, x in toks if t in STATS]
        if len(hit) >= 9 and len(hit) >= len(toks) * .7:
            heads, used = [], 0
            for t, x in hit:        # keep them in printed order: S and I are easily misread
                k = next((k for k in range(used, 14) if STATS[k] == t), None)
                if k is not None:
                    heads.append((k, x))
                    used = k + 1
            pos = {k: x for k, x in heads}
            for k in range(14):       # fill in a header the scan lost, from its neighbours
                if k not in pos:
                    a = max((j for j in pos if j < k), default=None)
                    b = min((j for j in pos if j > k), default=None)
                    if a is not None and b is not None:
                        pos[k] = pos[a] + (pos[b] - pos[a]) * (k - a) / (b - a)
            left, out, j, above = min(pos.values()) - 9, [], i + 1, ""
            while j < len(rs) and len(out) < 8:
                name = tidy(" ".join(w[4] for w in rs[j][1] if w[2] < left + 4))
                vals = [w for w in rs[j][1] if w[2] >= left + 4]
                st = {}
                for w in vals:
                    c = (w[0] + w[2]) / 2
                    k = min(pos, key=lambda q: abs(pos[q] - c))
                    v = "10" if STATS[k] in ("LD", "CL", "WP", "IN") and w[4] in ("ro", "W", "ID") else cell(w[4])       # how the scan reads a 10 now and then
                    if abs(pos[k] - c) < 13 and v:
                        st[STATS[k]] = v
                if len(st) >= 7:
                    out.append({"name": tidy(above + " " + name) if above else name, "stats": st})
                    above = ""
                elif out and not above and not vals and re.fullmatch(r"[A-Z][\w' -]{3,30}", name) and j + 1 < len(rs) and rs[j + 1][0] - rs[j][0] < 15 and sum(1 for w in rs[j + 1][1] if w[2] >= left + 4 and cell(w[4])) >= 7:
                    above = name            # a long name printed over two lines
                elif out or j > i + 4:
                    break
                j += 1
            if out:
                return out, j, False
    for i, r in enumerate(rs):       # vehicles: M BS | Front Side Rear | HP | Capacity; Knights: M WS BS S | Front Rear | I A HP
        t = [w[4] for w in r[1]]
        if "Front" in t and "Rear" in t and len(t) < 16:
            pos, near = {}, rs[max(0, i - 2):i + 2]
            knight = "Side" not in t and any(w[4].lower() == "ws" for q in near for w in q[1])
            heads = {"Front": "F", "Side": "Sd", "Rear": "R", "HP": "HP", "M": "M", "BS": "BS", "Capacity": "TC"}
            if knight:
                heads.update({"ws": "WS", "WS": "WS", "s": "S", "S": "S", "A": "A", "I": "I"})
            for q in near:
                for w in q[1]:
                    n = heads.get(w[4])
                    if n:
                        pos.setdefault(n, (w[0] + w[2]) / 2)
            if knight and "A" in pos and "I" not in pos:
                pos["I"] = pos["A"] - 26
            out, j = [], i + 1
            while j < len(rs) and j < i + 6:
                st = {}
                for w in rs[j][1]:
                    c = (w[0] + w[2]) / 2
                    k = min(pos, key=lambda q: abs(pos[q] - c))
                    if abs(pos[k] - c) < 15 and cell(w[4]):
                        st[k] = cell(w[4])
                if "F" in st and ("HP" in st or knight and len(st) >= 6):
                    if knight and "R" in st:
                        st["Sd"] = st["R"]              # hits on a Knight's side count against its rear
                    out.append({"name": tidy(" ".join(w[4] for w in rs[j][1] if w[2] < min(pos.values()) - 8)), "stats": st})
                elif out:
                    break
                j += 1
            if out:
                return out, j, True
    return [], 0, False


HEADS = ("WARGEAR", "SPECIAL RULES", "TYPE", "TRAITS", "OPTIONS", "ACCESS POINTS")


def bullets(lines):
    """Joins wrapped lines; '-' lines stay attached to their bullet, separated by newlines."""
    out = []
    for t in lines:
        t = tidy(t)
        if re.match(r"[\u2022\u00b7*]\s*\S", t):
            out.append(t[1:].strip())
        elif re.match(r"[-\u2013\u2014]\s*\S", t) and out:
            out[-1] += "\n" + t[1:].strip()
        elif out and t not in ("\u2022",):
            out[-1] += " " + t
        elif t and t != "\u2022":
            out.append(t)
    return [trim(re.sub(r"\s*\.{3,}\s*", " ... ", x).strip()) for x in out if len(x) > 1]


def trim(t):
    """The last option can run into whatever is printed under it: a priced line ends at its price, a sentence at its full stop."""
    head, *subs = t.split("\n")
    subs = [re.sub(r"((?:\+\s*\w{1,3}\s*Points?(?:\s+(?:per|each)\s*\w*)?|\bFree)\b).*$", r"\1", x) for x in subs]
    if not subs:
        m = re.match(r"(.{25,}?(?:Points?|Points per \w+|Free|list|for (?:it|them)|selected|each))\.\s+[A-Z]", head)
        head = m[1] + "." if m else head
    return "\n".join([head] + [x for x in subs if x])


def composition(t):
    """'1 SERGEANT, 9 LEGIONARIES' -> [(1, 'SERGEANT'), (9, 'LEGIONARIES')]"""
    t = re.sub(r"\b[A-Za-z']*[A-Z]{3}[A-Za-z']*|\bREcoN\b", lambda m: m[0].upper(), t)        # fIREDRAKE
    t = re.sub(r"(^|,)\s*[Il|](?= [A-Z]{2})", r"\1 1", re.sub(r"(^|,)\s*[Il]O(?= [A-Z]{2})", r"\1 10", t))        # a scanned 1 is often an I
    return [(int(n), tidy(x).strip(" ,.")) for n, x in re.findall(r"(\d{1,2})\s+([A-Z][A-Z' \-]+?)(?=,|\s+AND\s+\d|$)", t)]


def stem(t):
    t = re.sub(r"[^a-z ]", "", tidy(t).lower().replace("-", " ")).strip()
    return re.sub(r"(?:ies|y)$", "i", re.sub(r"(?<!s)s$", "", t)) if not t.endswith("ies") else t[:-3] + "i"


def unit_page(page):
    w, h, ws = page
    rs = rows([q for q in ws if q[4].strip()])
    ci = next((i for i, r in enumerate(rs) if re.search(r"UNIT COMPOS", text(r))), None)
    if ci is None:
        return None
    comp = text(rs[ci])
    if any(re.search(r"EXAMPLE .*PROFILE|find an example of a Unit Profile", text(r)) for r in rs[:ci]):
        return None
    pts = re.search(r"(\d{2,4})\s*Points", " ".join(text(r) for r in rs[max(0, ci - 4):ci + 3]))
    k = ci + 1
    comp = re.sub(r"\s*(?:\d{2,4}|no)\s*Points.*", "", re.split(r"UNIT COMPOS\w*\W*", comp, maxsplit=1)[-1]).strip()
    while k < len(rs) and k < ci + 3 and re.fullmatch(r"[A-Z0-9 ,'\-]{4,}(?:\s*\d{2,4} Points)?", text(rs[k])) and not text(rs[k]).startswith("M "):
        comp += " " + re.sub(r"\s*\d{2,4}\s*Points.*", "", text(rs[k]))
        k += 1
    title, hs = "", sorted(q[3] - q[1] for q in ws)
    tall = min(9.0, hs[len(hs) // 2] * 1.1) if hs else 9.0
    for r in reversed(rs[max(0, ci - 5):ci]):
        big = [q for q in r[1] if q[3] - q[1] >= tall and re.search(r"[A-Za-z]{2}", q[4])]
        t = tidy(re.sub(r"\d{2,4} Points", "", " ".join(q[4] for q in big)))
        if t.upper() == t and len(re.sub(r"[^A-Z]", "", t)) >= 4:
            title = re.sub(r"^(?:\W|\b[A-Z]\b(?! [A-Z]\b)|\d+\b)+\s*|\s+\W+$", "", t)
            break
    extra = []
    for r in rs[ci + 1:ci + 5]:
        m = re.search(r"up to (\d+) additional (.+?) at\s*\+?\s*(\d+)\s*Points", tidy(text(r)))
        if m:
            extra.append({"max": int(m[1]), "type": m[2], "points": int(m[3])})
    types, after, vehicle = stat_table(rs)
    if not types:
        return None
    y0 = rs[after - 1][0]
    body = [q for q in ws if (q[1] + q[3]) / 2 > y0 + 3 and q[4].strip()]
    top = next((r[0] for r in rows(body) if re.match(r"WARGEAR\b", text(r))), y0)
    body = [q for q in body if (q[1] + q[3]) / 2 > top - 4]
    seen, end = set(), 1e9
    for x0, x1 in ((0, w * .47), (w * .47, w)):
        for q in rows([q for q in body if x0 <= q[0] < x1]):
            t = tidy(text(q))
            if t in ("WARGEAR", "SPECIAL RULES"):
                if (t in seen or t == "WARGEAR" and seen) and q[0] > top + 25:
                    end = min(end, q[0])
                seen.add(t)
            elif re.match(r"(?:Ranged|Melee) Weapons?\b.*AP\b", t):
                end = min(end, q[0])
    opts_at = next((q[0] for q in rows([q for q in body if q[0] < w * .47]) if tidy(text(q)) == "OPTIONS"), None)
    if opts_at:
        for q in rows(body):
            if q[0] > opts_at + 10 and re.fullmatch(r"(?:SPECIAL RULES|WARGEAR|PSYCHIC .*|GAMBITS?)", tidy(text(q))):
                end = min(end, q[0])
    body = [q for q in body if (q[1] + q[3]) / 2 < end - 3]
    mid = min((sum(1 for q in body if q[0] < x < q[2]), abs(x - w / 2), x) for x in [w * f / 200 for f in range(86, 115)])[2]
    sec, cur, opts_done = {}, None, False
    for side in (0, 1):
        cur = "OPTIONS" if side and "OPTIONS" in sec else None
        side_rows = rows([q for q in body if (q[0] >= mid) == bool(side)])
        opt_y = next((r[0] for r in rows([q for q in body if q[0] < mid]) if text(r).strip() == "OPTIONS"), None)
        for r in side_rows:
            t = tidy(text(r))
            hd = next((x for x in HEADS if t == x), None)
            if side and opt_y and r[0] > opt_y - 3 and cur in ("SPECIAL RULES", "TYPE", "TRAITS", None) and not hd:
                cur = "OPTIONS"
            if hd == "SPECIAL RULES" and "OPTIONS" in sec and opt_y and r[0] > opt_y or hd is None and re.fullmatch(r"(?:Ranged|Melee) Weapons?\b.*AP\b.*", t):
                break               # past the options: full text of the unit's own rules and weapons
            if hd:
                cur = hd
                sec.setdefault(cur, [])
            elif cur:
                sec.setdefault(cur, []).append(t)
    names = [x["name"] for x in types]
    comps = composition(comp)
    for x in types:
        x["n"] = next((n for n, c in comps if stem(c) == stem(x["name"])), 0)
    left_over = [(n, c) for n, c in comps if not any(stem(c) == stem(x["name"]) for x in types)]
    for n, c in left_over:
        free = [x for x in types if not x["n"]]
        if free:
            best = max(free, key=lambda x: len(set(stem(c).split()) & set(stem(x["name"]).split())))
            best["n"] = n
    if len(types) == 1 and not types[0]["n"]:
        types[0]["n"] = 1
    gear, own, lines, part, parts = [], None, [], [], []
    for b in sec.get("WARGEAR", []):                # two bullets on one line
        lines += [x if k == 0 else "\u2022 " + x for k, x in enumerate(re.split(r"\s+\u2022\s*", b))]
    for b in lines:                                 # 'Legionary' above the wargear only a Legionary has
        t = next((n for n in names if len(names) > 1 and stem(n) == stem(re.sub(r"[^A-Za-z -]", "", b))), None)
        if t:
            parts.append((own, part))
            own, part = t, []
        else:
            part.append(b)
    parts.append((own, part))
    for own, part in parts:
        for b in bullets(part):
            m = re.match(r"(.+?)\s*\(([^)]*?)\s*only\)$", b)
            n = re.match(r"(One|Two|Three|Four)\s+(?!pair)", b, re.I)
            if len(b) < 90:
                gear.append({"name": m[1] if m else b, "who": [z.strip() for z in re.split(r",| and ", m[2])] if m else [own] if own else [], "count": NUMS[n[1].lower()] if n else 1})
    return {"title": re.sub(r"(?<=[A-Z])\.(?=[A-Z]{2})", "", re.sub(r"(?<=[A-Z])0(?=[A-Z])|(?<=[A-Z]{2})0", "O", title or re.sub(r"^\W+", "", names[0]))), "points": int(pts[1]) if pts else 0, "vehicle": vehicle, "types": types, "extra": extra,
            "gear": gear, "rules": bullets(sec.get("SPECIAL RULES", [])), "type_line": bullets(sec.get("TYPE", [])),
            "traits": bullets(sec.get("TRAITS", [])), "options": group_arms([parse_option(o) for o in bullets(sec.get("OPTIONS", [])) if len(o) > 12])}


# ---------------------------------------------------------------- the words of one option
COST = re.compile(r"\s*(?:\.{2,3})?\s*(?:at a cost of\s+|for\s+)?(?:\+?\s*(\d+|S|l0|lO|l)\s*Points?(?:\s+(?:per|each)(?:\s+\w+)?)?|(?:for\s+)?Free)\.?\s*$", re.I)


def split_cost(t):
    m = COST.search(t)
    if not m:
        return t.strip(" .:"), 0
    n = {"S": "5", "l0": "10", "lO": "10", "l": "1"}.get(m[1] or "0", m[1] or "0")
    return t[:m.start()].strip(" .:"), int(n)


def things(t):
    """'one laspistol and one charnabal sabre' -> ['laspistol', 'charnabal sabre']"""
    out = []
    t = re.sub(r"\(([^)]*)\)", lambda m: "(" + m[1].replace(",", "/") + ")", t)
    for x in re.split(r"\s*,\s*(?:and\s+)?|\s+and/or\s+|\s+and\s+(?=an?\b|one\b|two\b|its\b|their\b)|\s+and\s+", t):
        m = re.match(r"(one pair of|pair of|two|three|one|an?|its|their|both)\s+(.+)", x.strip(), re.I)
        n = {"two": 2, "three": 3, "both": 2}.get(m[1].lower(), 1) if m else 1
        out += [tidy((("Pair of " if "pair" in m[1].lower() else "") + m[2]) if m else x).strip(" .:")] * n
    return [x for x in out if x]


def choices(t):
    """What can be picked -> [{"add": [...], "cost"} or {"list": name, "cost"}]"""
    head, *subs = t.split("\n")
    out = []
    head = re.sub(r",?\s*(?:or\s+)?(?:one|any|up to two|two) (?:or more )?(?:of (?:each of )?)?the following(?: options?)?(?: selected for (?:it|them))?\s*:?\s*$", "", head.strip()).strip(" ,")
    head = re.sub(r"\s+or$", "", head)
    parts = [x for x in re.split(r"\s*,?\s+or\s+(?=one\b|an?\b|two\b|any\b)|(?<=Points)\s*,\s*(?=one\b|two\b)|(?<=list)\s*,\s*(?=one\b|two\b)|,\s*(?=one item)", head) if x.strip()] + subs
    for p in parts:
        p = re.sub(r"^\W*(?:up to )?(?:one |two )?(?:of (?:each of )?)?th\S{1,2}\s?following(?: options| Psychic Disciplines)*\W*", "", p, flags=re.I)
        name, cost = split_cost(p)
        up = re.match(r"up to (two|three|four|six) (.+)", name, re.I)
        if up and "from the" not in name:       # up to two missiles, each at the price
            each = bool(re.search(r"\beach\b", p))
            for k in range(1, NUMS[up[1].lower()] + 1):
                out.append({"add": [tidy(re.sub(r"(?<!s)s$", "", re.sub(r"-\s+", "-", up[2])))] * k, "cost": cost * k if each else cost})
            continue
        m = re.search(r"(?:^|\b(?:items?|weapons?)(?: each)? )from the (.+?) list", name, re.I)
        if m:
            out.append({"list": tidy(m[1]), "cost": cost})
        elif name and not re.fullmatch(r"(?:one of )?the following", name, re.I):
            out.append({"add": things(name), "cost": cost})
    return out


def a_all(t):
    return bool(re.match(r"\W*(?:All|Every) ", t.strip()))


def parse_option(t):
    """One bullet from OPTIONS. "ok" is False when its wording is not one the simulator can apply."""
    o = {"text": t.replace("\n", "\n- "), "ok": False}
    s = t.strip()
    s = re.sub(r"^[\u2022\-*\s]+", "", s)
    s = re.split(r"\W*This option may not", s)[0]
    if "\n" not in s:
        s = re.sub(r"(Points?|Free)[^\w\s(]\W+.*$", r"\1", s)
    s = re.sub(r"(?<=[\w.])[':~*;\s]+$", "", s)
    two = re.search(r"\bmust have two options from the following list selected for it", s)
    if two:                             # both arms of a Knight
        s = s[:two.start()] + "must have one of the following selected for it" + s[two.end():]
    loose = re.match(r"(Any|Each|One or more|One) of (?:this Model's|its) (.+?) may be exchanged for", s)
    if loose:
        s = "This Model may have its %s exchanged for%s" % (loose[2], s[loose.end():])
    s = re.sub(r"((?:one |two |three )?)(Hull \(\w+\)) and ((?:one |two |three )?)(Hull \(\w+\)) Mounted ([\w -]+?)(?=\s+(?:exchanged|for\b|\.{2,})|\s*$|\n)", r"\1\2 Mounted \5 and \3\4 Mounted \5", s, flags=re.I | re.M)
    s = re.sub(r"This Model may have one of the following selected for it, if an option is selected from this list, then the Model loses one (.+?) and one (.+?):", r"This Model may have its \1 and its \2 exchanged for one of the following:", s)
    s = re.sub(r" list and any items from the ", " list or one item from the ", s)
    up = re.match(r"One (?:\S+(?: in this Unit| per Unit)) may be upgraded to an? (.+?) for \+\s?(\d+) Points", s)
    if up:
        o.update(ok=True, kind="promote", to=up[1], cost=int(up[2]), who="", limit=1, needs=[], pick=[])
        return o
    without = re.match(r"If no item from the (.+?) list is selected for this Model, then one of the following options may be selected for it", s)
    if without:
        o["lacks"] = without[1]
        s = "This Model may have one of the following selected for it" + s[without.end():]
    own = re.match(r"(.+? may) have one of the following(?: options)? selected for it:\s*\n(Have its .*)$", s, re.S)
    if own:
        s = own[1] + " have its item exchanged for one of the following:\nX"
    s = re.sub(r"^Both of this Model's (.+?) may be exchanged for", r"This Model may have its \1 exchanged for", s)
    s = re.sub(r"\bmay exchange its (.+?) for\b", r"may have its \1 exchanged for", s)
    s = re.sub(r"\bmay be given (.+?) for\b", r"may have \1 selected for it for", s)
    s = re.sub(r"^(The .+? in this Unit) have\b", r"\1 may have", s)
    m = re.match(r"If the (.+?) in this Unit has had its (.+?) exchanged for (.+?), it may have", s, re.I)
    if m:
        s = "The %s whose %s has been exchanged for %s may have%s" % (m[1], m[2], m[3], s[m.end():])
    if re.match(r"If\b", s):
        return o                    # depends on the rest of the army
    s = re.sub(r"\b(?:up to )?(two|four|three|six) (of each of the following|items? from)", r"one \2", s)
    m = re.match(r"For every (\w+) (?:Models|\w[\w' -]*?) in (?:this|the) Unit,?\s*(?:up to )?(one|two|three|a|\d) (.+?)(?= (?:in this Unit )?(?:may|must)\b)", s, re.I)
    if m:
        o.update(per=NUMS.get(m[1].lower(), 5), limit=NUMS.get(m[2].lower(), 1), who=m[3])
    else:
        m = re.match(r"(The|Any|One|Up to (\w+)|Two|Three|This|Each|All|Every)\s+(.+?)(?= (?:may|must)\b)", s, re.I)
        if not m:
            return o
        a = m[1].lower()
        o.update(limit=NUMS.get(m[2].lower(), 1) if m[2] else NUMS.get(a, 0) if a in ("one", "two", "three") else 0, who=m[3])      # 0 = no limit
    who = re.sub(r"\s+in (?:this|the) Unit\b", "", o["who"])
    c = re.search(r"\s+(?:whose\s+(.+?)\s+(?:has|have) been exchanged for (.+)|with (?:an? |one |the )?(.+)|that (?:has|have) (?:an? |one )?(.+))$", who)
    o["needs"] = []
    if c:
        who, o["needs"] = who[:c.start()], things(c[2] or c[3] or c[4])
    o["who"] = "" if re.fullmatch(r"(?:Models?|this Model)", who.strip(), re.I) else who.strip()
    rest = s[m.end():]
    rest = re.sub(r"^\s*(?:in this Unit )?(?:may|must) (?:each |also |instead )*have\s+", "", rest)
    x = re.search(r"^(.*?)\s+(?:each )?(?:be )?exchanged for\s+(.*)$", rest, re.S)
    if x:
        lost = re.sub(r"^both (?=its|their)", "", x[1].strip())
        alts = re.split(r",?\s+or\s+(?:its|their)\s+", lost.rstrip(" ,"))
        if len(alts) > 1:
            o["alts"] = [things(re.sub(r"^(?:its|their|the)\s+", "", y)) for y in alts]
        lost = re.sub(r"^(?:one or (?:both|more) of )", "", re.sub(r"^(?:its|their|the)\s+", "", lost))
        either = "and/or" in lost
        o.update(kind="swap", either=either, any_of=bool(re.match(r"one or (?:both|more) of", re.sub(r"^(?:its|their)\s+", "", x[1].strip()))), drop=things(lost), pick=choices(x[2]))
        if either:                      # each of the two may be swapped on its own
            o["drop"] = [y for y in o["drop"]]
    else:
        y = re.search(r"^(.*?)\s*(?:each )?selected for (?:it|them|that Model|each|its [\w() -]+?(?= at\b))\b(.*)$", rest, re.S)
        if not y:
            return o
        tail = y[2].strip(" .:")
        body = y[1].strip()
        many = bool(re.match(r"any (?:number|of|items)", body))
        if tail.startswith(("for", "at a cost")) or tail.startswith("\n") or re.match(r"[:\n]", y[2].strip(" ")):
            body = re.sub(r"(?:one|any|up to two) of the following\s*$", "", body).strip() + ("" if tail.startswith("\n") else " ") + y[2].strip(" :").lstrip()
        o.update(kind="add", many=many, pick=choices(re.sub(r"^(?:any (?:number of )?(?:the following|items?)?\s*)", "", body)))
    if own:                             # each line is its own exchange
        o.update(drop=["-"], either=False, any_of=False, pick=[])
        for l in own[2].split("\n"):
            n, c = split_cost(l)
            z = re.match(r"(?:Have|have) (?:its|their) (.+?),? exchanged for (.+)$", n)
            for a in re.split(r",?\s+or\s+(?:its|their)\s+", z[1].rstrip(" ,")) if z else []:
                o["pick"].append({"add": things(z[2]), "cost": c, "drop": things(a)})
    if loose and loose[1] == "One":
        o["once"] = True
    if re.match(r"[^:]*\bmust\b", t):
        o["must"] = True
    if o.get("kind") == "add" and re.search(r"may have up to two of the following", t) or two:
        o["cap"] = 2
    if re.search(r"one of each of the following", t):
        o["many"] = True
    if any(re.search(r"\b(?:have its|exchanged)\b", y) for p in o.get("pick", []) for y in p.get("add", [])):
        o["pick"] = []                  # two exchanges in one sentence
    if loose:
        o["singly"] = True              # two combi-bolters may each become something else
    if a_all(t):
        o["all"] = True                 # the whole unit or nobody
        o["flat"] = not re.search(r"Points? (?:per|each)", t)
    o["ok"] = bool(o.get("pick")) and (o["kind"] == "add" or bool(o["drop"]))
    return o


# ---------------------------------------------------------------- weapon tables and item lists
def weapon_tables(page):
    """Every weapon profile printed on a page."""
    rs = rows([q for q in page[2] if q[4].strip()])
    out, i = [], 0
    while i < len(rs):
        t = text(rs[i])
        m = re.match(r"(?:(Ranged|Melee) )?Weapons?\b", t)
        if not m or not re.search(r"AP\b", t):
            i += 1
            continue
        if not m[1]:
            m = {1: "Melee" if re.search(r"\b[I1l]M\b", t) else "Ranged"}
        want = ["R", "FP", "RS", "AP", "D"] if m[1] == "Ranged" else ["IM", "AM", "SM", "AP", "D"]
        pos, seen = {}, 0
        head = []
        for q in rs[i][1][1:]:                      # 'FPRSAP' run together by the scan -> three headings
            g = re.fullmatch(r"(R)?(FP)?(RS)?(AP)?(D)?", q[4])
            parts = [x for x in g.groups() if x] if g else []
            step = (q[2] - q[0]) / max(1, len(parts))
            head += [[q[0] + step * j, q[1], q[0] + step * (j + 1), q[3], x] for j, x in enumerate(parts)] if len(parts) > 1 else [q]
        for q in head:
            tok = "RS" if q[4] in ("S", "s") and want[0] == "R" and "FP" in pos else {"lM": "IM", "1M": "IM", "SPecial": "Special"}.get(q[4], q[4])
            if tok in want and tok not in pos:
                pos[tok] = (q[0] + q[2]) / 2
            elif tok == "Special":
                seen = q[0]
            elif tok == "Traits":
                pos["Traits"] = q[0]
        if len([k for k in want if k in pos]) < 5 or not seen:
            i += 1
            continue
        first, tr = min(pos[k] for k in want), pos.get("Traits", 1e9)
        i += 1
        base, cur, lead, last_y = "", None, "", rs[i - 1][0]
        while i < len(rs):
            r = rs[i]
            if re.match(r"(?:(?:Ranged|Melee) )?Weapons?\b.*AP\b", text(r)) or r[0] - last_y > 34:
                break
            name = tidy(" ".join(q[4] for q in r[1] if (q[0] + q[2]) / 2 < first - 9))
            nums, spec, trait = {}, [], []
            for q in r[1]:
                c = (q[0] + q[2]) / 2
                if c < first - 9:
                    continue
                if q[0] >= tr - 6:
                    trait.append(q[4])
                elif q[0] >= seen - 7:
                    spec.append(q[4])
                else:
                    k = min(want, key=lambda z: abs(pos[z] - c))
                    if abs(pos[k] - c) < 17:
                        nums[k] = (nums.get(k, "") + q[4])
            if len(name) > 45 and not nums or name.isupper() and len(name) > 8 and not nums:
                break
            last_y = r[0]
            if m[1] == "Ranged" and any(q[4] == "Template" and (q[0] + q[2]) / 2 >= first - 24 and q[0] < pos["FP"] for q in r[1]):
                nums["R"] = "Template"
                name = re.sub(r"\s*Template$", "", name)
            if not name and len(nums) >= 4 and cur and re.match(r"[<>]?\d+-\d+$", nums.get("R", "")):      # the next range band of the same weapon
                cur = dict(cur, special=" ".join(spec), traits=" ".join(trait), profile=nums["R"].lstrip("<>"))
                cur.update({k: nums.get(k, "") for k in want})
                out.append(cur)
            elif len(nums) >= 3 or "Template" in nums.get("R", ""):
                full = tidy((lead + " " + name).strip())
                lead = ""
                dash = re.match(r"[-\u2013\u2014]\s*(.*)", full)
                cur = {"kind": "ranged" if m[1] == "Ranged" else "melee", "name": base if dash and base else full.lstrip("- "), "profile": dash[1].strip() if dash and base else "",
                       "special": " ".join(spec), "traits": " ".join(trait)}
                cur.update({k: nums.get(k, "") for k in want})
                if not (dash and base):
                    base = ""
                out.append(cur)
            elif name and not nums and not spec and not trait:
                if name.startswith("-") or re.fullmatch(r"\W*", name):
                    pass
                elif cur and cur["name"] and i + 1 < len(rs) and re.match(r"[-\u2013\u2014]", text(rs[i + 1])) or i + 1 < len(rs) and re.match(r"[-\u2013\u2014]\s*\w", text(rs[i + 1])):
                    base = tidy((lead + " " + name).strip())
                    lead = ""
                else:
                    lead = (lead + " " + name).strip()
            elif name and not nums and (spec or trait) and cur:      # the name wrapped onto the same line as more special rules
                cur["name" if not cur["profile"] else "profile"] = tidy((cur["profile"] or cur["name"]) + " " + name)
                cur["special"] += " " + " ".join(spec)
                cur["traits"] += " " + " ".join(trait)
            elif cur:
                cur["special"] += " " + " ".join(spec)
                cur["traits"] += " " + " ".join(trait)
            i += 1
    for x in out:
        x["name"] = re.sub(r"[^\w)'\u2019.]+$", "", x["name"])
        x["special"], x["traits"] = [[tidy(z) for z in re.split(r",\s*(?![^(]*\))", tidy(x[k])) if z.strip(" -.")] for k in ("special", "traits")]
    return [x for x in map(profile_ok, out) if x]


def profile_ok(x):
    """Cleans the cells of one profile; None when the row was really a sentence. A cell the scan lost stays ''."""
    if not re.search(r"[A-Za-z]{3}", x["name"]) or len(x["name"]) > 60:
        return None
    if x["kind"] == "melee" and re.fullmatch(r"[1-9]\d", x["IM"]):       # a ranged weapon under a misread heading
        x["kind"] = "ranged"
        x["R"], x["FP"], x["RS"] = x.pop("IM"), x.pop("AM"), x.pop("SM")
    if x.get("R", "")[:1] in ("<", ">"):
        x["profile"] = x["profile"] or x["R"].lstrip("<>")
        x["R"] = "0-" + x["R"][1:] if x["R"][0] == "<" else x["R"][1:]
    n = lambda v: v.replace("O", "0").replace("o", "0").replace("l", "1").replace("\u2013", "-").replace("\u2014", "-").strip("'\".,")
    bad = 0
    for k in ("R", "FP", "RS", "AP", "D", "IM", "AM", "SM"):
        if k not in x:
            continue
        v = n(x[k])
        if k == "R" and re.match(r"temp", x[k], re.I):
            v = "Template"
        elif k in ("AM", "SM") and v.upper() == k[0]:
            v = k[0]
        elif k == "IM" and v in ("", "I", "|", "1"):       # the scan reads the letter I as a 1
            v = "I" if x["AM"] and x["SM"] else ""
        elif k == "AP" and re.fullmatch(r"-+", v):
            v = "-"
        elif k == "R" and re.fullmatch(r"\d+-\d+", v):
            pass
        else:
            v = "5" if v in ("s", "S") else v
            bad += bool(v) and not re.fullmatch(r"[+-]?\d{1,3}", v)
            v = v if re.fullmatch(r"[+-]?\d{1,3}", v) else ""
        x[k] = v
    x["special"] = [re.sub(r"\s*\(\s*", " (", re.sub(r"([A-Za-z])\s+(\d\+?\))", r"\1 (\2", re.sub(r"\b(\d\+?)$", r"\1", y))).strip() for y in x["special"]]
    have = sum(1 for k in ("R", "FP", "RS", "D", "AM", "SM", "IM") if x.get(k))
    return x if bad < 2 and have >= 3 else None


def item_lists(page):
    """'LEGION PISTOLS' and the items under it, from the wargear list pages."""
    w, _, ws = page
    out = {}
    for side in (0, 1):
        cur = None
        for r in rows([q for q in ws if q[4].strip() and (q[0] >= w / 2 - 6) == bool(side)]):
            t = tidy(text(r))
            m = re.match(r"[\u2022\u00b7*-]\s*(.+?)\s*(?:\.{3,}.*|\s(?:Free|\+\s?\w+ Points?.*))$", t)
            if re.fullmatch(r"[A-Z][A-Z'\- ]{5,}", t):
                cur = t.title()
            elif m and cur:
                out.setdefault(cur, []).append({"add": things(m[1]), "cost": split_cost(t)[1]})
    return {k: v for k, v in out.items() if v}


def read_book(pages):
    units, weapons, lists = [], [], {}
    for n, p in enumerate(pages, 1):
        try:
            u = unit_page(p)
            wt = weapon_tables(p)
            il = item_lists(p) if not u else {}
        except (ValueError, IndexError, KeyError, TypeError):
            continue            # one odd page must not lose the book
        if u:
            u["page"] = n
            units.append(u)
        for x in wt:
            x["page"] = n
        weapons += wt
        for k, v in il.items():
            if len(v) >= 2 and k not in lists:
                lists[k] = v
    return {"units": units, "weapons": weapons, "lists": lists}


def group_arms(opts):
    """Dreadnought arms: 'must have one of the following: two options from the following list ... / paired ...' -> one option worth two arms."""
    out = []
    for o in opts:
        t = o["text"]
        m = re.match(r"Two options from the following list:?\s*\n(.*)", t, re.S)
        if m:
            out.append({"text": t, "ok": True, "kind": "add", "cap": 2, "limit": 0, "who": "", "needs": [], "many": True, "must": True,
                        "pick": [dict(c, weight=1) for c in choices("\n" + m[1].replace("\n- ", "\n").removeprefix("- "))]})
            continue
        arm = next((x for x in reversed(out) if x.get("cap")), None)
        if not o["ok"] and arm and re.match(r"Paired? ", t):
            n, c = split_cost(re.split(r" This Model", t)[0])
            arm["pick"].append({"add": things(n), "cost": c, "weight": 2})
            continue
        if re.match(r".{0,20}must have one of the following options selected for it: Two options", t):
            t = re.sub(r"^.*?(?=Two options)", "", t)
            m = re.match(r"Two options from the following list:?\s*\n(.*)", t, re.S)
            out.append({"text": t, "ok": True, "kind": "add", "cap": 2, "limit": 0, "who": "", "needs": [], "many": True, "must": True,
                        "pick": [dict(c, weight=1) for c in choices("\n" + m[1].replace("\n- ", "\n").removeprefix("- "))]})
            continue
        if re.search(r"must have one of the following|may have any of the following options selected for it:?$", t) and not o.get("pick"):
            continue
        out.append(o)
    return out
