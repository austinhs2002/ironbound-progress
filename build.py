#!/usr/bin/env python3
# Middlerealm design site builder.
#
# Why: the site's pages are built from small text files, so nobody edits HTML
# and nothing large has to be read to change one. This script reads content/
# and the private list local/sources.txt, checks the result and writes docs/.
# Python 3.11 standard library only.
#
#   python build.py                 build and check
#   python build.py --check         check only, write nothing
#   python build.py --commit "msg"  build, then git add + commit (never pushes),
#                                   then a verified backup of the whole site
#   python build.py --backup        only the backups, after a commit by hand
#
# The file formats are described in SCHEMA.md.

import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content"
OUT = ROOT / "docs"
# Kept out of git: anything that names folders on the computer that builds.
LOCAL = ROOT / "local"
STATE = LOCAL / "build-state.json"

STATUSES = [
    ("idea", "Idea", "Named, not yet designed."),
    ("proposed", "Proposed", "Worked out on paper, waiting for the developer's yes."),
    ("decided", "Decided", "Settled by the developer. Not in the game yet."),
    ("building", "Being built", "Decided and under construction."),
    ("ingame", "In the game", "In the installed game, going by its code; not confirmed by playing it."),
]
STATUS_LABEL = {k: v for k, v, _ in STATUSES}
STATUS_ORDER = [k for k, _, _ in STATUSES]

# Words that would show machinery to a friend. Checked in titles, one-liners
# and summaries only (the friend's view). The rest of the list is private:
# local/friend-words.txt, one pattern to a line.
FRIEND_BANNED = [r"[A-Za-z]:\\", r"\.md\b", r"\.json\b"]

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
          "Oct", "Nov", "Dec"]

errors = []
warnings = []


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


def esc(s):
    return html.escape(s, quote=True)


def slug(s):
    s = re.sub(r"[`*_]", "", s.lower())
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "x"


def nice_date(iso):
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", iso or "")
    if not m:
        return iso or ""
    return "%s %d, %s" % (MONTHS[int(m.group(2)) - 1], int(m.group(3)), m.group(1))


# ---------------------------------------------------------------- markdown

class Md:
    """A small Markdown renderer: headings, paragraphs, nested lists, pipe
    tables, block quotes, rules, fenced code, and inline bold, italic, code
    and links. Enough for the design files; anything else shows as text."""

    def __init__(self, hshift=0, idprefix="", wikilink=None):
        self.hshift = hshift
        self.idprefix = idprefix
        self.wikilink = wikilink
        self.headings = []  # (level, text, id)
        self.used = {}

    def inline(self, s):
        codes = []

        def stash(m):
            codes.append(m.group(1))
            return "\x00%d\x00" % (len(codes) - 1)

        s = re.sub(r"`([^`]+)`", stash, s)
        s = html.escape(s, quote=False)

        def wl(m):
            target, _, text = m.group(1).partition("|")
            if self.wikilink:
                return self.wikilink(target.strip(), text.strip())
            return esc(text or target)

        s = re.sub(r"\[\[([^\]]+)\]\]", wl, s)

        def link(m):
            text, url = m.group(1), m.group(2)
            if re.match(r"(https?://|#|[\w./-]+\.html(#[\w-]+)?$)", url):
                return '<a href="%s">%s</a>' % (url.replace('"', "%22"), text)
            return text

        s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, s)
        s = re.sub(r"&lt;(https?://[^\s&]+)&gt;",
                   lambda m: '<a href="%s">%s</a>' % (m.group(1), m.group(1)), s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"(?<![\*\w])\*(?!\s)([^*]+?)(?<!\s)\*(?![\*\w])", r"<em>\1</em>", s)
        s = re.sub(r"\x00(\d+)\x00",
                   lambda m: "<code>%s</code>" % html.escape(codes[int(m.group(1))], quote=False), s)
        return s

    def hid(self, text):
        base = self.idprefix + slug(text)
        n = self.used.get(base, 0)
        self.used[base] = n + 1
        return base if n == 0 else "%s-%d" % (base, n + 1)

    @staticmethod
    def cells(line):
        line = line.strip()
        if line.startswith("|"):
            line = line[1:]
        if line.endswith("|") and not line.endswith("\\|"):
            line = line[:-1]
        return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line)]

    NUMBER = re.compile(r"^[~]?\s*(\d+(?:\.\d+)?)\s*%?$")

    def heat(self, head, body):
        """Columns of plain numbers get a shade by size, so the eye finds the
        high and low ones. {column: (low, high, [value or None])}."""
        out = {}
        if len(body) < 4:
            return out
        for i in range(1, len(head)):  # the first column names the rows
            vals = []
            for r in body:
                cell = (r[i] if i < len(r) else "").replace("*", "").strip()
                m = self.NUMBER.match(cell)
                vals.append(float(m.group(1)) if m else None)
            nums = [v for v in vals if v is not None]
            if len(nums) < 4 or len(nums) < 0.75 * len(body) or max(nums) == min(nums):
                continue
            ladder = all(n == int(n) for n in nums) and nums == [nums[0] + k for k in range(len(nums))]
            if not ladder:
                out[i] = (min(nums), max(nums), vals)
        return out

    def table(self, rows):
        head = self.cells(rows[0])
        body = [self.cells(r) for r in rows[2:]]
        heat = self.heat(head, body)
        aligns = []
        for c in self.cells(rows[1]):
            aligns.append("r" if c.endswith(":") and not c.startswith(":") else
                          "c" if c.endswith(":") and c.startswith(":") else "")
        out = ['<div class="tablewrap"><table><thead><tr>']
        for i, c in enumerate(head):
            a = aligns[i] if i < len(aligns) else ""
            out.append("<th%s>%s</th>" % (' class="%s"' % a if a else "", self.inline(c)))
        out.append("</tr></thead><tbody>")
        for n, cs in enumerate(body):
            out.append("<tr>")
            for i in range(len(head)):
                c = cs[i] if i < len(cs) else ""
                a = aligns[i] if i < len(aligns) else ""
                if i in heat and heat[i][2][n] is not None:
                    lo, hi, vals = heat[i]
                    top = vals[n] == hi
                    out.append('<td class="heat%s%s" style="--h:%.2f">%s</td>' % (
                        " hi" if top else "", " " + a if a else "",
                        (vals[n] - lo) / (hi - lo), self.inline(c)))
                else:
                    out.append("<td%s>%s</td>" % (' class="%s"' % a if a else "", self.inline(c)))
            out.append("</tr>")
        out.append("</tbody></table></div>")
        return "".join(out)

    def listblock(self, items):
        def run(i, indent):
            tag = "ol" if items[i][1] else "ul"
            out = ["<%s>" % tag]
            while i < len(items) and items[i][0] >= indent:
                if items[i][0] > indent:
                    sub, i = run(i, items[i][0])
                    if out[-1].endswith("</li>"):
                        out[-1] = out[-1][:-5] + sub + "</li>"
                    else:
                        out.append("<li>" + sub + "</li>")
                    continue
                out.append("<li>" + self.inline(items[i][2]) + "</li>")
                i += 1
            out.append("</%s>" % tag)
            return "".join(out), i

        res, i = [], 0
        while i < len(items):
            h, i = run(i, items[i][0])
            res.append(h)
        return "".join(res)

    def render(self, text):
        lines = text.replace("\r\n", "\n").replace("\t", "    ").split("\n")
        out = []
        i, n = 0, len(lines)
        li_re = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
        sep_re = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
        hr_re = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
        while i < n:
            line = lines[i]
            if not line.strip():
                i += 1
                continue
            if line.lstrip().startswith("```"):
                j = i + 1
                buf = []
                while j < n and not lines[j].lstrip().startswith("```"):
                    buf.append(lines[j])
                    j += 1
                out.append("<pre><code>%s</code></pre>" % html.escape("\n".join(buf), quote=False))
                i = j + 1
                continue
            m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
            if m:
                lvl = min(6, len(m.group(1)) + self.hshift)
                t = m.group(2)
                hid = self.hid(t)
                self.headings.append((len(m.group(1)), t, hid))
                out.append('<h%d id="%s">%s</h%d>' % (lvl, hid, self.inline(t), lvl))
                i += 1
                continue
            if hr_re.match(line):
                out.append("<hr>")
                i += 1
                continue
            if "|" in line and i + 1 < n and sep_re.match(lines[i + 1]) and "-" in lines[i + 1]:
                j = i + 2
                while j < n and lines[j].strip() and "|" in lines[j]:
                    j += 1
                out.append(self.table(lines[i:j]))
                i = j
                continue
            if line.lstrip().startswith(">"):
                buf = []
                while i < n and lines[i].lstrip().startswith(">"):
                    buf.append(re.sub(r"^\s*>\s?", "", lines[i]))
                    i += 1
                out.append("<blockquote>%s</blockquote>" % self.render("\n".join(buf)))
                continue
            if li_re.match(line):
                items = []
                while i < n:
                    m = li_re.match(lines[i])
                    if m:
                        items.append([len(m.group(1)), m.group(2)[0].isdigit(), m.group(3)])
                        i += 1
                    elif lines[i].strip() and lines[i].startswith(" ") and items:
                        items[-1][2] += " " + lines[i].strip()
                        i += 1
                    elif not lines[i].strip() and i + 1 < n and li_re.match(lines[i + 1]):
                        i += 1
                    else:
                        break
                out.append(self.listblock(items))
                continue
            buf = [line.strip()]
            i += 1
            while i < n and lines[i].strip() and not li_re.match(lines[i]) \
                    and not re.match(r"^#{1,6}\s", lines[i]) \
                    and not lines[i].lstrip().startswith((">", "```")) \
                    and not hr_re.match(lines[i]) \
                    and not ("|" in lines[i] and i + 1 < n and sep_re.match(lines[i + 1])):
                buf.append(lines[i].strip())
                i += 1
            out.append("<p>%s</p>" % self.inline(" ".join(buf)))
        return "\n".join(out)


# ------------------------------------------------------------ content files

def read_entry(path):
    """A content file: 'key: value' lines, then '== name' sections."""
    head, sections = {}, {}
    cur = None
    for raw in path.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n"):
        m = re.match(r"^==\s*(.+?)\s*$", raw)
        if m:
            cur = m.group(1).lower()
            sections[cur] = []
            continue
        if cur is None:
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            k, sep, v = raw.partition(":")
            if not sep:
                err("%s: header line without 'key: value': %s" % (rel(path), raw.strip()))
                continue
            head.setdefault(k.strip().lower(), []).append(v.strip())
        else:
            sections[cur].append(raw)
    return head, {k: "\n".join(v).strip() for k, v in sections.items()}


def rel(p):
    try:
        return str(Path(p).relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(p)


def one(head, key, default=""):
    v = head.get(key)
    return v[0] if v else default


def load_sources():
    src = {}
    p = LOCAL / "sources.txt"
    words = LOCAL / "friend-words.txt"
    if not p.exists() or not words.exists():
        sys.exit("ERROR: local/sources.txt or local/friend-words.txt is missing. These private files are "
                 "not in the repository. Nothing was written.")
    FRIEND_BANNED.extend(x.strip() for x in words.read_text(encoding="utf-8").split("\n")
                         if x.strip() and not x.lstrip().startswith("#"))
    for ln, raw in enumerate(p.read_text(encoding="utf-8").split("\n"), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        parts = [x.strip() for x in raw.split("|")]
        if len(parts) < 4:
            err("sources.txt line %d: need 'id | kind | path | title'" % ln)
            continue
        sid, kind, path, title = parts[:4]
        opts = {}
        for o in (parts[4].split(";") if len(parts) > 4 else []):
            k, sep, v = o.partition("=")
            if sep:
                opts.setdefault(k.strip(), []).append(v.strip())
        if kind not in ("mirror", "attach", "link", "cite"):
            err("sources.txt line %d: kind must be mirror, attach, link or cite" % ln)
        if sid in src:
            err("sources.txt line %d: id '%s' used twice" % (ln, sid))
        src[sid] = {"id": sid, "kind": kind, "path": path, "title": title,
                    "opts": opts, "headings": [], "cited_by": []}
    return src


def local_lines():
    p = ROOT / "never.local.txt"
    if not p.exists():
        return []
    return [x.strip() for x in p.read_text(encoding="utf-8").split("\n")
            if x.strip() and not x.lstrip().startswith("#")]


def load_rewrites():
    """Lines 'old => new' in the same file: words swapped in the public copy of
    an attached page, whose own source stays as it is."""
    return [tuple(s.strip() for s in x.split("=>", 1)) for x in local_lines() if "=>" in x]


def load_never():
    """Blocked words, from a file that is kept out of the public repo."""
    words = [x for x in local_lines() if "=>" not in x]
    if not words:
        err("never.local.txt is missing or empty: the build cannot screen the site, "
            "so it will not write it")
    return words


def load_site():
    head, sec = read_entry(CONTENT / "site.txt")
    return {"name": one(head, "name", "Middlerealm"),
            "tagline": one(head, "tagline"),
            "never": load_never(),
            "intro": sec.get("intro", ""), "update": sec.get("update", ""), "detail": sec.get("detail", ""),
            "play": sec.get("play", ""), "next": sec.get("next", "")}


def load_systems():
    systems = []
    for d in sorted((CONTENT / "systems").iterdir()):
        sf = d / "_system.txt"
        if not d.is_dir() or not sf.exists():
            continue
        head, sec = read_entry(sf)
        s = {"id": d.name, "title": one(head, "title", d.name),
             "order": int(one(head, "order", "500")),
             "filled": one(head, "filled", "yes").lower() != "no", "icon": one(head, "icon"),
             "line": one(head, "line"), "home": head.get("home", []),
             "summary": sec.get("summary", ""), "detail": sec.get("detail", ""),
             "attached": head.get("attached", []),
             "opening": sec.get("opening", ""), "demo": sec.get("demo", ""),
             "routes": sec.get("routes", ""), "concepts": [], "file": sf}
        if not s["line"]:
            err("%s: needs a 'line:' (one sentence for the front page)" % rel(sf))
        for cf in sorted(d.glob("*.txt")):
            if cf.name.startswith("_"):
                continue
            h, sc = read_entry(cf)
            c = {"id": cf.stem, "system": s, "file": cf,
                 "title": one(h, "title"), "status": one(h, "status").lower(),
                 "note": one(h, "note"), "order": int(one(h, "order", "500")), "icon": one(h, "icon"),
                 "updated": one(h, "updated"), "authority": h.get("authority", []),
                 "also_in": [x.strip() for v in h.get("also-in", []) for x in v.split(",") if x.strip()],
                 "attached": h.get("attached", []),
                 "summary": sc.get("summary", ""), "detail": sc.get("detail", ""),
                 "words": sc.get("words", ""), "open": sc.get("open", ""),
                 "history": sc.get("history", ""), "board": sc.get("board", ""),
                 "roster": sc.get("roster", ""), "comparison": sc.get("comparison", ""),
                 "atlas": sc.get("atlas", ""), "facts": sc.get("facts", "")}
            for k in sc:
                if k not in ("summary", "detail", "words", "open", "history", "board", "facts", "atlas", "roster", "comparison"):
                    err("%s: unknown section '== %s'" % (rel(cf), k))
            if not c["title"]:
                err("%s: needs 'title:'" % rel(cf))
            if c["status"] not in STATUS_LABEL:
                err("%s: 'status:' must be one of %s" % (rel(cf), ", ".join(STATUS_ORDER)))
                c["status"] = "idea"
            if not c["summary"]:
                err("%s: needs a '== summary' section" % rel(cf))
            if not c["authority"]:
                err("%s: needs 'authority:' (a source id, or 'none | why')" % rel(cf))
            note = c["note"].lower()
            if "partly in the game" in note and not (c["status"] == "decided"
                                                   and note.startswith("partly in the game")):
                warn("%s: the half seal shows only when the status is decided and the note starts "
                     "'partly in the game'" % rel(cf))
            if c["updated"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", c["updated"]):
                err("%s: 'updated:' must be YYYY-MM-DD" % rel(cf))
            s["concepts"].append(c)
        s["concepts"].sort(key=lambda c: (c["order"], c["id"]))
        systems.append(s)
    systems.sort(key=lambda s: (s["order"], s["id"]))
    return systems


def plain(text):
    """A one-liner with its Markdown marks taken off."""
    text = re.sub(r"\[\[(?:[^\]|]+\|)?([^\]]+)\]\]", r"\1", text)
    return text.replace("**", "").replace("`", "")


def split_sentence(text):
    """'First sentence. The rest.' -> ('First sentence.', 'The rest.')."""
    m = re.search(r'[.!?]["”)*]*(?=\s+["“(*\[]*[A-Z0-9])', text)
    if not m:
        return text, ""
    return text[:m.end()], text[m.end():].strip()


def split_rows(text):
    """Rows of 'a | b | c' from a words or open section."""
    rows = []
    for raw in text.split("\n"):
        raw = raw.strip()
        if not raw or raw.startswith("#"):
            continue
        if raw.startswith("- "):
            raw = raw[2:]
        rows.append([x.strip() for x in raw.split(" | ")])
    return rows


# ------------------------------------------------------------------ mirrors

def prepare_mirror(text, opts):
    """Drop the sections and lines the manifest says to leave out, and scrub
    the machine's user folder. Returns the text and a count of what went."""
    text = text.replace("\r\n", "\n")
    if text.startswith("﻿"):
        text = text[1:]
    lines = text.split("\n")
    dropped_sections, dropped_lines = [], 0
    only = opts.get("only-sections", [])
    if only:
        out, keep_level = [], 0
        for ln in lines:
            m = re.match(r"^(#{1,6})\s+(.*)$", ln)
            if m:
                lvl = len(m.group(1))
                if keep_level and lvl <= keep_level:
                    keep_level = 0
                if not keep_level and any(m.group(2).strip().lower().startswith(w.lower()) for w in only):
                    keep_level = lvl
            if keep_level:
                out.append(ln)
        if not out:
            warn("sources.txt: only-sections matched no heading: %s" % ", ".join(only))
        lines = ["> *Only part of this design file is copied here: %s.*" % "; ".join(only), ""] + out
    for want in opts.get("omit-sections", []):
        out, skip_level, hit = [], 0, False
        for ln in lines:
            m = re.match(r"^(#{1,6})\s+(.*)$", ln)
            if m:
                lvl = len(m.group(1))
                if skip_level and lvl <= skip_level:
                    skip_level = 0
                if not skip_level and m.group(2).strip().lower().startswith(want.lower()):
                    skip_level = lvl
                    hit = True
                    dropped_sections.append(m.group(2).strip())
                    out.append("> *This section is left out of the public copy.*")
                    out.append("")
                    continue
            if not skip_level:
                out.append(ln)
        if not hit:
            warn("sources.txt: omit-sections '%s' matched no heading" % want)
        lines = out
    for want in opts.get("omit-lines", []):
        keep = [ln for ln in lines if want.lower() not in ln.lower()]
        if len(keep) == len(lines):
            warn("sources.txt: omit-lines '%s' matched no line" % want)
        dropped_lines += len(lines) - len(keep)
        lines = keep
    text = "\n".join(lines)
    text = re.sub(r"(?i)\b([A-Z]):\\Users\\[^\\\s`|\"']+", r"\1:\\Users\\(user)", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "(email)", text)
    return text, dropped_sections, dropped_lines


def sha(b):
    return hashlib.sha1(b).hexdigest()[:12]


# ---------------------------------------------------------------- templates

# The site is a field manual: a front page, a chapter per system, and one entry
# per concept with a status seal. Seals differ by shape as well as colour.

# (mark, short label, what it means in the key)
MARKS = []
for _k, _label, _what in STATUSES:
    MARKS.append((_k, _label, _what))
    if _k == "decided":
        MARKS.append(("partly", "Partly in the game",
                      "Decided, and part of it is in the installed game, going by its code."))
MARK_LABEL = {k: v for k, v, _ in MARKS}
KEY_LABEL = dict(MARK_LABEL, partly="Decided, partly in the game")
PIP_ORDER = ["ingame", "building", "partly", "decided", "proposed", "idea"]
PARTLY_PREFIX = "partly in the game"

# Attached pages the build can read and screen; anything else is a picture.
ATTACH_TEXT = (".html", ".htm", ".svg", ".css", ".js", ".txt")
ATTACH_SOURCE_LINE = re.compile(r"(?m)^[ \t]*<(text|p)\b[^>]*>\s*Source:[^<]*</\1>[ \t]*\r?\n")
# A project file or a path on this computer. The site's own .html pages and
# web addresses are not matched.
PROJECT_PATH = re.compile(
    r"\b[A-Za-z]:[\\/](?!/)[^\s<>\"']*"
    r"|\b(?:design|research|review|animal-review)-?[a-z]*[\\/][\w.\\/-]+"
    r"|\bdecisions[\\/][\w.\\/-]+"
    # Three letters or more, so a script's own 's.py' (a point's y) passes.
    r"|\b[\w-]{3,}\.(?:md|py|ps1|json|jsonl|lua|cpp|uasset|uproject|fbx|glb|gltf|blend)\b")

_RING = '<circle cx="12" cy="12" r="9.5" fill="none" stroke="currentColor" stroke-width="2"%s/>'
_DISC = '<circle cx="12" cy="12" r="10.5" fill="currentColor"/>'
SEAL_SHAPES = {
    "idea": _RING % ' stroke-dasharray="2.5 3.2"',
    "proposed": _RING % "" + '<circle cx="12" cy="12" r="2.8" fill="currentColor"/>',
    "decided": _DISC + '<circle class="cut" cx="12" cy="12" r="6.3" fill="none" stroke-width="1.5"/>',
    "partly": _RING % "" + '<path d="M12 2.5a9.5 9.5 0 0 0 0 19z" fill="currentColor"/>',
    "building": _RING % "" + '<path d="M12 12V2.5A9.5 9.5 0 1 1 2.5 12z" fill="currentColor"/>',
    "ingame": _DISC + '<path class="cut" d="M6.8 12.4l3.4 3.4 7-7.2" fill="none" stroke-width="2.7"/>',
}


def mark_of(c):
    """The seal a concept shows. 'Partly in the game' comes from its note."""
    if c["status"] == "decided" and c["note"].lower().startswith(PARTLY_PREFIX):
        return "partly"
    return c["status"]


def seal(mark, size=20, title=""):
    """A status seal. With a title it speaks for itself; without one it is
    decoration beside words that already say the status."""
    a11y = 'role="img" aria-label="%s"><title>%s</title>' % (esc(title), esc(title)) if title \
        else 'aria-hidden="true">'
    return '<svg class="seal m-%s" width="%d" height="%d" viewBox="0 0 24 24" %s%s</svg>' % (
        mark, size, size, a11y, SEAL_SHAPES[mark])


def counts(concepts):
    d = {k: 0 for k in STATUS_ORDER}
    for c in concepts:
        d[c["status"]] += 1
    return d


def tally(concepts):
    """'3 in the game, 7 decided (5 of them partly in the game)'."""
    d = counts(concepts)
    partly = sum(1 for c in concepts if mark_of(c) == "partly")
    out = []
    for k in reversed(STATUS_ORDER):
        if d[k]:
            word = "%d %s" % (d[k], STATUS_LABEL[k].lower())
            if k == "decided" and partly:
                word += " (%d of them partly in the game)" % partly
            out.append(word)
    return ", ".join(out)


def pips(concepts, size=15):
    """The progress bar: one seal for each concept, counted from its status."""
    marks = sorted((mark_of(c) for c in concepts), key=PIP_ORDER.index)
    return '<span class="pips" role="img" aria-label="%s" title="%s">%s</span>' % (
        esc(tally(concepts)), esc(tally(concepts)), "".join(seal(m, size) for m in marks))


def sbar(concepts):
    """The progress bar: one stretch for each status, as wide as its count."""
    marks = [mark_of(c) for c in concepts]
    segs = "".join('<i class="b-%s" style="flex:%d"></i>' % (k, marks.count(k))
                   for k in PIP_ORDER if marks.count(k))
    return '<span class="sbar" role="img" aria-label="%s" title="%s">%s</span>' % (
        esc(tally(concepts)), esc(tally(concepts)), segs)


def keyline():
    return '<p class="keyline">%s</p>' % "".join(
        '<span class="keyitem">%s%s</span>' % (seal(k, 16), KEY_LABEL[k]) for k, _, _ in MARKS)


def roman(n):
    out = ""
    for value, sign in ((40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= value:
            out += sign
            n -= value
    return out


THEME_CONTROL = ('<label class="theme-choice" hidden>Theme '
                 '<select aria-label="Colour theme"><option value="light">Light</option>'
                 '<option value="dark">Dark</option><option value="system">System</option>'
                 '</select></label>')


def finder_html(up="", inline=False):
    return ('<section class="finder%s" id="finder" data-root="%s" aria-labelledby="finder-title" hidden>'
            '<form role="search"><h2 id="finder-title"><label for="concept-query">Find in Middlerealm</label></h2>'
            '<input type="search" id="concept-query" placeholder="Try Nubia, lioness or frame pack" '
            'autocomplete="off" spellcheck="false" aria-controls="concept-results"></form>'
            '<p class="search-count" role="status"></p><ul id="concept-results" aria-label="Search results" hidden></ul>'
            '</section>' % (" finder-inline" if inline else "", esc(up)))


def page(site, systems, title, body, here="", up="", switch=True, desc="", home=False):
    nav = []
    for s in systems:
        cls = []
        if s["id"] == here:
            cls.append("here")
        if not s["filled"]:
            cls.append("empty")
        nav.append('<a href="%s%s.html"%s%s>%s</a>' % (
            up, s["id"], ' class="%s"' % " ".join(cls) if cls else "",
            ' title="Not yet filled in"' if not s["filled"] else "", esc(s["title"])))
    sw = ('<label for="full" class="switch" title="Switch between the overview and the full detail">'
          '<span class="sw-a">Overview</span><span class="sw-b">Full detail</span></label>') if switch else ""
    favicon = '<link rel="icon" href="%sassets/middlerealm.ico">' % up
    brand = ('<img class="logo-light" width="772" height="202" src="%sassets/middlerealm-logo-cobalt-on-light.svg" alt="%s">'
             '<img class="logo-dark" width="772" height="202" src="%sassets/middlerealm-logo-one-colour-on-dark.svg" alt="%s">'
             % (up, esc(site["name"]), up, esc(site["name"])))
    return "\n".join([
        "<!doctype html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        "<title>%s</title>" % esc(title if title == site["name"] else "%s - %s" % (title, site["name"])),
        '<meta name="description" content="%s">' % esc(desc or site["tagline"]),
        favicon, '<script src="%stheme.js"></script>' % up,
        '<link rel="stylesheet" href="%ssite.css">' % up, '<script defer src="%ssearch-index.js"></script>' % up,
        '<script defer src="%ssite.js"></script>' % up,
        "</head>", "<body>", '<a class="skip" href="#main">Skip to content</a>',
        '<input type="checkbox" id="full" class="viewsw" aria-label="Show full detail">' if switch else "",
        '<div class="wrap"><header class="top">',
        '<a class="brand" href="%sindex.html">%s</a>' % (up, brand),
        '<div class="mast-tools"><span class="mast-label">Design notes</span>' + THEME_CONTROL + '</div></header>',
        '<div class="toolbar"><div class="reader-nav"><details class="chapters"><summary>Chapters</summary>'
        '<nav class="systems" aria-label="Chapters"><a href="%sindex.html">Contents</a>%s'
        '<a href="%sopen.html">Open questions</a></nav></details>'
        '<button type="button" class="find-toggle" aria-controls="finder" aria-expanded="false" hidden>Find</button>'
        '</div>%s</div>' % (up, "".join(nav), up, sw),
        '<main id="main">', "" if home else finder_html(up), body, "</main>",
        '<footer><p>%s is a game in the making. These pages are a view of its design, not the design files '
        'themselves; where the two differ, the design file wins. Numbers are working numbers until they are in the game. '
        'What is marked as in the game comes from the installed game’s code, not from a play-test.</p></footer>'
        % esc(site["name"]),
        "</div>", "</body>", "</html>", ""])


# -------------------------------------------------------------------- build

def build(check_only=False, review=False):
    site = load_site()
    sources = load_sources()
    systems = load_systems()
    sysmap = {s["id"]: s for s in systems}
    cmap = {(s["id"], c["id"]): c for s in systems for c in s["concepts"]}
    files = {}  # relative output path -> bytes
    search_items = []
    atlas_returns = {}

    def search_item(title, label, href, lead="", text="", aliases=()):
        search_items.append([title, label, href, lead, text, aliases])

    # Only these reviewed theme assets are packaged for the public site.
    theme = ROOT / "theme"
    assets = ["aurochs.png", "giant-beetle.png", "barghest.png", "world-atlas.jpg", "armour-layers.jpg",
              "home-river-1280.jpg", "home-river-720.jpg", "home-rabbit.jpg"]
    assets.extend(["middlerealm-logo-cobalt-on-light.svg", "middlerealm-logo-one-colour-on-dark.svg",
                   "middlerealm.ico"])
    for name in ["site.css", "site.js", "theme.js", "map-theme.css", "map-lands.js"] + ["assets/" + name for name in assets]:
        path = theme / name
        if not path.is_file():
            err("Missing theme asset: " + name)
            continue
        files[name] = path.read_text(encoding="utf-8") if path.suffix in (".svg", ".css", ".js") else path.read_bytes()

    def illustration(collection, subject):
        # The renderer requests only art named by a public chapter or board row.
        name = "assets/%s/%s.jpg" % (collection, slug(subject))
        if name not in files:
            path = theme / name
            if not path.is_file():
                return ""
            files[name] = path.read_bytes()
        return name

    def dark_portrait(subject):
        # The same engraving with its paper cut away (local/cutout.ps1), shown in dark mode in its true tones.
        name = "assets/animals-dark/%s.png" % slug(subject)
        if name not in files:
            path = theme / name
            if not path.is_file():
                return ""
            files[name] = path.read_bytes()
        return name

    def chapter_plate(system):
        if system["id"] == "creatures":
            return "assets/giant-beetle.png"
        return illustration("chapters", system["id"])

    # --- mirrors and attachments
    old_state = {}
    if STATE.exists():
        try:
            old_state = json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            old_state = {}
    new_state = {}
    changed = []
    mirror_md = {}
    attach_text = {}  # attached pages as text, so the never-list reads them too
    for sid, s in sources.items():
        if s["kind"] == "link":
            continue
        p = Path(s["path"])
        if s["kind"] == "cite":
            # Named, never copied. Still read here, so a changed file is
            # reported and a heading named in 'authority:' can be checked.
            if p.exists():
                raw = p.read_bytes()
                new_state[sid] = sha(raw)
                if old_state.get(sid) and old_state[sid] != new_state[sid]:
                    changed.append(sid)
                m = Md()
                m.render(raw.decode("utf-8", errors="replace"))
                s["headings"] = m.headings
            else:
                warn("design file '%s' not found at %s" % (sid, s["path"]))
                s["missing"] = True
                if sid in old_state:
                    new_state[sid] = old_state[sid]
            continue
        if not p.exists():
            warn("source '%s' not found at %s: its page on the site is left as it was" % (sid, s["path"]))
            if sid in old_state:
                new_state[sid] = old_state[sid]
            s["missing"] = True
            continue
        raw = p.read_bytes()
        new_state[sid] = sha(raw)
        if old_state.get(sid) and old_state[sid] != new_state[sid]:
            changed.append(sid)
        if s["kind"] == "attach":
            name = s["opts"].get("as", [p.name])[0]
            s["href"] = "attach/" + name
            if Path(name).suffix.lower() in ATTACH_TEXT:
                # A finished page often ends by naming the file it came from.
                # That line is dropped from the public copy; the source stays
                # as it is. A project path anywhere else stops the build.
                text = ATTACH_SOURCE_LINE.sub("", raw.decode("utf-8", errors="replace").replace("\r\n", "\n"))
                for old, new in load_rewrites():
                    text = re.sub(re.escape(old), lambda m, new=new: new, text, flags=re.I)
                if sid == "animal-map" and name.endswith(".html"):
                    text = text.replace("</head>", '<link rel="stylesheet" href="../map-theme.css">'
                                        '<script src="../theme.js"></script></head>', 1)
                    text = text.replace("<header>", '<div class="map-nav">'
                                        '<a id="map-return" href="../creatures.html#where-they-live">Back to animal habitats</a>'
                                        + THEME_CONTROL + '</div><header>', 1)
                    text = text.replace("</body>", '<script src="../map-lands.js"></script></body>', 1)
                found = PROJECT_PATH.search(text)
                if found:
                    err("attached page '%s' names a project file or path (%s): it can't be published like that"
                        % (sid, found.group(0)))
                raw = text.encode("utf-8")
                attach_text[s["href"]] = text
            files[s["href"]] = raw
        else:
            text, ds, dl = prepare_mirror(raw.decode("utf-8", errors="replace"), s["opts"])
            m = Md(hshift=1)
            body = m.render(text)
            s["headings"] = m.headings
            s["href"] = "src/%s.html" % sid
            mirror_md[sid] = (body, ds, dl)
    for sid, s in sources.items():
        if s["kind"] == "link":
            s["href"] = s["path"]
        if s.get("missing") and s["kind"] != "cite":
            s["href"] = ("attach/" + s["opts"].get("as", [Path(s["path"]).name])[0]
                         if s["kind"] == "attach" else "src/%s.html" % sid)

    # --- resolve authority lines
    def authority_html(c, up=""):
        out = []
        for a in c["authority"]:
            if a.lower().startswith("none"):
                why = a.partition("|")[2].strip()
                out.append('<span class="noauth">No design file yet%s</span>' % (": " + esc(why) if why else ""))
                continue
            sid, _, sect = [x.strip() for x in a.partition(">")]
            s = sources.get(sid)
            if not s:
                err("%s: authority '%s' is not an id in sources.txt" % (rel(c["file"]), sid))
                continue
            if c not in s["cited_by"]:
                s["cited_by"].append(c)
            label = esc(s["title"]) + (', "%s"' % esc(sect) if sect else "")
            hit = []
            if sect and s["kind"] in ("mirror", "cite") and not s.get("missing"):
                hit = [h for h in s["headings"] if h[1].lower().startswith(sect.lower())]
                if not hit:
                    warn("%s: no heading starting '%s' in design file '%s'"
                         % (rel(c["file"]), sect, sid))
            if s["kind"] == "cite":
                out.append(label)
                continue
            href = up + s["href"]
            if hit:
                href += "#" + hit[0][2]
            out.append('<a href="%s">%s</a>' % (esc(href), label))
        return "; ".join(out)

    def attached_html(c):
        out = []
        for a in c["attached"]:
            sid, _, label = [x.strip() for x in a.partition("|")]
            s = sources.get(sid)
            if not s or s["kind"] not in ("attach", "link"):
                err("%s: attached '%s' must be an attach or link id in sources.txt" % (rel(c["file"]), sid))
                continue
            out.append('<a class="attached" href="%s">%s</a>' % (esc(s["href"]), esc(label or s["title"])))
        return " ".join(out)

    def wikilink(target, text):
        sysid, _, cid = target.partition("/")
        if sysid not in sysmap or (cid and (sysid, cid) not in cmap):
            err("link [[%s]] points at nothing" % target)
            return esc(text or target)
        label = text or (cmap[(sysid, cid)]["title"] if cid else sysmap[sysid]["title"])
        return '<a href="%s.html%s">%s</a>' % (sysid, "#" + cid if cid else "", esc(label))

    def md(text, hshift=2, idprefix=""):
        return Md(hshift=hshift, idprefix=idprefix, wikilink=wikilink).render(text)

    # --- friend's-view lint
    def friend_check(where, text):
        for pat in FRIEND_BANNED:
            m = re.search(pat, text)
            if m:
                err("%s: '%s' shows machinery in the friend's view; say it plainly or move it to '== detail'"
                    % (where, m.group(0)))

    friend_check("site.txt", " ".join([site["intro"], site["tagline"], site["update"]]
                                      + [" ".join(r[::2]) for r in split_rows(site["play"])]
                                      + [" ".join(r[1:4] + r[5:]) for r in split_rows(site["next"])]))
    for s in systems:
        friend_check(rel(s["file"]), " ".join([s["title"], s["line"], s["summary"], s["opening"], s["demo"]]))
        for c in s["concepts"]:
            friend_check(rel(c["file"]), " ".join([c["title"], c["note"], c["summary"], c["board"], c["facts"]]))
            if len(c["summary"]) > 700:
                warn("%s: the summary is %d characters; a friend reads it in a few seconds at under 500"
                     % (rel(c["file"]), len(c["summary"])))
            for t in c["also_in"]:
                if t not in sysmap:
                    err("%s: also-in '%s' is not a system folder" % (rel(c["file"]), t))

    # --- concept blocks
    def open_rows(c):
        return split_rows(c["open"])

    def numbers_html(c):
        """The dense layer of one concept."""
        o = open_rows(c)
        d = []
        if c["comparison"]:
            d.append(md(c["comparison"]))
        if c["detail"]:
            d.append('<div class="detail">%s</div>' % md(c["detail"], idprefix=c["id"] + "-"))
        if c["words"]:
            rows = split_rows(c["words"])
            d.append('<details class="fold"><summary>The words behind it (%d)</summary><div class="words">'
                     % len(rows))
            for r in rows:
                if len(r) < 2:
                    err("%s: a '== words' line needs 'date | words'" % rel(c["file"]))
                    continue
                d.append('<figure><blockquote>%s</blockquote><figcaption>%s%s</figcaption></figure>' % (
                    md(r[1]), esc(r[0]), " &middot; " + Md(wikilink=wikilink).inline(r[2]) if len(r) > 2 else ""))
            d.append("</div></details>")
        if o:
            d.append('<h3>Still open</h3><ul class="open">')
            for r in o:
                d.append("<li>%s%s</li>" % (Md(wikilink=wikilink).inline(r[0]),
                         ' <span class="default">Default: %s</span>' % Md(wikilink=wikilink).inline(r[1]) if len(r) > 1 else ""))
            d.append("</ul>")
        if c["history"]:
            d.append('<details class="fold"><summary>Earlier versions and what was turned down</summary>'
                     '<div class="history">%s</div></details>' % md(c["history"], idprefix=c["id"] + "-h-"))
        meta = ["Authority: " + authority_html(c)]
        if c["updated"]:
            meta.append("last decision " + nice_date(c["updated"]))
        d.append('<p class="meta">%s.</p>' % " &middot; ".join(meta))
        return "\n".join(d)


    def board_html(c):
        stages = ("Shape", "Texture", "Movement", "Passed")
        words = {"yes": "Passed", "look": "In review", "work": "In progress", "pending": "Awaiting pass"}
        rows = []
        row_ids = set()
        finished = coats = reviews = in_game = 0
        for r in split_rows(c["board"]):
            if len(r) < 7 or any(x not in ("yes", "look", "work") for x in r[3:6]) \
                    or r[2] not in ("yes", "no") or r[6] not in ("yes", "no"):
                err("%s: invalid animal board row: %s" % (rel(c["file"]), " | ".join(r)))
                continue
            icon, name = r[:2]
            row_id = "%s-board-%s" % (c["id"], slug(name))
            if row_id in row_ids:
                err("%s: duplicate animal board ID '%s'" % (rel(c["file"]), row_id))
                continue
            row_ids.add(row_id)
            game = r[2] == "yes"
            availability = "In the game" if game else "In development"
            search_item(name, "Animal progress", "%s.html#%s" % (c["system"]["id"], row_id), availability)
            states = r[3:6] + ["yes" if r[6] == "yes" else "pending"]
            finished += r[6] == "yes"
            coats += r[3:5] == ["yes", "yes"]
            reviews += "look" in states
            in_game += game
            cells = []
            for stage, state in zip(stages, states):
                cells.append('<span class="cell" role="img" aria-label="%s: %s" title="%s: %s">'
                             '<small>%s</small><i class="seg s-%s"></i><span class="state">%s</span></span>'
                             % (stage, words[state], stage, words[state], stage, state, words[state]))
            portrait = illustration("animals", name) or "assets/" + slug(name) + ".png"
            dark = dark_portrait(name)
            picture = ('<img class="portrait%s" src="%s" alt="" loading="lazy" width="144" height="94">'
                       % (" light-only" if dark else "", portrait)
                       + ('<img class="portrait dark-only" src="%s" alt="" loading="lazy" width="144" height="94">' % dark if dark else "")
                       if portrait in files else '<span class="bicon" aria-hidden="true">%s</span>' % esc(icon))
            note = Md(wikilink=wikilink).inline(r[7]) if len(r) > 7 else ""
            rows.append('<li class="brow" id="%s" data-game="%d" data-review="%d"><div class="animal">%s<div><h3>%s</h3>'
                        '<small class="bin%s">%s</small></div></div><div class="stages">%s</div>'
                        '<p class="bnote">%s</p></li>'
                        % (row_id, game, "look" in states, picture, esc(name), " available" if game else "",
                           availability, "".join(cells), note))
        if not rows:
            return ""
        key = "".join('<span><i class="seg s-%s"></i>%s</span>' % (state, label)
                      for state, label in words.items())
        summary = "%d finished and passed, %d with shape and texture passed." % (finished, coats)
        filters = ('<div class="board-filters" role="group" aria-label="Filter animals" hidden>'
                   '<label><input type="checkbox" value="game"> In the game <b>%d</b></label>'
                   '<label><input type="checkbox" value="review"> Awaiting review <b>%d</b></label>'
                   '<span class="filter-count" role="status"></span></div>' % (in_game, reviews))
        control = "words-" + c["id"]
        return ('<section class="board" id="%s-board"><input class="board-switch" type="checkbox" '
                'id="%s" aria-label="Show animal progress in words"><header class="boardtop"><div>'
                '<h2>Animal progress</h2><span class="bcount">%d entries</span></div>'
                '<label class="switch" for="%s"><span class="sw-a">Marks</span><span class="sw-b">Words</span></label>'
                '</header><p class="board-summary">%s</p>%s<div class="bkey">%s</div>'
                '<div class="boardhead" aria-hidden="true"><span>Animal</span><div class="stages">%s</div>'
                '<span>Observation</span></div><ol class="brows">%s</ol></section>'
                % (c["id"], control, len(rows), control, summary, filters, key,
                   "".join("<span>%s</span>" % stage for stage in stages), "".join(rows)))

    def facts_html(c):
        """A '== facts' section: up to five tiles, 'value | what it is'."""
        rows = split_rows(c["facts"])
        if not rows:
            return ""
        if len(rows) > 5:
            warn("%s: %d facts; five or fewer read at a glance" % (rel(c["file"]), len(rows)))
        tiles = []
        for r in rows:
            if len(r) != 2:
                err("%s: a '== facts' line is 'value | what it is': %s" % (rel(c["file"]), " | ".join(r)))
                continue
            if len(r[0]) > 16:
                warn("%s: fact value '%s' is long; keep it to a few characters" % (rel(c["file"]), r[0]))
            tiles.append('<li><b>%s</b><span>%s</span></li>' % (esc(r[0]), Md(wikilink=wikilink).inline(r[1])))
        return '<ul class="facts">%s</ul>' % "".join(tiles)

    lands_by_people = {}
    for concept in sysmap.get("world", {}).get("concepts", []):
        for line in concept["atlas"].splitlines():
            row = Md.cells(line)
            if len(row) < 5:
                continue  # The atlas renderer diagnoses malformed rows.
            for key in set(re.findall(r"\[\[peoples/([a-z0-9-]+)(?=\||\])", row[4])):
                lands_by_people.setdefault(key, []).append(row[0])

    def entry_html(c, key, borrowed=False):
        """One entry. Closed: name and status. A tap opens the rest; the
        design details have their own tap. Full detail opens all."""
        mark = mark_of(c)
        paras = [p for p in re.split(r"\n\s*\n", c["summary"].strip()) if p.strip()]
        first = " ".join(x.strip() for x in paras[0].split("\n"))
        lead, tail = split_sentence(first)
        inline = Md(wikilink=wikilink).inline
        o = open_rows(c)
        h = ['<section class="entry%s" id="%s">' % (" borrowed" if borrowed else "", key),
             '<input type="checkbox" class="morecb" id="more-%s" aria-label="Open: %s">' % (key, esc(c["title"])),
             '<div class="row"><div class="etext"><h2><label for="more-%s">%s</label></h2>'
             '<p class="estatus"><span class="chip m-%s">%s%s</span>%s</p>'
             '<p class="eline">%s%s</p></div><span class="chev" aria-hidden="true"></span></div>'
             % (key, esc(c["title"]), mark, seal(mark, 13), MARK_LABEL[mark],
                '<span class="opencount">%d still open</span>' % len(o) if o and not borrowed else "",
                inline(lead), ' <span class="rest">%s</span>' % inline(tail) if tail else ""),
             '<div class="body">']
        if c["system"]["id"] == "peoples" and c["id"] in lands_by_people:
            land_links = ['<a href="world.html#land-%s">%s</a>' % (slug(name), esc(name))
                          for name in lands_by_people[c["id"]]]
            h.append('<p class="people-lands">On the world map &middot; %s</p>' % " / ".join(land_links))
        if len(paras) > 1:
            h.append('<div class="summary">%s</div>' % md("\n\n".join(paras[1:])))
        if c["facts"] and not borrowed:
            h.append(facts_html(c))
        if c["note"]:
            h.append('<p class="marginal">%s</p>' % esc(c["note"]))
        if borrowed:
            h.append('<p class="from">Part of <a href="%s.html#%s">%s</a>.</p>'
                     % (c["system"]["id"], c["id"], esc(c["system"]["title"])))
        else:
            att = attached_html(c)
            if att:
                h.append('<p class="attach">%s</p>' % att)
            h.append('<details class="numbers world-more" id="%s--numbers"><summary>Design details</summary>%s</details>'
                     % (key, numbers_html(c)))
        h.append("</div></section>")
        return "\n".join(h)

    def atlas_html(c):
        inline = Md(wikilink=wikilink).inline
        pins, options, lands = [], [], []
        seen = set()
        for line in c["atlas"].splitlines():
            if not line.strip():
                continue
            row = Md.cells(line)
            # Md.cells accepts an outer table border. Keep an empty final field here.
            if len(row) == 5 and line.rstrip().endswith("|"):
                row.append("")
            if len(row) != 6:
                err("%s: an atlas land needs six fields" % rel(c["file"]))
                continue
            name, point, habitat, terrain, people, places = row
            land_id = "land-" + slug(name)
            coords = point.split(",")
            if (land_id in seen or not name or not terrain or not people
                    or not re.fullmatch(r"[a-z0-9-]+", habitat) or len(coords) != 2
                    or any(not re.fullmatch(r"\d{1,3}(?:\.\d+)?", v.strip())
                           or float(v) > 100 for v in coords)):
                err("%s: invalid atlas land, habitat or map position for %s" % (rel(c["file"]), name))
                continue
            seen.add(land_id)
            search_item(name, "World atlas", "%s.html#%s" % (c["system"]["id"], land_id),
                        plain(split_sentence(terrain)[0]), plain(terrain + " " + places))
            x, y = (float(v) for v in coords)
            label_class = " align-end" if x > 80 else ""
            pins.append('<a class="land-pin%s" href="#%s" style="left:%g%%;top:%g%%" aria-label="%s">'
                        '<i aria-hidden="true"></i><span>%s</span></a>' %
                        (label_class, land_id, x, y, esc(name), esc(name)))
            options.append('<option value="%s">%s</option>' % (land_id, esc(name)))
            chart = sources.get("animal-map", {}).get("href")
            atlas_url = "%s.html#%s" % (c["system"]["id"], land_id)
            if chart in attach_text:
                atlas_returns[land_id] = [name, atlas_url]
                chart += "?from=" + land_id
            link = ('<a class="wildlife-link" href="%s#land-%s">See wildlife on the map <span aria-hidden="true">→</span></a>'
                    % (esc(chart), esc(habitat))) if chart else ""
            lands.append('<details class="land-card" id="%s" tabindex="-1"%s><summary>%s</summary>'
                         '<p class="terrain">%s</p><dl><dt>People</dt><dd>%s</dd>%s</dl>%s</details>' %
                         (land_id, " open" if not lands else "", esc(name), inline(terrain), inline(people),
                          '<dt>Places</dt><dd>%s</dd>' % inline(places) if places else "", link))
        key = esc(c["id"])
        return ('<section class="atlas" id="%s" aria-label="%s"><figure class="atlas-figure">'
                '<figcaption>Planned world</figcaption><div class="atlas-sheet"><img src="assets/world-atlas.jpg" '
                'alt="Map of the lands around the Middle Sea" width="2048" height="1755">'
                '<nav aria-label="Lands on the map">%s</nav></div>'
                '<button type="button" class="atlas-jump" hidden></button></figure>'
                '<div class="atlas-info"><label class="atlas-picker" hidden>Choose a land<select>%s</select></label>'
                '<div class="land-cards">%s</div></div></section>'
                '<details class="world-more world-background" id="%s--numbers"><summary>World size and design notes</summary>'
                '<div class="numbers">%s%s<p class="marginal">%s</p>%s%s</div></details>' %
                (key, esc(c["title"]), "".join(pins), "".join(options), "".join(lands), key,
                 md(c["summary"]), facts_html(c), esc(c["note"]), attached_html(c), numbers_html(c)))

    def route_html(title, description, entries):
        return ('<details class="world-route" id="route-%s"><summary><strong>%s</strong><span>%s</span></summary>'
                '<div class="route-entries">%s</div></details>' %
                (slug(title), esc(title), esc(description), "".join(entry_html(c, key, borrowed)
                                                       for key, c, borrowed in entries)))

    def grouped_chapter(s, borrowed):
        parts = []
        entries = {}
        for c in s["concepts"]:
            if c["atlas"]:
                parts.append(atlas_html(c))
            else:
                entries[c["id"]] = (c["id"], c, False)
        for c in borrowed:
            key = c["system"]["id"] + "-" + c["id"]
            entries[key] = (key, c, True)
        heading = "Explore the world" if s["id"] == "world" else "Browse topics"
        parts.append('<section class="world-guides" id="chapter-concepts"><h2>%s</h2>' % heading)
        routes = [line for line in s["routes"].splitlines() if line.strip()]
        for line in routes:
            row = Md.cells(line)
            if len(row) != 3:
                err("%s: a route needs a title, description and concept IDs" % rel(s["file"]))
                continue
            title, description, keys = row
            group = []
            for key in keys.split():
                if key not in entries:
                    err("%s: unknown or repeated route entry '%s'" % (rel(s["file"]), key))
                else:
                    group.append(entries.pop(key))
            parts.append(route_html(title, description, group))
        if entries and routes:
            parts.append(route_html("More to explore", "", entries.values()))
        elif entries:
            # A chapter with no routes yet lists its entries in one open group.
            parts.append('<div class="route-entries">%s</div>' % "".join(
                entry_html(c, key, is_borrowed) for key, c, is_borrowed in entries.values()))
        parts.append("</section>")
        return "\n".join(parts)

    def demo_html(s):
        armour = s["id"] == "armour"
        rows = split_rows(s["demo"])
        if len(rows) != 3 or any(len(row) != 2 for row in rows):
            err("%s: the illustrated demo needs three label | description rows" % rel(s["file"]))
            return ""
        title = "Try the armour layers" if armour else "Read the HUD"
        group = "armour" if armour else "hud"
        controls, panes = [], []
        for i, (label, description) in enumerate(rows):
            control = "%s-view-%d" % (group, i)
            controls.append('<label><input type="radio" name="%s-view" id="%s" value="%d"%s>'
                            '<span>%s</span></label>' % (group, control, i, " checked" if i == 0 else "", esc(label)))
            if armour:
                visual = ('<div class="armour-paper"><div class="armour-crop"><img src="assets/armour-layers.jpg" '
                          'width="1320" height="660" style="--shift:%d%%" alt="%s on a dress form"></div></div>' %
                          (-100 * i, esc(label)))
            else:
                visual = ('<div class="hud-scene" aria-hidden="true"><span class="hud-caption">HUD diagram</span>'
                          '<div class="hud-aim"></div><div class="hud-charge"></div>'
                          '<span class="hud-prompt"><kbd>F</kbd> Open</span>'
                          '<div class="hud-bars"><i>Health</i><i>Stamina</i></div></div>')
            link = (wikilink("armour/layers", "How the layers work") if armour else
                    wikilink("interface/hud" if i == 0 else "interface/aim-and-target", "Read the HUD notes" if i == 0 else "Aiming and prompts"))
            panes.append('<div class="demo-pane state-%d">%s<div class="demo-copy"><h3>%s</h3><p>%s</p>%s</div></div>'
                         % (i, visual, esc(label), esc(description), link))
        return ('<fieldset class="chapter-demo demo-%s"><legend>%s</legend><div class="demo-switch">%s</div>%s</fieldset>'
                % (group, title, "".join(controls), "".join(panes)))

    def chapter_opening(s):
        key = s["id"]
        parts = []
        if key == "peoples":
            roster = cmap[("peoples", "overview")]["roster"]
            groups = []
            for row in split_rows(roster):
                if len(row) != 2:
                    err("peoples/overview: a roster row needs a playability label and people links")
                    continue
                groups.append("<dt>%s</dt><dd>%s</dd>" % (esc(row[0]), Md(wikilink=wikilink).inline(row[1])))
            parts.append('<section class="roster" id="meet-the-peoples"><h2>Meet the peoples</h2><dl>%s</dl></section>'
                         % "".join(groups))
        # A Markdown heading starts one invitation. Links use the concept's permanent ID.
        for chunk in re.split(r"^## ", s["opening"], flags=re.M):
            if not chunk.strip():
                continue
            title, _, body = chunk.partition("\n")
            content = md(body.strip())
            if key == "creatures" and not parts and s["attached"]:
                content += '<p>%s</p>' % attached_html(s)
            if key == "peoples" and s["attached"]:
                content += '<p class="planner-link">%s</p>' % attached_html(s)
            parts.append('<section><h2>%s</h2>%s</section>' % (esc(title.strip()), content))
        if key == "inventory":
            comparison = cmap[("inventory", "packs")]["comparison"]
            rows = [Md.cells(line) for line in comparison.splitlines() if line.strip()]
            # The same authored table feeds the full reference and this compact view.
            columns = ["Pack", "Weight", "Slots in all", "In the game today"]
            if not rows or any(col not in rows[0] for col in columns):
                err("inventory/packs: comparison needs columns for pack, weight and both slot totals")
            else:
                indices = [rows[0].index(col) for col in columns]
                compact = ["| Pack | Empty weight | Planned slots | Slots in game |", "|---|---:|---:|---:|"]
                for row in rows[2:]:
                    if len(row) <= max(indices):
                        err("inventory/packs: incomplete pack comparison row")
                        continue
                    compact.append("| " + " | ".join(row[i] or "—" for i in indices) + " |")
                parts.append('<div class="pack-comparison" id="pack-sizes">%s</div>' % md("\n".join(compact)))
        if s["demo"]:
            parts.append(demo_html(s))
        if not parts:
            return ""
        anchor = ' id="creature-guides"' if key == "creatures" else ""
        return '<div class="chapter-opening opening-%s"%s>%s</div>' % (esc(key), anchor, "\n".join(parts))

    def home_html(s):
        out = []
        for a in s["home"]:
            if a.lower().startswith("none"):
                why = a.partition("|")[2].strip()
                out.append('<span class="noauth">This system has no design file of its own%s</span>'
                           % (": " + esc(why) if why else ""))
                continue
            src = sources.get(a)
            if not src:
                err("%s: home '%s' is not an id in sources.txt" % (rel(s["file"]), a))
            elif src["kind"] == "cite":
                out.append(esc(src["title"]))
            else:
                out.append('<a href="%s">%s</a>' % (esc(src["href"]), esc(src["title"])))
        return "; ".join(out)

    all_open = []
    for s in systems:
        borrowed = [c for t in systems for c in t["concepts"] if s["id"] in c["also_in"]]
        s["borrowed"] = borrowed
        if s["id"] == "world":
            b = ['<article class="book world-book"><header class="world-head"><h1>%s</h1>'
                 '<div><p>%s</p><a href="#walkable-land">Visit River Yard</a>'
                 '<a href="#chapter-concepts">Browse the world guide</a></div></header>' %
                 (esc(s["title"]), Md().inline(s["line"]))]
        else:
            plate = chapter_plate(s)
            # A chapter that opens on its own demo or on the animal board leaves the plate out.
            art = ('<img class="chapter-plate" src="%s" width="260" height="160" alt="">' % plate
                   if plate and not s["demo"] and s["id"] != "creatures" else "")
            b = ['<article class="book feature-book"><header class="feature-head"><div><h1>%s</h1>'
                 '<p>%s</p></div>%s</header>' % (esc(s["title"]), Md().inline(s["line"]), art)]
        chapter_notes = []
        if s["concepts"] or s["summary"] or s["detail"] or s["home"]:
            chapter_notes.append('<details class="chapter-notes"><summary>Chapter notes and progress</summary>')
            if s["summary"]:
                chapter_notes.append('<div class="lede">%s</div>' % md(s["summary"]))
            if s["concepts"]:
                chapter_notes.append('<p class="chaptally">%s<span>%s</span></p>' % (sbar(s["concepts"]), tally(s["concepts"])))
                chapter_notes.append(keyline())
            if s["detail"]:
                chapter_notes.append('<div class="sysdetail">%s</div>' % md(s["detail"], idprefix="sys-"))
            if s["home"]:
                chapter_notes.append('<p class="meta">Design file: %s.</p>' % home_html(s))
            chapter_notes.append('</details>')
        # What a reader can do comes first; the progress board follows it.
        if s["opening"] or s["demo"]:
            b.append(chapter_opening(s))
        boards = [c for c in s["concepts"] if c["board"]]
        if boards:
            b.append('<a class="skip-board" href="#chapter-concepts">Skip to topics</a>')
            for c in boards:
                b.append('<details class="board-drawer" open><summary>Animal art progress</summary>%s</details>'
                         % board_html(c))
        if s["attached"] and not (s["opening"] and s["id"] in ("peoples", "creatures")):
            b.append('<p class="attach">%s</p>' % attached_html(s))
        if not s["filled"]:
            b.append('<p class="stub">Not yet written. The design exists; this chapter has not been written from it yet.</p>')
        if s["concepts"] or borrowed:
            b.append(grouped_chapter(s, borrowed))
        b.extend(chapter_notes)
        b.append('<p class="turn"><a href="index.html">Back to the contents</a></p></article>')
        for c in s["concepts"]:
            for r in open_rows(c):
                all_open.append((s, c, r))
        files[s["id"] + ".html"] = page(site, systems, s["title"], "\n".join(b), here=s["id"], desc=s["line"])

    # --- front page: what the game is, what a player does, where to go next
    def play_html():
        """'== play' in site.txt. Each line names a concept, and the concept's own
        status decides whether the line sits under today's game or the design."""
        inline = Md(wikilink=wikilink).inline
        intro, today, planned = [], [], []
        for raw in site["play"].splitlines():
            raw = raw.strip()
            if not raw or raw.startswith("#"):
                continue
            if " | " not in raw:
                intro.append(raw)
                continue
            row = [x.strip() for x in raw.split(" | ")]
            key = tuple(row[1].split("/")) if len(row) == 3 else ()
            if key not in cmap:
                err("site.txt: a '== play' line is 'title | system/concept | sentence': %s" % raw)
                continue
            mark = mark_of(cmap[key])
            item = ('<li><a href="%s.html#%s"><span class="play-title">%s</span><span class="play-line">%s</span>'
                    '<span class="chip m-%s">%s%s</span></a></li>'
                    % (key[0], key[1], esc(row[0]), inline(row[2]), mark, seal(mark, 13), MARK_LABEL[mark]))
            (today if mark in ("ingame", "partly") else planned).append(item)
        if not today and not planned:
            return ""
        out = ['<section class="home-play" aria-labelledby="home-play-title"><h2 id="home-play-title">What you’ll do</h2>']
        if intro:
            out.append('<p class="play-intro">%s</p>' % inline(" ".join(intro)))
        for label, items in (("In the game today", today), ("Designed, not in the game yet", planned)):
            if items:
                out.append('<h3 class="play-group">%s</h3><ul class="play-list">%s</ul>' % (label, "".join(items)))
        out.append("</section>")
        return "".join(out)

    def next_rows():
        return [row for row in split_rows(site["next"])]

    def next_html():
        """'== next' in site.txt: a few pictured ways into the chapters."""
        inline = Md(wikilink=wikilink).inline
        pages = {x["id"] + ".html" for x in systems} | {"open.html"}
        cards = []
        for row in next_rows():
            if len(row) not in (5, 6):
                err("site.txt: a '== next' line is 'picture | title | sentence | link words | where': %s" % " | ".join(row))
                continue
            picture, title, text, label, where = row[:5]
            name = "assets/" + picture
            if name not in files:
                path = theme / name
                if not re.fullmatch(r"[\w/-]+\.(?:jpg|png)", picture) or not path.is_file():
                    err("site.txt: '== next' picture '%s' is not a file under theme/assets" % picture)
                    continue
                files[name] = path.read_bytes()
            href = where
            if where in sources and sources[where].get("href"):
                href = sources[where]["href"]
            elif where.partition("#")[0] not in pages or not re.fullmatch(r"[\w-]+\.html(#[\w-]+)?", where):
                err("site.txt: '== next' leads to '%s', which is not a page of the site or a link in the source list" % where)
                continue
            caption = '<figcaption>%s</figcaption>' % inline(row[5]) if len(row) == 6 else ""
            cards.append('<li><a href="%s"><figure><img class="%s" src="%s" alt="" loading="lazy">%s</figure>'
                         '<span class="next-copy"><span class="next-title">%s</span><span class="next-line">%s</span>'
                         '<span class="next-link">%s <span aria-hidden="true">→</span></span></span></a></li>'
                         % (esc(href), "next-plate" if picture.startswith("chapters/") else "next-photo", name, caption,
                            esc(title), inline(text), esc(label)))
        if not cards:
            return ""
        return ('<section class="home-next" aria-labelledby="home-next-title"><h2 id="home-next-title">Where to go next</h2>'
                '<ul>%s</ul></section>' % "".join(cards))

    allc = [c for s in systems for c in s["concepts"]]
    b = ['<header class="home-hero"><div class="home-lead"><h1>%s</h1>'
         '<p class="home-tagline">%s</p><div class="lede">%s</div></div>'
         '<figure class="landscape-frame"><div class="landscape-window"><img src="assets/home-river-1280.jpg" '
         'srcset="assets/home-river-720.jpg 720w, assets/home-river-1280.jpg 1280w" '
         'sizes="(max-width: 720px) 90vw, (max-width: 1300px) 55vw, 700px" width="1280" height="720" '
         'alt="Sunlight falls across a wooded riverbank and reflects off the water" fetchpriority="high"></div>'
         '<figcaption>Riverbank &middot; Landscape development capture</figcaption></figure>'
         '<div class="home-start"><a class="home-primary" href="world.html#walkable-land">What’s in the game</a>'
         '<a href="world.html#the-lands">Explore the world atlas</a></div></header>'
         % (esc(site["name"]), esc(site["tagline"]), md(site["intro"]))]
    b.append('<div class="book">')
    b.append(play_html())
    b.append(next_html())
    b.append(finder_html(inline=True))
    # Use public summaries for discovery and give a few common questions direct answers.
    aliases = {
        ("world", "walkable-land"): ("what can i do today", "what is in the game", "playable area", "river yard"),
        ("peoples", "creator"): ("build a character", "make a character", "character creation", "create a character"),
        ("creatures", "where-they-live"): ("where do lions live", "animal habitats", "wildlife by land"),
        ("creatures", "keeping-mounts"): ("taming horse", "tame a horse", "get a horse"),
        ("creatures", "taming"): ("tame animals",),
    }

    def visible(text):
        return html.unescape(re.sub("<[^>]+>", "", Md(wikilink=wikilink).inline(text)))

    for c in allc:
        chapter = c["system"]
        key = (chapter["id"], c["id"])
        first = " ".join(re.split(r"\n\s*\n", c["summary"].strip())[0].splitlines())
        lead, _ = split_sentence(first)
        search_item(c["title"], chapter["title"], "%s.html#%s" % key, visible(lead),
                    visible(c["summary"]), aliases.get(key, ()))
    for key, label, description, terms in (
        ("planner", "Character planner", "Try a build in the planner.", ("build a character", "plan a character")),
        ("animal-map", "Animal map", "See where wildlife lives across Middlerealm.", ("wildlife map", "habitat map")),
    ):
        tool = sources.get(key)
        if tool and (href := tool.get("href")) and (href.startswith("https://") or href in files):
            search_item(label, "Tool", href, description, aliases=terms)
    files["search-index.js"] = "const siteSearchIndex = " + json.dumps(
        search_items, ensure_ascii=False, separators=(",", ":")) + ";\n"
    recent = sorted((c for c in allc if c["updated"]), key=lambda c: c["updated"], reverse=True)[:12]
    if site["update"]:
        b.append('<section class="site-update" aria-label="Site update">'
                 '<p class="update-type">Site update</p><div>%s</div></section>'
                 % md(site["update"], hshift=0, idprefix="update-"))
    b.append('<h2 class="contents">Contents</h2><ol class="toc">')
    for number, s in enumerate(systems, 1):
        unwritten = ' <small class="unwritten">Not yet written</small>' if not s["filled"] else ""
        plate = chapter_plate(s)
        thumb = ('<img class="toc-plate" src="%s" alt="" width="72" height="48" loading="lazy">' % plate
                 if plate else "")
        b.append('<li><a href="%s.html"><span class="num">%s</span><span class="toc-art">%s</span>'
                 '<span class="toc-copy"><span class="ttl">%s</span>%s<span class="toc-line">%s</span></span></a></li>'
                 % (s["id"], roman(number), thumb, esc(s["title"]), unwritten, esc(plain(s["line"]))))
    b.append("</ol>")
    d = ['<details class="chapter-notes home-progress" id="progress"><summary>How far along the design is</summary>',
         '<h3 class="sec">What the marks mean</h3><dl class="legend">']
    for k, _, what in MARKS:
        d.append('<div><dt>%s%s</dt><dd>%s</dd></div>' % (seal(k, 18), KEY_LABEL[k], esc(what)))
    d.append('</dl><h3 class="sec">The whole design in numbers</h3>')
    d.append('<div class="tablewrap"><table><thead><tr><th>System</th>%s<th class="r">Open questions</th></tr></thead><tbody>'
             % "".join('<th class="r">%s</th>' % STATUS_LABEL[k] for k in STATUS_ORDER))
    for s in [x for x in systems if x["filled"]]:
        cn = counts(s["concepts"])
        d.append('<tr><td><a href="%s.html">%s</a></td>%s<td class="r">%d</td></tr>' % (
            s["id"], esc(s["title"]), "".join('<td class="r">%s</td>' % (cn[k] or "") for k in STATUS_ORDER),
            sum(len(open_rows(c)) for c in s["concepts"])))
    d.append("</tbody></table></div>")
    d.append('<p><a href="open.html">All %d open questions</a></p>' % len(all_open))
    if recent:
        d.append('<h3 class="sec">Recent design decisions</h3><ul class="recent">')
        for c in recent:
            d.append('<li><span class="when">%s</span> %s <a href="%s.html#%s">%s</a> <span class="in">%s</span></li>' % (
                nice_date(c["updated"]), seal(mark_of(c), 14, KEY_LABEL[mark_of(c)]), c["system"]["id"], c["id"],
                esc(c["title"]), esc(c["system"]["title"])))
        d.append("</ul>")
    if site["detail"]:
        d.append(md(site["detail"]))
    d.append("</details>")
    b.append("\n".join(d))
    b.append("</div>")
    files["index.html"] = page(site, systems, site["name"], "\n".join(b), home=True, switch=False)

    # --- open questions
    b = ['<article class="book feature-book"><header class="feature-head"><div><h1>Open questions</h1>'
         '<p>Everything still waiting on a decision, in one place. Each one links back to where it sits.</p>'
         "</div></header>"]
    last = None
    for s, c, r in all_open:
        if s is not last:
            if last is not None:
                b.append("</ul>")
            b.append('<h2 class="sec">%s</h2><ul class="open big">' % esc(s["title"]))
            last = s
        b.append('<li><a class="where" href="%s.html#%s--numbers">%s</a> %s%s</li>' % (
            s["id"], c["id"], esc(c["title"]), Md(wikilink=wikilink).inline(r[0]),
            ' <span class="default">Default: %s</span>' % Md(wikilink=wikilink).inline(r[1]) if len(r) > 1 else ""))
    if last is not None:
        b.append("</ul>")
    b.append('<p class="turn"><a href="index.html">Back to the contents</a></p></article>')
    files["open.html"] = page(site, systems, "Open questions", "\n".join(b), switch=False)

    for sid, (body, ds, dl) in mirror_md.items():
        s = sources[sid]
        note = ['<p class="mirrornote">A copy of the design file <strong>%s</strong>, as it stood at the last build. '
                'This file is the authority for what it covers.' % esc(s["title"])]
        if ds or dl:
            note.append(" Left out of this public copy: %s." % " and ".join(
                x for x in ["%d section%s" % (len(ds), "" if len(ds) == 1 else "s") if ds else "",
                            "%d line%s" % (dl, "" if dl == 1 else "s") if dl else ""] if x))
        note.append("</p>")
        files[s["href"]] = page(site, systems, s["title"],
                                "".join(note) + '<article class="mirror">%s</article>' % body,
                                up="../", switch=False)

    # The animal map uses only public atlas destinations as return links.
    chart = sources.get("animal-map", {}).get("href")
    if atlas_returns and chart in attach_text:
        payload = json.dumps(atlas_returns, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
        attach_text[chart] = attach_text[chart].replace(
            '<script src="../map-lands.js">', '<script type="application/json" id="atlas-returns">%s</script>'
            '<script src="../map-lands.js">' % payload, 1)
        files[chart] = attach_text[chart].encode("utf-8")

    # Match each page to its own stylesheet and script revisions after the
    # search index is generated. Older cached assets can still serve older pages.
    revisions = {name: sha(data.encode("utf-8")) for name, data in files.items()
                 if "/" not in name and name.endswith((".css", ".js")) and isinstance(data, str)}
    asset_ref = re.compile(r'\b(?:href|src)="(?:\.\./)?([\w.-]+\.(?:css|js))"')

    def version_ref(match):
        version = revisions.get(match[1])
        return '%s?v=%s"' % (match[0][:-1], version) if version else match[0]

    for path, data in files.items():
        if path.endswith(".html") and isinstance(data, str):
            files[path] = asset_ref.sub(version_ref, data)
    if chart in attach_text:
        attach_text[chart] = asset_ref.sub(version_ref, attach_text[chart])
        files[chart] = attach_text[chart].encode("utf-8")

    # --- never-list over everything written
    for path, data in files.items():
        if isinstance(data, bytes):
            data = attach_text.get(path)
            if data is None:
                continue  # a picture: the screen cannot read it
        low = data.lower()
        for word in site["never"]:
            if word.lower() in low:
                err("'%s' must never appear on the site, but is in %s (see never.local.txt)" % (word, path))

    # --- what changed upstream
    for sid in changed:
        cited = ", ".join("%s/%s" % (c["system"]["id"], c["id"]) for c in sources[sid]["cited_by"])
        print("SOURCE CHANGED since the last build: %s. Concepts that cite it: %s" % (sid, cited or "none"))

    for w in dict.fromkeys(warnings):
        print("warning: " + w)
    if errors:
        for e in dict.fromkeys(errors):
            print("ERROR: " + e)
        print("\nNothing was written. Fix the %d error%s above and run again." % (len(errors), "" if len(errors) == 1 else "s"))
        return 1
    if check_only:
        print("Check passed: %d output files, %d warnings. Nothing written (--check)." % (len(files), len(warnings)))
        return 0

    files[".nojekyll"] = b""
    wrote = 0
    for path, data in files.items():
        p = OUT / path
        p.parent.mkdir(parents=True, exist_ok=True)
        data = data if isinstance(data, bytes) else data.encode("utf-8")
        if not p.exists() or p.read_bytes() != data:
            p.write_bytes(data)
            wrote += 1
    stale = [str(p.relative_to(OUT)).replace("\\", "/") for p in OUT.rglob("*")
             if p.is_file() and str(p.relative_to(OUT)).replace("\\", "/") not in files
             and not any(sources[x].get("missing") and sources[x].get("href") == str(p.relative_to(OUT)).replace("\\", "/")
                         for x in sources)]
    for sname in stale:
        print("warning: docs/%s is no longer produced by the build (left in place; move it out by hand)" % sname)
    if not review:
        STATE.write_bytes((json.dumps(new_state, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    print("Built %d files (%d changed), %d concepts in %d systems, %d open questions, %d warnings."
          % (len(files), wrote, len(allc), sum(1 for s in systems if s["filled"]), len(all_open), len(warnings)))
    if not review:
        keep_copy()
    return 0


def keep_copy():
    """Git does not keep the private files, so a second copy of them is made
    after each build, in the folder named in local/copy-to.txt. Copies only:
    it overwrites its own earlier copy and removes nothing."""
    where = LOCAL / "copy-to.txt"
    lines = [x.strip() for x in where.read_text(encoding="utf-8").split("\n")
             if x.strip() and not x.lstrip().startswith("#")] if where.exists() else []
    if not lines:
        print("Second copy of the private files: off (local/copy-to.txt names no folder).")
        return
    private = sorted(LOCAL.iterdir()) + [ROOT / "never.local.txt"]
    try:
        dest = Path(lines[0])
        dest.mkdir(parents=True, exist_ok=True)
        for p in private:
            if p.is_dir():
                shutil.copytree(p, dest / p.name, dirs_exist_ok=True)
            elif p.exists():
                shutil.copy2(p, dest / p.name)
        print("Private files copied: %d, to the folder named in local/copy-to.txt." % len(private))
    except OSError as e:
        print("warning: the second copy of the private files failed: %s" % e)


def keep_bundle():
    """One file holding the whole repository, every branch and its history, in
    the same folder as the second copy. The new one replaces the last only once
    git has verified it. Returns False only if one was wanted and failed."""
    where = LOCAL / "copy-to.txt"
    lines = [x.strip() for x in where.read_text(encoding="utf-8").split("\n")
             if x.strip() and not x.lstrip().startswith("#")] if where.exists() else []
    if not lines:
        print("Whole-site backup: off (local/copy-to.txt names no folder).")
        return True
    dest = Path(lines[0])
    final, new = dest / "ironbound-design.bundle", dest / "ironbound-design.bundle.new"
    try:
        dest.mkdir(parents=True, exist_ok=True)
        for cmd in (["git", "bundle", "create", str(new), "--all"], ["git", "bundle", "verify", str(new)]):
            r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            if r.returncode != 0:
                print("warning: the whole-site backup was NOT made, the last one is kept: %s" % r.stderr.strip())
                return False
        new.replace(final)
    except OSError as e:
        print("warning: the whole-site backup was NOT made: %s" % e)
        return False
    print("Whole-site backup written and verified: %s, in the same folder." % final.name)
    return True


def main():
    for stream in (sys.stdout, sys.stderr):  # a picture in a message must not stop the build
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = sys.argv[1:]
    if "--check" in args:
        return build(check_only=True)
    if "--backup" in args:  # after a commit made by hand
        keep_copy()
        return 0 if keep_bundle() else 1
    rc = build(review="--review" in args)
    if rc == 0 and "--commit" in args:
        i = args.index("--commit")
        msg = args[i + 1] if i + 1 < len(args) else "Update the design site"
        subprocess.run(["git", "add", "-A"], cwd=ROOT, check=True)
        r = subprocess.run(["git", "commit", "-m", msg], cwd=ROOT)
        if r.returncode != 0:
            print("Nothing committed (no changes, or git refused).")
        else:
            print("Committed. Not pushed: publishing is a separate 'git push'.")
        keep_bundle()
    return rc


if __name__ == "__main__":
    sys.exit(main())
