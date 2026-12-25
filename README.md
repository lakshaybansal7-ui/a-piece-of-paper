# A Piece of Paper

A local newsroom and a self-contained digital newspaper, built with Python's standard library and plain HTML, CSS, and JavaScript.

## What it does

- Collects story leads from selected public sources into a private review queue.
- Lets an editor research, draft, verify, and approve original articles.
- Publishes approved articles as a portable static newspaper with search, desk pages, and an archive.
- Keeps drafts and research notes in local SQLite databases, separate from the public edition.

## Try it

Open [`site/index.html`](site/index.html) in a browser to read the pilot edition. To run the local editor:

```bash
python editor.py serve
```

Then open `http://127.0.0.1:8766`. The editor is intended for localhost, with no production sign-in system. Run the checks with:

```bash
python -m unittest -v
```

## Structure

| File | Purpose |
|---|---|
| `editor.py` | Editorial workflow and local server |
| `newsroom.py` | Lead collection and source status |
| `discovery.py` | Optional source discovery tools |
| `build.py`, `template.html` | Static newspaper generation |
| `sources.json` | Source registry |
| `edition.json`, `site/index.html` | Pilot edition and generated reading view |

The repository contains no local SQLite databases or credentials. Optional X and YouTube integrations need your own environment variables. Publication remains a human decision; the collector does not verify claims or write articles.
