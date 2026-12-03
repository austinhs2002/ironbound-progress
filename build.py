#!/usr/bin/env python3
# Ironbound design site builder.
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
    return {"name": one(head, "name", "Ironbound"),
            "tagline": one(head, "tagline"),
            "never": load_never(),
            "intro": sec.get("intro", ""), "detail": sec.get("detail", "")}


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
             "concepts": [], "file": sf}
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
                 "facts": sc.get("facts", "")}
            for k in sc:
                if k not in ("summary", "detail", "words", "open", "history", "board", "facts"):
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

# The page is a ledger: a contents page, a chapter per system, and one entry per
# concept with a status seal. Seals differ by shape as well as colour.

# Opens whatever the address points at. It waits for the page to be read in,
# because it sits above the content.
SCRIPT = ("<script>(function(){var c=document.getElementById('full');if(!c)return;"
          "try{if(localStorage.getItem('ib-full')==='1')c.checked=true;"
          "c.addEventListener('change',function(){localStorage.setItem('ib-full',c.checked?'1':'0')})}"
          "catch(e){}"
          "function go(){var h=location.hash.slice(1);if(!h)return;"
          "if(h==='full'){c.checked=true;return}"
          "var t=document.getElementById(h);if(!t)return;var e=t.closest('.entry');"
          "if(e){var m=e.querySelector('.morecb');if(m)m.checked=true;"
          "if(t.closest('.numbers')){var n=e.querySelector('.numcb');if(n)n.checked=true;"
          "var d=t.closest('details');if(d)d.open=true}"
          "(t.classList.contains('numbers')?e:t).scrollIntoView()}"
          "else if(t.closest('.dense')){c.checked=true;t.scrollIntoView()}}"
          # again after loading: the browser's own jump to the address comes late
          "document.addEventListener('DOMContentLoaded',go);addEventListener('hashchange',go);"
          "addEventListener('load',function(){setTimeout(go,0)})})();</script>")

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


def page(site, systems, title, body, here="", up="", switch=True, desc=""):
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
    return "\n".join([
        "<!doctype html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        "<title>%s</title>" % esc(title if title == site["name"] else "%s - %s" % (title, site["name"])),
        '<meta name="description" content="%s">' % esc(desc or site["tagline"]),
        '<link rel="stylesheet" href="%ssite.css">' % up, "</head>", "<body>",
        ('<input type="checkbox" id="full" class="viewsw" aria-label="Show full detail">' + SCRIPT) if switch else "",
        '<div class="wrap">', '<header class="top">',
        '<a class="brand" href="%sindex.html">%s<span>design notes</span></a>' % (up, esc(site["name"])),
        sw, "</header>",
        '<nav class="systems" aria-label="Systems">%s</nav>' % "".join(nav),
        "<main>", body, "</main>",
        '<footer><p>A view of the design, not the design itself: each system\'s own design file is the authority. '
        'Numbers are working numbers until they are in the game. What is marked as in the game comes from the installed game\'s code, not from a play-test.</p></footer>',
        "</div>", "</body>", "</html>", ""])


# -------------------------------------------------------------------- build

def build(check_only=False):
    site = load_site()
    sources = load_sources()
    systems = load_systems()
    sysmap = {s["id"]: s for s in systems}
    cmap = {(s["id"], c["id"]): c for s in systems for c in s["concepts"]}
    files = {}  # relative output path -> bytes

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

    friend_check("site.txt intro", site["intro"] + " " + site["tagline"])
    for s in systems:
        friend_check(rel(s["file"]), " ".join([s["title"], s["line"], s["summary"]]))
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
        """A '== board' section: one row per thing, a picture and a four-part bar.
        Row: picture | name | in the game (yes/no) | shape | texture | movement | passed (yes/no) | note.
        Shape, texture and movement are each 'yes' (passed), 'look' (a fix waits
        for the developer's look) or 'work' (still being worked on)."""
        said = {"yes": "passed", "look": "waiting for a look", "work": "being worked on"}
        rows, tot = [], {"all": 0, "ok": 0, "looks": 0, "look": 0, "game": 0}
        for r in split_rows(c["board"]):
            if len(r) < 7 or any(x not in said for x in r[3:6]) or r[2] not in ("yes", "no") \
                    or r[6] not in ("yes", "no"):
                err("%s: a '== board' line is 'picture | name | yes/no | shape | texture | movement | yes/no | note' "
                    "with yes, look or work for the three parts: %s" % (rel(c["file"]), " | ".join(r)))
                continue
            icon, name, game, parts, ok = r[0], r[1], r[2] == "yes", r[3:6], r[6] == "yes"
            note = r[7] if len(r) > 7 else ""
            tot["all"] += 1
            tot["ok"] += ok
            tot["looks"] += parts[0] == "yes" and parts[1] == "yes"
            tot["look"] += "look" in parts
            tot["game"] += game
            label = "; ".join("%s %s" % (n, said[p]) for n, p in zip(("Shape", "Texture", "Movement"), parts))
            label += "; passed by the developer" if ok else "; not yet passed as a whole"
            segs = "".join('<i class="seg p%d s-%s" title="%s: %s"></i>' % (i, p, n, said[p])
                           for i, (n, p) in enumerate(zip(("Shape", "Texture", "Movement"), parts)))
            segs += '<i class="seg p3 s-%s" title="%s"></i>' % (
                "yes" if ok else "work", "Passed by the developer" if ok else "Not yet passed as a whole")
            rows.append('<li class="brow%s"><span class="bicon" aria-hidden="true">%s</span>'
                        '<span class="bname">%s%s</span>'
                        '<span class="bbar" role="img" aria-label="%s">%s</span>'
                        '<span class="bnote">%s</span></li>'
                        % (" done" if ok else "", esc(icon), esc(name),
                           ' <small class="bin">in the game</small>' if game else "",
                           esc(label), segs, Md(wikilink=wikilink).inline(note)))
        if not rows:
            return ""
        key = ('<div class="bkey" aria-hidden="true">'
               '<span><i class="seg p0 s-yes"></i>Shape</span>'
               '<span><i class="seg p1 s-yes"></i>Texture</span>'
               '<span><i class="seg p2 s-yes"></i>Movement</span>'
               '<span><i class="seg p3 s-yes"></i>Passed by the developer</span>'
               '<span class="bsep"></span>'
               '<span><i class="seg pk s-yes"></i>passed</span>'
               '<span><i class="seg pk s-look"></i>a fix is waiting for a look</span>'
               '<span><i class="seg pk s-work"></i>being worked on</span></div>')
        count = ("%d animals: %d finished and passed, %d with shape and texture passed, "
                 "%d with a fix waiting for a look, %d in the game today."
                 % (tot["all"], tot["ok"], tot["looks"], tot["look"], tot["game"]))
        return ('<section class="board" id="%s-board"><h2>%s</h2><p class="bcount">%s</p>%s'
                '<ol class="brows">%s</ol></section>'
                % (c["id"], esc(c["title"]), count, key, "".join(rows)))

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

    def entry_html(c, key, borrowed=False):
        """One line of the ledger. Closed: seal, name, first sentence. A tap
        opens the rest; the numbers have their own tap. Full detail opens all."""
        mark = mark_of(c)
        paras = [p for p in re.split(r"\n\s*\n", c["summary"].strip()) if p.strip()]
        first = " ".join(x.strip() for x in paras[0].split("\n"))
        lead, tail = split_sentence(first)
        inline = Md(wikilink=wikilink).inline
        o = open_rows(c)
        h = ['<section class="entry%s" id="%s">' % (" borrowed" if borrowed else "", key),
             '<input type="checkbox" class="morecb" id="more-%s" aria-label="Open: %s">' % (key, esc(c["title"])),
             '<div class="row">%s<div class="etext"><h2><label for="more-%s">%s</label></h2>'
             '<p class="estatus"><span class="chip m-%s">%s%s</span>%s</p>'
             '<p class="eline">%s%s</p></div><span class="chev" aria-hidden="true"></span></div>'
             % ('<span class="eicon" aria-hidden="true">%s</span>' % esc(c["icon"]) if c["icon"]
                else '<span class="eicon">%s</span>' % seal(mark, 22),
                key, esc(c["title"]), mark, seal(mark, 13), MARK_LABEL[mark],
                '<span class="opencount">%d still open</span>' % len(o) if o and not borrowed else "",
                inline(lead), ' <span class="rest">%s</span>' % inline(tail) if tail else ""),
             '<div class="body">']
        if c["facts"] and not borrowed:
            h.append(facts_html(c))
        if len(paras) > 1:
            h.append('<div class="summary">%s</div>' % md("\n\n".join(paras[1:])))
        if c["note"]:
            h.append('<p class="marginal">%s</p>' % esc(c["note"]))
        if borrowed:
            h.append('<p class="from">Part of <a href="%s.html#%s">%s</a>.</p>'
                     % (c["system"]["id"], c["id"], esc(c["system"]["title"])))
        else:
            att = attached_html(c)
            if att:
                h.append('<p class="attach">%s</p>' % att)
            h.append('<div class="numbers" id="%s--numbers">%s</div>' % (key, numbers_html(c)))
        h.append("</div></section>")
        return "\n".join(h)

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
    for number, s in enumerate(systems, 1):
        borrowed = [c for t in systems for c in t["concepts"] if s["id"] in c["also_in"]]
        s["borrowed"] = borrowed
        b = ['<article class="book">']
        if s["concepts"] or borrowed:
            b.append(keyline())
        b.append('<header class="chaphead"><p class="chapno">Chapter %s</p><h1>%s%s</h1><p class="chapline">%s</p>'
                 % (roman(number), '<span class="hicon" aria-hidden="true">%s</span> ' % esc(s["icon"]) if s["icon"] else "",
                    esc(s["title"]), Md().inline(s["line"])))
        if s["concepts"]:
            b.append('<p class="chaptally">%s<span>%s</span></p>' % (sbar(s["concepts"]), tally(s["concepts"])))
        b.append("</header>")
        if s["summary"]:
            b.append('<div class="lede">%s</div>' % md(s["summary"]))
        if s["attached"]:
            b.append('<p class="attach">%s</p>' % attached_html(s))
        if not s["filled"]:
            b.append('<p class="stub">Not yet written. The design exists; this chapter has not been written from it yet.</p>')
        dd = []
        if s["detail"]:
            dd.append(md(s["detail"], idprefix="sys-"))
        if s["home"]:
            dd.append('<p class="meta">Design file: %s.</p>' % home_html(s))
        if dd:
            b.append('<div class="dense sysdetail">%s</div>' % "\n".join(dd))
        for c in s["concepts"]:
            if c["board"]:
                b.append(board_html(c))
        if s["concepts"]:
            b.append('<nav class="dense onpage" aria-label="In this chapter"><p>In this chapter</p><ol>%s</ol></nav>'
                     % "".join('<li><a href="#%s">%s%s</a></li>'
                               % (c["id"], seal(mark_of(c), 13, KEY_LABEL[mark_of(c)]), esc(c["title"]))
                               for c in s["concepts"]))
            b.append('<div class="entries">%s</div>' % "\n".join(entry_html(c, c["id"]) for c in s["concepts"]))
        if borrowed:
            b.append('<h2 class="divider">Kept under other chapters</h2><div class="entries">%s</div>'
                     % "\n".join(entry_html(c, c["system"]["id"] + "-" + c["id"], borrowed=True) for c in borrowed))
        b.append('<p class="turn"><a href="index.html">Back to the contents</a></p></article>')
        for c in s["concepts"]:
            for r in open_rows(c):
                all_open.append((s, c, r))
        files[s["id"] + ".html"] = page(site, systems, s["title"], "\n".join(b), here=s["id"], desc=s["line"])

    # --- front page: the contents
    allc = [c for s in systems for c in s["concepts"]]
    b = ['<div class="hero"><h1>%s</h1><p class="tagline">%s</p><div class="lede">%s</div></div>'
         % (esc(site["name"]), esc(site["tagline"]), md(site["intro"]))]
    b.append('<div class="book">%s' % keyline())
    newest = max((c["updated"] for c in allc if c["updated"]), default="")
    if newest:
        b.append('<p class="stamp">Newest decision recorded: %s. Nothing here promises a date.</p>' % nice_date(newest))
    b.append('<h2 class="contents">Contents</h2><ol class="toc">')
    for number, s in enumerate(systems, 1):
        right = sbar(s["concepts"]) if s["concepts"] else '<span class="unwritten">not yet written</span>'
        b.append('<li%s><a href="%s.html" title="%s"><span class="num">%s</span><span class="ticon" aria-hidden="true">%s</span>'
                 '<span class="ttl">%s</span><span class="leader"></span>%s</a></li>'
                 % ("" if s["concepts"] else ' class="blank"', s["id"], esc(plain(s["line"])),
                    roman(number), esc(s["icon"]), esc(s["title"]), right))
    b.append("</ol>")
    b.append('<details class="fold key"><summary>What the marks mean</summary><dl class="legend">')
    for k, _, what in MARKS:
        b.append('<div><dt>%s%s</dt><dd>%s</dd></div>' % (seal(k, 18), KEY_LABEL[k], esc(what)))
    b.append("</dl></details></div>")
    d = ['<h2 class="sec">The whole design in numbers</h2>']
    d.append('<div class="tablewrap"><table><thead><tr><th>System</th>%s<th class="r">Open questions</th></tr></thead><tbody>'
             % "".join('<th class="r">%s</th>' % STATUS_LABEL[k] for k in STATUS_ORDER))
    for s in [x for x in systems if x["filled"]]:
        cn = counts(s["concepts"])
        d.append('<tr><td><a href="%s.html">%s</a></td>%s<td class="r">%d</td></tr>' % (
            s["id"], esc(s["title"]), "".join('<td class="r">%s</td>' % (cn[k] or "") for k in STATUS_ORDER),
            sum(len(open_rows(c)) for c in s["concepts"])))
    d.append("</tbody></table></div>")
    d.append('<p><a href="open.html">All %d open questions</a></p>' % len(all_open))
    recent = sorted([c for c in allc if c["updated"]], key=lambda c: c["updated"], reverse=True)[:12]
    if recent:
        d.append('<h2 class="sec">Latest decisions</h2><ul class="recent">')
        for c in recent:
            d.append('<li><span class="when">%s</span> %s <a href="%s.html#%s">%s</a> <span class="in">%s</span></li>' % (
                nice_date(c["updated"]), seal(mark_of(c), 14, KEY_LABEL[mark_of(c)]), c["system"]["id"], c["id"],
                esc(c["title"]), esc(c["system"]["title"])))
        d.append("</ul>")
    if site["detail"]:
        d.append(md(site["detail"]))
    b.append('<div class="dense frontdense">%s</div>' % "\n".join(d))
    files["index.html"] = page(site, systems, site["name"], "\n".join(b))

    # --- open questions
    b = ['<article class="book"><header class="chaphead"><h1>Open questions</h1>'
         '<p class="chapline">Everything still waiting on a decision, in one place. Each one links back to where it sits.</p>'
         "</header>"]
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
        print("Check passed: %d pages, %d warnings. Nothing written (--check)." % (len(files), len(warnings)))
        return 0

    css = (ROOT / "theme" / "site.css").read_bytes()
    files["site.css"] = css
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
    STATE.write_bytes((json.dumps(new_state, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    print("Built %d files (%d changed), %d concepts in %d systems, %d open questions, %d warnings."
          % (len(files), wrote, len(allc), sum(1 for s in systems if s["filled"]), len(all_open), len(warnings)))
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
    rc = build()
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
