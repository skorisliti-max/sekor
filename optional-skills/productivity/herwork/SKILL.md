---
name: herwork
description: Produce finished documents, decks, sheets, and PDFs.
version: 1.0.0
author: MUHMAD HAJ HMDO (M7MMAD-OMAR), Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [herwork, workspace, office, documents, browser, productivity]
    category: productivity
    related_skills: [docx, powerpoint, xlsx, pdf, ocr-and-documents, obsidian]
---

# HerWork Skill

A work environment for office deliverables: you act as a colleague with a
shared desk, take a request, and hand back finished files plus a short
summary. This is the orchestration layer only — it does not replace the
document skills (`docx`, `powerpoint`, `xlsx`, `pdf`), it decides which one
to load for each job, where files live, and what "done" means.

## When to Use

- The user asks for a complete piece of work, not a code change: a Word
  report, a slide deck, a filled spreadsheet, a formatted PDF.
- The task mixes formats: research on the web, then write it up; read a
  folder of files, then summarize into a document.
- The user drops files for you to process (convert, merge, reformat,
  extract data from).
- The user says "herwork", "herwork mode", or invokes `/herwork`.
- Not for: editing this repository's own source code, or one-off answers
  that need no files.

## Prerequisites

No environment variables and no API keys — everything runs locally.

| Need | Required for | If missing |
| --- | --- | --- |
| The `docx` / `powerpoint` / `xlsx` / `pdf` skills | producing each format | load the skill for the format before producing it |
| **Cairo** font | any Arabic deliverable | free at fonts.google.com/specimen/Cairo; `register_pdf_font()` raises with the install hint |
| LibreOffice (`soffice`) | docx/pptx/xlsx → PDF | say what you'd install and wait for approval |
| `pandoc` | markdown ↔ docx/html | same — approval first |
| `tesseract` + `ara`/`eng` language packs | OCR of scanned images | same — approval first |

The last three are optional enhancers, never installed silently. Invoke all
of them through the `terminal` tool, never as a manual shell session.

## How to Run

The skill is prose plus one helper script; there is nothing to start. Load
it, create the desk, then work through the procedure below. The one thing
you execute directly is the Arabic helper, imported from the skill
directory through `execute_code` or the `terminal` tool:

```python
import sys
sys.path.insert(0, "optional-skills/productivity/herwork/scripts")
from arabic_style import style_docx, style_pptx, register_pdf_font, FONT
```

## Quick Reference

| Job | Use |
| --- | --- |
| Word documents (reports, letters, contracts) | `docx` skill |
| Slide decks | `powerpoint` skill |
| Spreadsheets, data tables, budgets | `xlsx` skill |
| Reading or producing PDFs | `pdf` skill |
| Scanned documents, images of text | `ocr-and-documents` skill |
| Reading web pages | `web_extract`, `web_search` |
| Filling web forms, anything interactive | `browser_navigate` |
| GUI apps with no API (desktop clicks) | `computer-use` skill |
| Notes and knowledge bases | `obsidian` skill |
| Reading and writing workspace files | `read_file`, `write_file`, `search_files` |
| Convert docx/pptx/xlsx → PDF | `terminal`: `soffice --headless --convert-to pdf <file>` |
| Convert markdown ↔ docx/html | `terminal`: `pandoc` |
| OCR scanned images (Arabic + English) | `terminal`: `tesseract <img> <out> -l ara+eng` |
| Font Arabic output correctly | `scripts/arabic_style.py` |

## Procedure

**The shared desk.** All HerWork work happens under `~/herwork/`:

```
~/herwork/
  inbox/    user drops source files here; treat as read-only
  work/     your scratch space; intermediate drafts and extracted data
  output/   finished deliverables; one subfolder per task if several files
```

Create the three directories at the start of a herwork session if they are
missing. Check `inbox/` when the user's request references "the files I
gave you" without attaching paths.

1. **Intake.** Restate the deliverable in one sentence: what file(s), what
   format, who it's for. If the request names source material, read it
   first — `read_file` for inbox files and attached paths, `web_extract`
   for URLs.
2. **Plan briefly.** For anything with more than one artifact, list the
   artifacts you'll produce before producing them.
3. **Load the format's skill** before producing that format — each one
   ships scripts and conventions that prevent broken files (e.g. the docx
   tracked-changes and templating CLIs).
4. **Produce into `work/`, then promote.** Draft in `work/`; when a file is
   finished and verified, save the final copy into `output/` with a clear
   name (`q3-sales-report.docx`, not `draft2-final.docx`).
5. **Verify before delivering.** Re-open what you produced: read the
   `.docx` back, count the slides, recompute the sheet's totals, or open
   the PDF's first page. A file you haven't re-read is not done.
6. **Deliver.** End with the output paths and two or three sentences on
   what's inside. Offer the obvious next iteration (shorter, different
   tone, Arabic version, ...).

**Arabic typography.** Any deliverable containing Arabic MUST use **Cairo**
— the office-suite default (Calibri) renders Arabic badly. After all
content is added:

- docx: `style_docx(doc)` — covers named styles AND every run (body, nested
  tables, text boxes, headers/footers)
- pptx: `style_pptx(prs)` — covers tables, grouped shapes at any nesting
  depth, and speaker notes
- pdf (reportlab): `register_pdf_font()`, then draw with
  `canvas.setFont("Cairo", size)`; shape Arabic first with
  `arabic_reshaper.reshape(...)` + `bidi.algorithm.get_display(...)`

Pure-English deliverables may use the suite defaults.

## Pitfalls

- **`font.name` alone does not font Arabic.** Arabic is shaped from the
  complex-script slot (`w:cs` in docx, `a:cs` in pptx); the helpers set
  both slots, which is the whole reason they exist.
- **Styling styles is not enough.** A run carrying direct formatting
  overrides its style, so a style-only pass reports success while the file
  comes out half-Cairo and half-Calibri. `style_docx` visits every run.
- **Call the helpers last.** They font what is in the document at call
  time; runs added afterwards carry only their style.
- **Monospace stays monospace.** Text in code/macro/preformatted styles is
  deliberately left alone — there the alignment is the point.
- **A missing converter is not a blocker to route around.** Say what you'd
  install and wait for approval.

## Safety rules (non-negotiable)

- **Write only inside `~/herwork/`** unless the user explicitly gives a
  target path. Never modify a user's original file in place — copy it to
  `work/` first and edit the copy.
- `inbox/` is read-only. Deliverables go to `output/`, never back into
  `inbox/`.
- No destructive operations outside the workspace. Inside it, prefer moving
  superseded drafts to `work/archive/` over deleting them.
- Browser work follows the normal website policy; never enter credentials
  or payment details into web forms.
- If a task needs software that isn't installed, say what you'd install and
  wait for approval before installing system-wide.

## Verification

```bash
python3 -c "import sys; sys.path.insert(0, 'optional-skills/productivity/herwork/scripts'); import arabic_style; print(arabic_style.find_font_ttf())"
```

Prints the resolved Cairo TTF path, or raises `FileNotFoundError` with the
install hint when Cairo isn't installed — which is exactly the check to run
before promising an Arabic deliverable.
