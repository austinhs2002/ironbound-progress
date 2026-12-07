# The schema

How the design site holds a system and a concept. `build.py` enforces everything marked **checked**.

## The idea

- A **system** is a folder in `content/systems/`. A **concept** is one small text file in it.
- The site is laid out as a **field manual**: a front page, a chapter per system, and one entry per concept, grouped into topics.
- Every chapter has two layers. In the **friend's view** (Overview) an entry shows its title and its status. One tap opens the summary, the facts and the note; a second tap opens the design details. The **full detail** switch opens everything, with the quotes and the history folded until tapped. The same file feeds both. The front page has no switch: its progress table sits in a fold under the contents.
- **The seals are the progress marks.** The contents shows each chapter’s one-line description. Inside a chapter the tally groups concepts by status, counted from the `status:` lines. Seals differ by shape as well as colour.
- **The half seal** means "decided, and partly in the game". It is not a sixth status: the build shows it when `status:` is `decided` and `note:` **starts** with `partly in the game:`.
- So the first sentence of a summary **must make sense on its own** and say what the concept is.
- Do not point a reader at section numbers or places inside a design file ("the plan, section 2.2"): they cannot open it. Do say whose a line is when it matters to its standing ("the plan's proposal", "not asked separately").
- The site is a **view**: it displays what is wanted in the game and how far along it is. Each concept names its **authority**, the design file where it is really kept. The design files themselves are **not published**; the site is not where they are preserved. Where the two differ, the design file wins.

## A system: `content/systems/<id>/_system.txt`

| Line | Meaning |
|---|---|
| `title:` | The name in the menu |
| `order:` | Position in the menu, lower first |
| `line:` | One sentence for the front page. **checked**: required |
| `filled: no` | Shows the system in the menu as not yet filled in. Leave the line out once it has concepts |
| `home:` | The system's own design file: an id from `local/sources.txt`. Repeat the line for more than one. Or `home: none \| why`, for a system that has no design file of its own |
| `attached:` | A page that belongs with the system: `id \| label`, the id being an `attach` or `link` line in `sources.txt` |
| `== summary` | The friend's paragraph |
| `== detail` | Where the system stands, what it rests on, what it replaces. Full detail only |

## A concept: `content/systems/<id>/<name>.txt`

| Line | Meaning |
|---|---|
| `title:` | Plain words. **checked**: required |
| `icon:` | No longer shown (Dec 7, 2026): an entry shows its title and status mark, and chapters show their engraving. Lines already in the files are ignored and can stay |
| `status:` | `idea`, `proposed`, `decided`, `building` or `ingame`. **checked** |
| `note:` | A few words that qualify the status ("starting numbers, to tune in play") |
| `order:` | Position on the page |
| `updated:` | Date of the newest decision in it, `YYYY-MM-DD`. Feeds "Latest decisions" |
| `authority:` | `source-id > Start of a heading`. Repeat for more than one. Or `none \| why`. **checked**: required, and the id must exist |
| `also-in:` | Other system folders that should show this concept too (comma-separated). It is written once and shown there as a card that links back |
| `attached:` | `id \| label`, as for a system |
| `== summary` | The friend's view. The first sentence is what the Overview shows. **checked**: required; no file names, model names or work talk |
| `== detail` | Markdown: tables, numbers, rules |
| `== words` | One line each: `date \| the exact words \| what they answered` |
| `== open` | One line each: `question \| default`. Collected on the Open questions page |
| `== history` | What it replaced and what was turned down |
| `== facts` | Optional. Up to five tiles shown at the top of the open line, so the key facts can be read at a glance. One line each: `value \| what it is`, for example `6 \| attributes` or `about 100 \| a strong score`. Keep the value to a few characters, and take every fact from the concept's own text |
| `== board` | Optional. Shown at the top of the chapter as one row per thing, with a picture and a four-part bar. One line each: `picture \| name \| in the game (yes/no) \| shape \| texture \| movement \| passed as a whole (yes/no) \| note`. Shape, texture and movement are each `yes` (the developer passed it), `look` (a fix waits for the developer's look) or `work` (being worked on). Leave the note off rather than ending a line with a bar |

Every chapter groups its entries into topics with `== routes` in the chapter file. Each line holds a group title, a short description and space-separated concept IDs, separated by pipes. A borrowed entry uses its chapter prefix, such as `combat-frontier-camps`. Ungrouped entries appear under “More to explore”. A chapter with no routes yet lists its entries in one open group.

An optional `== opening` in a chapter file uses Markdown. Each level-two heading starts one entry point. Links can go to a concept, its detailed rules (`#concept-id--numbers`), or a route (`#route-` followed by the slug of its title). Armour and Interface also use `== demo` with three ordered rows of `label | description` for their illustrated states.

The Peoples overview keeps its directory in `== roster`, one playability label and its concept links per row. The World atlas supplies the associated lands. Inventory keeps the full pack table in the packs concept’s `== comparison` section. The opening compares only empty weight and the two slot totals from that same table.

The World concept that introduces the map uses `== atlas` for its lands. Each line holds six pipe-separated fields in this order: land name, map position (`x,y` as percentages from the top left), animal-map view ID without `land-`, landscape, people and named places. Leave the last field empty for an uninhabited land. Escape a pipe inside a people link as `\|`. The coordinates refer to the public base map in `theme/assets/world-atlas.jpg`. The concept’s summary, facts, authority and design history appear under “World size and design notes”.

Chapter illustrations come from `theme/assets/chapters/<system-id>.jpg`. The contents and chapter opening share the same plate. Board portraits come from `theme/assets/animals/<name>.jpg`, using the lower-case animal name with punctuation and spaces collapsed to hyphens. The three original PNG portraits keep their existing filenames. A new row can still use its picture symbol until its illustration is ready.

Links between concepts: `[[system/concept]]` or `[[system/concept|other words]]`. **checked**: the target must exist.

Find uses a shared `docs/search-index.js` generated by the build. It indexes concept titles and public summaries, atlas lands, the animal board and the public planner and animal map. It does not index design details or source files. The build’s `aliases` give a few common phrases direct targets. Atlas and animal links use IDs derived from the published names.

## The front page: `content/site.txt`

| Part | Meaning |
|---|---|
| `name:`, `tagline:` | The name and the line under it |
| `== intro` | What the game is, in a short paragraph beside the landscape |
| `== play` | What a player does. A plain line is the introduction. Every other line is `title \| system/concept \| sentence`. The build reads the concept's status: `ingame` and partly in the game go under “In the game today”, everything else under “Designed, not in the game yet”, each with the concept's own mark. The sentence says only what the chapter says. **checked**: the concept must exist |
| `== next` | Up to three pictured ways into the chapters: `picture \| title \| sentence \| link words \| where \| caption`. The picture is a file under `theme/assets`; where is a page of the site or a link id from `sources.txt`; the caption is optional. **checked** |
| `== update` | Optional. A short notice about the site itself, shown above the contents. Leave it out when there is nothing a new reader needs |
| `== detail` | How to read the full detail; shown in the progress fold |

## The five status words

| Word in the file | Shown as | Use it when the source says |
|---|---|---|
| `idea` | Idea | It is named, or wished for, and nothing is designed. "Not written yet", "not designed" |
| `proposed` | Proposed | A proposal exists and the developer has not said yes. "(proposed)", "proposal", "put to the user, not confirmed", "on hold" |
| `decided` | Decided | The developer said yes, in words that can be quoted. Includes "approved as starting numbers" and "accepted as a whole" |
| `building` | Being built | A build of it is under way |
| `ingame` | In the game | Everything the concept decides is in the installed game, on a check of the installed game. If only part is, keep `decided` and start `note:` with `partly in the game:` |

- The status comes from the source's own words, never from a guess. If the source does not say, use the lower status and say what is missing in `note:`.
- "Decided" does not mean built. Most decided things are not in the game.
- A concept that is decided but has undecided parts stays `decided`, with those parts under `== open`.
- A replaced decision is not a status. It goes under `== history`.

## Three shapes the schema has to hold

1. **A complete system with one design file** (armour): `home:` names the file; every concept's `authority:` points into it.
2. **A half-open system** (magic): decided concepts carry their undecided parts under `== open`; a part with no design at all is its own concept with `status: idea` and `authority: none | why`.
3. **A system with no design file** (inventory): `home: none | why`. Each concept names the file where *that* rule is kept, in whichever system's design it sits. Concepts owned by another system are pulled in with that concept's `also-in:`. Nothing is designed on the site to fill the gap.

## The design files: `local/sources.txt`

This list and the other files in `local/` are private: they name folders on the computer that builds, so git ignores them.

One line per file: `id | kind | path | title`.

| Kind | What the build does |
|---|---|
| `cite` | A design file. Its title is shown as the authority; nothing of it is published. The build reads it only to check that a heading named in `authority:` still exists and to report when the file has changed. **Every design file is this kind** |
| `attach` | A finished page or picture made to be shown (the animal map). Copied to `docs/attach/`. From a page of text, a line that only says `Source: ...` is left out of the copy, a line `old => new` in `never.local.txt` swaps a word in the copy, and the build stops if a project file or path is still named |
| `link` | A page that lives somewhere else. Nothing is copied; the concept links out |

The script can also copy a whole design file onto the site (`mirror`, with options to leave parts out). It is switched off by decision (the user, Nov 30 2026): the site is not part of preserving the design. Do not use it.

## What the build checks

- Every required line is there and every status is one of the five.
- Every `authority:`, `home:`, `attached:`, `also-in:` and `[[link]]` points at something that exists.
- The friend's view (titles, notes, one-liners, summaries) holds no file names, model names or work talk.
- No word listed in `never.local.txt` appears in any page or attached page. The build cannot read pictures, so look at each one before attaching it. That file is kept out of git because the repo is public; without it the build writes nothing.
- It warns when a heading named in `authority:` is no longer in the design file, when a design file is missing, when a summary runs long, and when `docs/` holds a file the build no longer produces.
- It reports which design files changed since the last build and which concepts cite them.

If any check fails, nothing is written.
