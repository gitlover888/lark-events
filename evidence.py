"""
Reads an event page as structure, not as one long string, so every fact about an event
(its date, start time, price, place) is taken from THAT event's own record.

Order of trust, best first:
  1. Structured event data the page publishes for machines (schema.org JSON-LD).
  2. The event's own record in the page layout: the card, list item or table row that holds
     its name, or the heading plus the text under it. A group heading above the record that
     is only a date or weekday ("Saturday, December 27") also counts.
  3. Nothing else. A date, time or price in the NEXT event's record never counts.

Pure standard library. No AI.
"""

import json
import re
from html import unescape
from html.parser import HTMLParser

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
INLINE = {"a", "b", "i", "em", "strong", "span", "u", "small", "sup", "sub", "font", "mark", "abbr", "time", "label",
          "s", "del", "ins", "cite", "q", "code", "bdi", "data", "big"}
SKIP = {"script", "style", "noscript", "template", "svg", "head"}
# An opening tag closes these still-open tags first (sloppy HTML leaves them open).
CLOSES = {"p": {"p"}, "li": {"li", "p"}, "tr": {"tr", "td", "th", "p"}, "td": {"td", "th", "p"}, "th": {"td", "th", "p"},
          "dt": {"dt", "dd", "p"}, "dd": {"dt", "dd", "p"}, "option": {"option"},
          **{h: {"p"} for h in ("h1", "h2", "h3", "h4", "h5", "h6", "div", "ul", "ol", "table", "section", "article")}}
HEAD_LEVEL = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6, "dt": 7}
CELLS = {"td", "th", "dd", "tbody", "thead", "tfoot", "html", "body"}


class Node:
    __slots__ = ("tag", "attrs", "kids", "parent", "start", "end")

    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.kids, self.parent = tag, attrs, [], parent
        self.start = self.end = 0

    def elements(self):
        return [k for k in self.kids if isinstance(k, Node)]


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root", {}, None)
        self.cur = self.root
        self.skip = 0           # depth inside a skipped element (<script>, <svg>, <head>...)
        self.skip_tag = ""
        self.ld = []          # JSON-LD blocks
        self._ld_buf = None

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "script" and "ld+json" in a.get("type", "").lower():
            self._ld_buf = []
        if self.skip:
            if tag == self.skip_tag:
                self.skip += 1
            return
        if tag in SKIP:
            self.skip, self.skip_tag = 1, tag
            return
        closes = CLOSES.get(tag)
        if closes:  # <li> inside an open <li> of the same list closes the first one
            n = self.cur
            while n is not self.root and n.tag in INLINE:
                n = n.parent
            if n.tag in closes:
                self.cur = n.parent
        node = Node(tag, a, self.cur)
        self.cur.kids.append(node)
        if tag not in VOID:
            self.cur = node

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if self.skip or tag in SKIP:
            return  # <path/> inside an <svg>, or an empty <script/>
        self.handle_starttag(tag, attrs)
        if tag not in VOID and self.cur.tag == tag:
            self.cur = self.cur.parent

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "script" and self._ld_buf is not None:
            self.ld.append("".join(self._ld_buf))
            self._ld_buf = None
        if self.skip:
            if tag == self.skip_tag:
                self.skip -= 1
            return
        n = self.cur
        while n is not self.root and n.tag != tag:
            n = n.parent
        if n is not self.root:  # ignore stray end tags
            self.cur = n.parent

    def handle_data(self, data):
        if self._ld_buf is not None:
            self._ld_buf.append(data)
        if not self.skip and data:
            self.cur.kids.append(data)


class Doc:
    """The page as a tree, plus its text (lower case, spaces tidied). Every element knows
    where its text starts and ends, so a spot in the text maps back to its element."""

    def __init__(self, html: str):
        b = _Builder()
        try:
            b.feed(html or "")
            b.close()
        except Exception:
            pass
        self.root, self.ld_blocks = b.root, b.ld
        self._out, self._len = [], 0
        self._walk(self.root)
        self.text = "".join(self._out)
        del self._out

    def _add(self, s: str):
        s = re.sub(r"[\s\u200b\u200c\u200d\u2060\ufeff]+", " ", s)
        if not s:
            return
        if s.startswith(" ") and (self._len == 0 or self._out[-1].endswith(" ")):
            s = s.lstrip(" ")
            if not s:
                return
        self._out.append(s)
        self._len += len(s)

    def _walk(self, node: Node):
        node.start = self._len
        block = node.tag not in INLINE
        if block:
            self._add(" ")
            node.start = self._len
        for k in node.kids:
            if isinstance(k, Node):
                self._walk(k)
            else:
                self._add(unescape(k).lower())
        # Machine dates written in attributes: <time datetime="2026-12-27T19:00">, itemprop="startDate".
        machine = node.attrs.get("datetime") or (node.attrs.get("content") if "date" in node.attrs.get("itemprop", "").lower() else "")
        if machine and re.match(r"\d{4}-\d{2}-\d{2}", machine):
            self._add(" " + machine.lower().replace("t", " ", 1)[:16] + " ")
        node.end = self._len
        if block:
            self._add(" ")

    def node_at(self, a: int, b: int) -> Node:
        """The smallest element whose text holds the whole span a..b."""
        n = self.root
        while True:
            for k in n.elements():
                if k.start <= a and b <= k.end and k.end > k.start:
                    n = k
                    break
            else:
                return n

    def text_of(self, n: Node) -> str:
        return self.text[n.start:n.end]


# ---------------------------------------------------------------------------
# Records: which part of the page belongs to one event
# ---------------------------------------------------------------------------

def _cls(n: Node) -> str:
    return (n.attrs.get("class", "").split() or [""])[0]


def _alike(a: Node, b: Node) -> bool:
    if a.tag != b.tag:
        return False
    return a.tag in ("li", "tr", "article") or _cls(a) == _cls(b)


class Record:
    """One event's part of the page: start and end in the text, the element it was found
    in, and the elements just before it (where a group heading would be)."""

    def __init__(self, start, end, anchor, kind):
        self.start, self.end, self.anchor, self.kind = start, end, anchor, kind  # kind: item | section | page


def record_for(doc: Doc, a: int, b: int) -> Record:
    n = doc.node_at(a, b)
    while n is not doc.root and n.parent is not None:
        par = n.parent
        sibs = par.elements()
        if n.tag in HEAD_LEVEL:  # a heading in a flat list of headings: it plus the text under it
            same = [s for s in sibs if s.tag == n.tag]
            if len(same) >= 2:
                return _section(doc, sibs, sibs.index(n))
        card_link = n.tag == "a" and len(n.elements()) >= 2  # <a class="event-card"><h3>..</h3><p>..</p></a>
        if (n.tag not in INLINE or card_link) and n.tag not in CELLS:
            alike = [s for s in sibs if _alike(s, n)]
            pure_paragraphs = n.tag != "p" or not any(s.tag in HEAD_LEVEL for s in sibs)
            if len(alike) >= 2 and pure_paragraphs:
                return Record(n.start, n.end, n, "item")
        # inside a flat heading section, but not the heading itself
        heads = [i for i, s in enumerate(sibs) if s.tag in HEAD_LEVEL]
        if heads and n.tag not in INLINE:
            idx = sibs.index(n)
            before = [i for i in heads if i < idx]
            tags = {sibs[i].tag for i in heads}
            if before and any(sum(1 for i in heads if sibs[i].tag == t) >= 2 for t in tags):
                return _section(doc, sibs, before[-1])
        n = par
    return Record(0, len(doc.text), doc.root, "page")


def _section(doc, sibs, i) -> Record:
    head = sibs[i]
    lvl = HEAD_LEVEL[head.tag]
    end = head.end
    for s in sibs[i + 1:]:
        if s.tag in HEAD_LEVEL and HEAD_LEVEL[s.tag] <= lvl:
            break
        end = s.end
    return Record(head.start, end, head, "section")


DATEISH = re.compile(
    r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)s?\.?(?![a-z])|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
    r"|\b\d{1,4}(st|nd|rd|th)?\b|\b\d{1,2}:\d{2}\b|\b(am|pm|a\.m\.|p\.m\.)|\b(today|tomorrow|tonight|every|each|daily|weekly|"
    r"and|from|to|through|thru|at|of|the|on|week|weekend|weekdays?|weekends)\b|[,\-–—/&.|:()]")


def date_only(s: str) -> bool:
    """True for text that is only a date or weekday ("Saturday, December 27", "Tuesdays")."""
    s = s.strip()
    if not s or len(s) > 60:
        return False
    if not re.search(r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\b|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*\d"
                     r"|\d{1,2}\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)|\b\d{1,2}/\d{1,2}\b|\d{4}-\d{2}-\d{2}", s):
        return False
    left = DATEISH.sub(" ", s)
    return len(re.findall(r"[a-z]{3,}", left)) == 0


TIME_ONLY = re.compile(r"^[\s,.\-–—|:]*(?:(?:\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?|noon|midnight)\s*(?:-|–|—|to|until)?\s*)+[\s,.\-–—|*]*$")


def time_only(s: str) -> bool:
    s = s.strip()
    return bool(s) and len(s) < 40 and bool(re.search(r"\d", s)) and bool(TIME_ONLY.match(s))


def paired_row(doc: Doc, rec: Record) -> tuple[int, int] | None:
    """Flat schedules often put an event's time (or date) in its own line next to the name:
    "7:00pm-8:00pm" / "open mat" / "8:00pm-9:00pm" / "fight team". Which side belongs to which
    event depends on the layout, so read its rhythm: if the run of lines starts with a time
    line, times come BEFORE their names; otherwise after. Returns the paired line, if any."""
    n = rec.anchor
    if n.parent is None or rec.kind == "page":
        return None
    sibs = [s for s in n.parent.elements() if doc.text_of(s).strip()]
    if n not in sibs:
        return None
    i = sibs.index(n)
    detail = [time_only(doc.text_of(s)) or date_only(doc.text_of(s)) for s in sibs]
    start = i
    while start > 0 and not (date_only(doc.text_of(sibs[start - 1])) and not time_only(doc.text_of(sibs[start - 1]))):
        start -= 1  # back to the group heading ("Tuesday") or the top
    first = next((j for j in range(start, len(sibs)) if j == i or not date_only(doc.text_of(sibs[j])) or time_only(doc.text_of(sibs[j]))), i)
    before = time_only(doc.text_of(sibs[first])) if first != i else False
    j = i - 1 if before else i + 1
    if 0 <= j < len(sibs) and detail[j] and time_only(doc.text_of(sibs[j])):
        return sibs[j].start, sibs[j].end
    return None


def group_heading(doc: Doc, rec: Record) -> tuple[int, int] | None:
    """The date-or-weekday heading that the record sits under, if any: the nearest element
    BEFORE it (at its own level or a parent's) whose whole text is a date or weekday.
    Other events' records on the way are skipped over, never looked inside."""
    n = rec.anchor
    own_level = HEAD_LEVEL.get(n.tag) if rec.kind == "section" else None
    first = True
    while n is not None and n.parent is not None:
        sibs = n.parent.elements()
        for s in reversed(sibs[:sibs.index(n)]):
            if first and own_level is not None:
                # In a flat list of headings only a HIGHER heading groups us; text under the
                # previous heading belongs to the previous event.
                lvl = HEAD_LEVEL.get(s.tag)
                if lvl is None or lvl >= own_level:
                    continue
            t = doc.text_of(s)
            if date_only(t):
                return s.start, s.end
        n = n.parent
        first = False
    return None


# ---------------------------------------------------------------------------
# Structured event data (schema.org JSON-LD)
# ---------------------------------------------------------------------------

def _flatten(x):
    if isinstance(x, list):
        for i in x:
            yield from _flatten(i)
    elif isinstance(x, dict):
        yield x
        for k in ("@graph", "subEvent", "itemListElement", "item"):
            if k in x:
                yield from _flatten(x[k])


def structured_events(doc: Doc) -> list[dict]:
    out = []
    for raw in doc.ld_blocks:
        try:
            data = json.loads(raw.strip().rstrip(";"))
        except Exception:
            continue
        for obj in _flatten(data):
            t = obj.get("@type", "")
            t = " ".join(t) if isinstance(t, list) else str(t)
            if "event" not in t.lower():
                continue
            loc = obj.get("location") or {}
            loc = loc[0] if isinstance(loc, list) and loc else loc
            addr = loc.get("address") if isinstance(loc, dict) else ""
            if isinstance(addr, dict):
                addr_text = " ".join(str(addr.get(k, "")) for k in ("streetAddress", "addressLocality", "addressRegion"))
                region = str(addr.get("addressRegion", ""))
            else:
                addr_text, region = str(addr or ""), ""
            offers = obj.get("offers") or []
            offers = offers if isinstance(offers, list) else [offers]
            prices = []
            for o in offers:
                if isinstance(o, dict):
                    for k in ("price", "lowPrice"):
                        try:
                            prices.append(float(str(o.get(k)).replace("$", "")))
                        except (TypeError, ValueError):
                            pass
            out.append({
                "name": unescape(str(obj.get("name", ""))).lower(),
                "start": str(obj.get("startDate", "")), "end": str(obj.get("endDate", "")),
                "place": (unescape(str(loc.get("name", ""))) if isinstance(loc, dict) else str(loc)).lower(),
                "address": unescape(addr_text).lower(), "region": region.strip().lower(),
                "prices": prices, "free": obj.get("isAccessibleForFree") in (True, "true", "True"),
                "status": str(obj.get("eventStatus", "")).lower(),
            })
    return out


# ---------------------------------------------------------------------------
# Field checks on one record's text
# ---------------------------------------------------------------------------

TIME = re.compile(r"(?<![0-9:$.])(\d{1,2})(?::([0-5]\d))?\s*(a\.?m\.?|p\.?m\.?)|(?<![0-9:$.])([01]?\d|2[0-3]):([0-5]\d)(?![0-9])")
# What makes a time an END time: "7 - 9 pm" (a dash or "to" right after another time) or "until 9pm".
END_WORDS = re.compile(r"(?:(?<![0-9,])\d{1,2}(?::\d\d)?\s*(?:a\.?m\.?|p\.?m\.?)?\s*(?:-|–|—|\bto)|\buntil|\btill|\btil|\bthrough|\bthru"
                       r"|\bends?(?: at)?|\bclos(?:e|es|ing)(?: at)?|\bend time:?)\s*$")


def start_times(s: str) -> set[tuple[int, int]]:
    """Times that could be when the event STARTS: not the second half of "7 - 9 pm" or
    "until 9pm". In "1:30 - 3:30 pm" the first time takes the second one's pm."""
    out = set()
    for m in TIME.finditer(s):
        if END_WORDS.search(s[max(0, m.start() - 20):m.start()]):
            continue
        if m.group(4) is not None:
            h = int(m.group(4))
            out.add((h, int(m.group(5))))
            if 1 <= h <= 11 and not m.group(4).startswith("0"):
                out.add((h + 12, int(m.group(5))))  # "trivia at 7:30!" with no am/pm: could be either
            continue
        h = int(m.group(1))
        if h > 12:
            continue
        out.add((h % 12 + (12 if m.group(3).startswith("p") else 0), int(m.group(2) or 0)))
    for m in re.finditer(r"(?<![0-9:$.])(\d{1,2})(?::([0-5]\d))?\s*(?:-|–|—|to)\s*(\d{1,2})(?::[0-5]\d)?\s*(a\.?m\.?|p\.?m\.?)", s):
        if END_WORDS.search(s[max(0, m.start() - 20):m.start()]):
            continue
        a, b, pm = int(m.group(1)), int(m.group(3)), m.group(4).startswith("p")
        if a > 12:
            continue
        h = a % 12 + (12 if pm else 0)
        if pm and a > b and b != 12:
            h -= 12  # "11 - 1 pm" starts in the morning
        out.add((h, int(m.group(2) or 0)))
    return out


PRICE = re.compile(r"\$\s?(\d{1,4}(?:,\d{3})?(?:\.\d{2})?)|(?<![0-9.])(\d{1,4}(?:\.\d{2})?)\s?(?:dollars|usd)\b")
NOT_ADMISSION = r"(?:parking|park|valet|shuttle|donations?|suggested|optional|merch|drinks?|beers?|food|snacks?|raffle|deposit|tips?)"
FREE_ADMISSION = re.compile(
    r"(?<![a-z-])free(?![a-z-])(?!\s+(?:parking|wi-?fi|refreshments|snacks|food|drinks?|shuttle|coffee|popcorn|childcare|valet|"
    r"t-shirts?|shirts?|gifts?|swag|giveaways?|samples?|hot cocoa|cookies|pizza|beer|for (?:members|kids|children|students|seniors|"
    r"veterans|military|ages|under)|with (?:paid|purchase|admission|ticket|membership|rsvp\b.*\$)))"
    r"|no cover|no cost|no charge|\$0(?:\.00)?(?![0-9])|admission:? free|free admission|free entry|free to (?:attend|play|join)")


def prices(s: str) -> list[float]:
    """Positive prices for getting in. "$5 parking" and "$10 suggested donation" don't count."""
    out = []
    for m in PRICE.finditer(s):
        v = float((m.group(1) or m.group(2)).replace(",", ""))
        around = s[max(0, m.start() - 22):m.end() + 22]
        if v > 0 and not re.search(NOT_ADMISSION, around):
            out.append(v)
    return out


def cost_supported(claim: str, s: str) -> bool:
    claim = (claim or "").strip().lower()
    if not claim or claim == "?":
        return True
    nums = [float(x.replace(",", "")) for x in re.findall(r"\d{1,4}(?:,\d{3})?(?:\.\d{2})?", claim)]
    if "free" in claim and not nums:
        return bool(FREE_ADMISSION.search(s)) and not prices(s)
    if not nums:
        return False
    shown = prices(s)
    return any(abs(n - p) < 0.01 for n in nums[:1] for p in shown)


STATES = {"al": "alabama", "ak": "alaska", "az": "arizona", "ar": "arkansas", "ca": "california", "co": "colorado",
          "ct": "connecticut", "de": "delaware", "fl": "florida", "ga": "georgia", "hi": "hawaii", "id": "idaho",
          "il": "illinois", "in": "indiana", "ia": "iowa", "ks": "kansas", "ky": "kentucky", "la": "louisiana",
          "me": "maine", "md": "maryland", "ma": "massachusetts", "mi": "michigan", "mn": "minnesota",
          "ms": "mississippi", "mo": "missouri", "mt": "montana", "ne": "nebraska", "nv": "nevada",
          "nh": "new hampshire", "nj": "new jersey", "nm": "new mexico", "ny": "new york", "nc": "north carolina",
          "nd": "north dakota", "oh": "ohio", "ok": "oklahoma", "or": "oregon", "pa": "pennsylvania",
          "ri": "rhode island", "sc": "south carolina", "sd": "south dakota", "tn": "tennessee", "tx": "texas",
          "ut": "utah", "vt": "vermont", "va": "virginia", "wa": "washington", "wv": "west virginia",
          "wi": "wisconsin", "wy": "wyoming", "dc": "district of columbia"}
_NAME_TO_ABBR = {v: k for k, v in STATES.items()}
STATE_IN_ADDRESS = re.compile(
    r"[a-z.]{3,},\s*(" + "|".join(sorted(STATES, key=len)) + r")\.?\s+\d{5}(?![0-9])"         # Weston, FL 33326
    r"|[a-z.]{3,},\s*(" + "|".join(sorted(STATES, key=len)) + r")(?=\s*(?:$|[|•·;)\n]|\s{2}))"  # Weston, FL
    r"|[a-z.]{3,},\s*(" + "|".join(sorted(_NAME_TO_ABBR, key=len, reverse=True)) + r")(?![a-z])")  # Weston, Florida


def states_named(s: str) -> set[str]:
    """States written as part of an address in the text, as two-letter codes."""
    out = set()
    for m in STATE_IN_ADDRESS.finditer(s):
        if m.group(1) or m.group(2):
            out.add(m.group(1) or m.group(2))
        else:
            out.add(_NAME_TO_ABBR[m.group(3)])
    return out


def state_code(x: str) -> str:
    x = (x or "").strip().lower().rstrip(".")
    return x if x in STATES else _NAME_TO_ABBR.get(x, "")
