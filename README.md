# Middlerealm design notes

The ideas and concepts of Middlerealm, system by system, as a small static website.

- **Read it:** open `docs/index.html`. Each chapter has two views, Overview and Full detail, on a switch at the top.
- **Change it:** content is small text files under `content/`; `python build.py` writes `docs/`. Nobody edits `docs/` by hand.
- **How it is organised:** `SCHEMA.md`.

The site displays what is wanted in the game and how far along each part is. It is a view: each system's own design file is the authority and is named on the page, but the design files are not published here and this is not where they are preserved.

The build also needs a few private files that are not part of this repository. Without them it writes nothing.

For a local design review, `python build.py --review` validates and rebuilds the public pages while skipping the private state update and backup.

## Publishing

GitHub Pages: serve the `docs` folder of the `main` branch. `docs/.nojekyll` is already there. No build step runs on GitHub; the pages are committed.

## Requirements

Python 3.11, standard library only. No packages, no downloads, no outside fonts or scripts.
