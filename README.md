# BCSFlow

**AI-assisted localization pipeline for Bosnian (bs-BA), Croatian (hr-HR), and Serbian (sr-RS)**

Built by a linguist, for linguists. BCSFlow is a local-first translation production system that combines Claude AI with translation memory, terminology management, QA review, subtitle post-editing, and batch processing — all running on your own machine, with no subscription and no data leaving your control.

\---

## The problem it solves

Machine translation for the BCS language group fails in specific, predictable ways:

* MT systems don't distinguish between Bosnian, Croatian, and Serbian — they default to Croatian or Serbian forms in Bosnian content
* Dialect-specific vocabulary (Ijekavian vs Ekavian), register (ti/Vi), and terminology drift across long documents produce output that requires heavy post-editing
* Standard CAT tools have no awareness of these dialect rules — every correction has to be made manually, from scratch, every time

BCSFlow solves this by building the linguistic rules into the translation layer itself, maintaining a growing translation memory that makes each project smarter than the last, and providing a QA pass that automatically detects dialect violations before delivery.

\---

## What it does

### Main translator (`bcsflow.html`)

* Translates strings and XLIFF files (`.xliff`, `.sdlxliff`, `.mqxliff`)
* Three languages: bs-BA, hr-HR, sr-RS (Serbian in progress)
* Two registers per language: ti (informal) and Vi (formal)
* Per-client routing: different prompts and terminology per client
* Confidence scoring per segment: High / Medium / Low based on TM match quality
* Auto-rule detection: if you correct the same error twice, it offers to add a permanent rule
* Ctrl+Enter to approve and advance; ↻ Retry with naturalness emphasis per segment
* Pre-export consistency check: flags the same term translated different ways

### QA Reviewer (`qa.html`)

* Second-pass review of completed translations
* Checks: Croatian/Serbian forms, wrong terminology, grammar agreement, Vi register, unnatural phrasing
* Cross-segment consistency: same English term must produce same Bosnian term throughout
* Batches 20 segments per API call; shows status, issues, and suggested corrections per segment
* One-click accept corrections; export results as TSV

### Subtitle Post-Editor (`subtitle.html`)

* Uploads `.srt` files and checks CPS (characters per second) against broadcast standards
* Flags ≥23 CPS (reject risk) in red, 17–23 CPS in amber
* Post-edits with Croatian (hr-HR) Pixelogic/Disney+ styleguide rules baked in:

  * Proper name handling and vocative case
  * Idiom correction (had beef → biti u zavadi, etc.)
  * Specialized term fixes (tagger → grafiter, safety → osigurač, etc.)
  * Formatting normalization (ellipsis, time format, number rules)
* Export corrected SRT

### TM Editor (`tm-editor.html`)

* Browse, search, edit, delete translation memory entries
* Find \& Replace across all targets — fix wrong terminology in bulk
* Import JSON (flat glossary or full TM format)
* Import TMX from Trados, memoQ, OmegaT — handles encoding variants and language code normalization
* Export TMX for Trados import

### Batch Processor (`batch.html`)

* Drop multiple XLIFF files at once
* Set language/register/client once, processes all files
* TM exact match checked before each API call
* Download translated files individually as they complete

### Glossary Extractor

* Paste source text or upload a document
* Extracts 15-40 domain-specific terms with translations
* Review and approve each term; import approved terms directly to TM

### Stats Dashboard (`stats.html`)

* Tracks: translations, approvals, corrections, correction rate %, fuzzy hit rate %
* Token usage and cache savings
* Activity breakdown by client and language
* Prompt version history: restore any of the last 5 versions of a prompt

### Settings (`settings.html`)

* Add new clients without editing code
* Name, language, register, prompt files, TM file, seed glossary
* All stored in `clients.json`; loaded dynamically at runtime

\---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│  Browser (bcsflow.html and tool pages)                          │
│  — segment rendering, approval, confidence badges, QA UI        │
└─────────────────────────┬───────────────────────────────────────┘
                           │ HTTP (localhost:8765)
┌─────────────────────────▼───────────────────────────────────────┐
│  server.py  — 1,859 lines, 37 endpoints, pure Python stdlib     │
│                                                                 │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────┐  │
│  │ TM lookup    │  │ Fuzzy match  │  │ Prompt routing       │  │
│  │ (exact)      │  │ top-7, 0.65+ │  │ lang × register      │  │
│  │ 795 bs-BA    │  │ domain filter│  │ × client × mode      │  │
│  │ 160 hr-HR    │  │ UI excluded  │  │ 10 prompt files      │  │
│  └──────┬───────┘  └──────┬───────┘  └──────────┬───────────┘  │
│         │                 │                      │              │
│         └────────────┬────┘                      │              │
│                      ▼                           │              │
│         ┌────────────────────────────────────────▼────────────┐ │
│         │  build\_enriched\_prompt()                            │ │
│         │  base prompt + 7 fuzzy TM examples + context window │ │
│         │  + previous 2 translations + project reference      │ │
│         └────────────────────────┬──────────────────────────┘  │
│                                  │                              │
└──────────────────────────────────┼──────────────────────────────┘
                                   │ HTTPS
                          ┌────────▼────────┐
                          │  Anthropic API  │
                          │  claude-sonnet  │
                          │  prompt caching │
                          └─────────────────┘
```

**No frameworks. No ORM. No build step.** Pure Python stdlib on the server, vanilla JS in the browser. Runs on any machine with Python 3.10+.

\---

## Translation pipeline per segment

1. **Exact TM lookup** — if the source string has been translated before, return immediately. Free, instant, consistent.
2. **Fuzzy matching** — find the 7 most similar approved translations (min score 0.65 for domain-specific clients). Build into the prompt as examples. Domain filtering: UI strings excluded when translating drawing-instruction content.
3. **Prompt assembly** — base prompt (role, hard rules, mandatory terms, grammar, examples) + fuzzy block + context window (previous 2 approved translations + surrounding source segments + project reference material).
4. **API call** — claude-sonnet-4-6 with prompt caching on the static base.
5. **Confidence scoring** — High/Med/Low based on fuzzy top score, source length, known risk patterns.
6. **Auto-rule detection** — diffs correction against original on approve. Two corrections of the same pattern → prompts to add permanent rule to prompt file.
7. **TM save** — approved translation written to JSON TM for future exact/fuzzy matching.

\---

## Prompt architecture

10 prompt files covering bs-BA and hr-HR across registers and clients:

|File|Description|
|-|-|
|`prompt\_vi\_slim.txt`|bs-BA Vi, generic content|
|`prompt\_ti\_slim.txt`|bs-BA ti, generic content|
|`prompt\_vi\_vozoplus.txt`|bs-BA Vi, ride-sharing UI (full ruleset)|
|`prompt\_ti\_vozoplus.txt`|bs-BA ti, ride-sharing UI (full ruleset)|
|`prompt\_hr\_vi\_slim.txt`|hr-HR Vi, generic|
|`prompt\_hr\_ti\_slim.txt`|hr-HR ti, generic|
|`prompt\_hr\_vi\_gientech.txt`|hr-HR Vi, advertising platform|
|`prompt\_hr\_ti\_gientech.txt`|hr-HR ti, advertising platform|
|`prompt\_bs\_vi\_drawing.txt`|bs-BA Vi, drawing instruction books|
|`prompt\_hr\_vi\_subtitles.txt`|hr-HR Vi, OTT subtitle post-editing|

Each prompt has: role, priority order, mandatory term table, hard NEVER rules (Croatian/Serbian forms), naturalness/flow instructions, grammar rules, and 10-20 domain-specific examples.

Prompts are generated by `prompt\_assembler.py` from YAML source files and can be rebuilt via the Stats dashboard.

\---

## Running it

**Requirements:** Python 3.10+, one optional package (`pypdf` for PDF reference upload)

```
# First time
double-click INSTALL.bat

# Every time
double-click START\_BCSFLOW.bat
```

Browser opens automatically at `http://localhost:8765`.

**API key:** Create `API for automation.txt` in the BCSFlow folder with your Anthropic API key. Loaded automatically on startup.

\---

## Tech stack

|Layer|Technology|
|-|-|
|Server|Python 3 stdlib (`http.server`, `urllib`, `json`, `re`, `pathlib`)|
|AI|Anthropic Claude API (claude-sonnet-4-6) with prompt caching|
|Frontend|Vanilla JS, no frameworks, no build step|
|TM storage|JSON files (flat key-value, register-separated)|
|File handling|XLIFF 1.2, sdlxliff, mqxliff — pure string injection, no XML re-serialization|
|Logging|JSONL append-only event log|
|Prompt versioning|File-based, `prompts/versions/` folder, last 5 versions per file|

\---

## Background

I'm a professional linguist with 11 years of experience in translation, localization, MTPE, and subtitle translation for Bosnian, Croatian, and Serbian. I built BCSFlow to solve the specific problems that make AI translation unreliable for this language group — not as a research project, but as a production tool built and refined through real localization work.

The codebase grew from a single API wrapper into a full localization workflow system over several months, driven by real production failures encountered during active localization work: wrong dialect forms in MT output, terminology inconsistency across large files, tag corruption on XLIFF roundtrip, subtitle CPS violations on delivery.

\---

## Contact

**Menad Mujkić**
Linguist \& Localization Engineer — bs-BA / hr-HR / sr-RS / EN

* Email: menad.mujkic@gmail.com
* ProZ: http://www.proz.com/translator/2264198
* LinkedIn: https://www.linkedin.com/in/professional-translator-menad/

Open to: translation projects, MTPE, subtitle localization, linguistic QA, AI localization consulting for BCS language pairs.

\---

## .gitignore

If you fork or adapt this, exclude:

```
API for automation.txt
translation\_memory.json
translation\_memory\_hr.json
tm\_\*.json
clients.json
\*\_config.yaml
ling\_guidelines\_\*.yaml
usage\_log.jsonl
prompts/versions/
\_\_pycache\_\_/
\*.pyc
```

