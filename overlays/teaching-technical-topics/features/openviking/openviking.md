# OpenViking Integration (teaching-technical-topics)

Local `<notes>/` and git `sync.py` remain the authoritative source of truth and cross-machine store.

## Read (Step 1)
After reading `<notes>/INDEX.md` and `<project>/_project.md`, you may query `viking://~/resources/teaching-notes/` with `find` or `search` to spot cross-project links (`## 和前文的联系`) as the note library grows. Treat every hit as a hypothesis and verify against the installed version, same as local notes.

## Mirror on Promote, Archive, or `_project.md` Edit
After `note.py promote`, `note.py check`, and `sync.py archive` succeed — or after updating `<project>/_project.md` or correcting an archived note — mirror the confirmed Markdown files to OpenViking via `write(mode="replace")`:
- `<project>/<topic>/note.md` → `viking://~/resources/teaching-notes/<project>/<topic>/note.md`
- `<project>/_project.md` → `viking://~/resources/teaching-notes/<project>/_project.md`

## Hard Boundaries
- **Never mirror `.drafts/`** or unconfirmed lessons into `viking://`; unconfirmed explanations must not enter semantic recall.
- **Do not mirror `.ipynb` notebooks** to `viking://` (unsupported by `write` and meant to execute locally); keep notebooks in `<notes>/` and git.
