# jd-forge 📝

> Local-first job description generator. Paste role inputs, get a polished, bias-scanned, salary-banded JD in three tones.

A practical tool for hiring managers, recruiters, founders, and anyone who's ever stared at a blank Google Doc trying to write "the perfect JD." Generates structured job descriptions, scores them across 5 quality axes, flags biased or exclusionary language, and estimates salary bands by role/level/region. Everything runs locally — no API keys, no cloud.

## What it does

1. **Generate a structured JD** — paste role title, must-haves, nice-to-haves, responsibilities, benefits, culture cues, remote policy. Get a complete JD with Summary, Responsibilities, Must-Haves, Nice-to-Haves, Benefits, EEO statement.
2. **Three tone variants** — startup-casual, corporate-polished, or technical-pragmatic. Same content, different voice.
3. **0–100 quality score** across 5 axes:
   - **Inclusivity** (30%) — penalizes biased/exclusionary phrases
   - **Specificity** (20%) — rewards quantified bullets, penalizes vague ones
   - **Completeness** (25%) — salary band, remote policy, benefits, etc.
   - **Length-fit** (10%) — 250–800 words is the sweet spot
   - **Tone calibration** (15%) — tone matches what's actually supplied
4. **Bias / clarity scanner** — flags 30+ curated phrases (rockstar, ninja, fearless, aggressive, "self-starter," "fast-paced," etc.) with plain-English replacement suggestions.
5. **Missing-essentials detector** — flags what's *not* there but probably should be (no salary band, too few must-haves, vague criteria, no remote policy, no EEO statement).
6. **Salary band estimator** — base midpoint by role × level multiplier × region multiplier, ±15% band.
7. **Saved JD history** — SQLite, every generation persisted. Load, reload, delete, export to Markdown or JSON.

## Why it matters

- **Most JDs are bad.** They use jargon ("rockstar," "ninja"), gendered language, vague criteria, and omit the one thing candidates care about most: salary. jd-forge catches all of these.
- **Recruiters and hiring managers waste hours per JD.** Paste raw inputs, get a publish-ready draft in seconds.
- **Bias in JDs is well-documented.** Decades of research (Gaucher et al., 2011; Bem, 1981) show that masculine-coded words in JDs suppress women's application rates. The bias scanner catches the obvious offenders.
- **Local-first** means your draft JDs, salary estimates, and hiring plans never leave your machine.

## Tech stack

- **Backend:** Python 3.9+, Flask, SQLite (stdlib sqlite3)
- **Frontend:** vanilla HTML + CSS + JS (no framework, no build step)
- **Storage:** SQLite at `jd_forge.db` (auto-created on first run)
- **Dependencies:** only `flask` (PyPI). Everything else is stdlib.
- **Tests:** 48 unit tests via `unittest`. No external services.

## Run it

```bash
git clone https://github.com/jackson9413/jd-forge
cd jd-forge
pip install flask
python app.py
# open http://127.0.0.1:5057
```

That's it. The SQLite DB is created on first launch. No environment variables, no API keys.

## Project layout

```
jd-forge/
├── app.py                   # Flask app + all logic (~660 LOC)
├── templates/
│   └── index.html           # Single-page UI
├── static/
│   ├── style.css            # Dark theme
│   └── app.js               # Vanilla JS frontend
├── tests/
│   └── test_app.py          # 48 unit tests
└── README.md
```

## API endpoints

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/` | GET | UI |
| `/api/generate` | POST | Generate a JD from form payload |
| `/api/salary` | POST | Estimate salary band for role/level/region |
| `/api/scan` | POST | Bias-scan any text block |
| `/api/jds` | GET | List last 50 saved JDs |
| `/api/jds/<id>` | GET / DELETE | Load or delete one JD |
| `/api/export/<id>?format=md\|json` | GET | Download JD as Markdown or JSON |

## Salary model

Base salaries are US-market 2025–2026 baselines (in USD). Multipliers:

- **Level:** intern (0.4) → junior (0.65) → entry (0.7) → mid (1.0) → senior (1.35) → staff (1.7) → principal (2.0) → lead (1.55) → manager (1.5) → director (1.9) → VP (2.5)
- **Region:** SF Bay (1.45), NY (1.4), Seattle (1.35), Boston (1.25), LA (1.2), Chicago (1.1), US-Remote (1.1), US-Other (1.0), Toronto / Vancouver (1.0), London (1.1), EU (1.0–1.05), APAC (1.0–1.05)
- **Band:** midpoint ± 15%, rounded to nearest $5K (midpoint) and $1K (low/high).

Adjust `ROLE_BASE_USD`, `LEVEL_MULT`, and `REGION_MULT` in `app.py` if your market differs.

## Bias lexicon

30+ phrases across categories: **gendered** (rockstar, ninja, guru, "manpower"), **tone** (aggressive, dominate, fearless), **age** (young, "digital native"), **ability** (able-bodied), **culture** ("work hard play hard," "family environment"), **vague** ("etc.," "various duties," "fast-paced"), **cliché** (self-starter, team player, results-driven).

Each flag includes a suggested replacement. The scanner uses word boundaries so "rock" doesn't match "rockstar."

## Tested with

- 48 unit tests covering bias scanning, input parsing, salary estimation, specificity scoring, missing-essentials detection, JD generation, scoring, persistence, and the full HTTP API.
- All passing in <50ms.

```bash
python -m unittest tests.test_app -v
```

## Variant ideas (next iterations)

- Custom bias-phrase editor (let teams add their own exclusionary vocabulary)
- Multi-language support (Spanish, French, German, Japanese)
- JD-from-skill-list mode: paste 5 skills → role suggestion + JD draft
- LinkedIn-post variant generator from a JD (short teaser)
- Comparison mode: paste two existing JDs, see which scores higher and why
- Export to Greenhouse / Lever / Workable format
- "Job ladder" mode: generate IC1 → IC2 → IC3 progression of the same role

## License

MIT.
