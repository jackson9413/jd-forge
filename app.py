"""
jd-forge — local-first job description generator.

Paste role info + must-haves + nice-to-haves + culture cues,
get a structured JD (Summary / Responsibilities / Must-Haves / Nice-to-Haves /
Benefits / EEO), three tone variants (startup-casual / corporate-polished /
technical-pragmatic), a 0–100 inclusivity+clarity score, bias-language flags,
salary band suggestions by level/role/region, and a "what's missing" detector
(no salary band, vague must-haves, gendered language, etc.).

Flask + SQLite + vanilla JS. No API keys. Local-first.
"""

from __future__ import annotations

import os
import re
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from flask import Flask, request, jsonify, render_template, g

DB_PATH = Path(__file__).parent / "jd_forge.db"

app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False

# ---------------------------------------------------------------------------
# Bias / vague-language lexicon (curated, well-known)
# ---------------------------------------------------------------------------

# Words / phrases flagged as potentially biased or exclusionary.
# Each has a category and a suggested replacement.
BIAS_LEXICON: dict[str, dict[str, str]] = {
    # Gendered / masculine-coded
    "rockstar": {"category": "gendered", "alt": "expert"},
    "ninja": {"category": "gendered", "alt": "specialist"},
    "wizard": {"category": "gendered", "alt": "expert"},
    "guru": {"category": "gendered", "alt": "specialist"},
    "manpower": {"category": "gendered", "alt": "team size / headcount"},
    "manhours": {"category": "gendered", "alt": "person-hours / engineer-hours"},
    "chairman": {"category": "gendered", "alt": "chair / chairperson"},
    "salesman": {"category": "gendered", "alt": "salesperson"},
    "manning": {"category": "gendered", "alt": "staffing"},
    "aggressive": {"category": "tone", "alt": "proactive / driven"},
    "competitive": {"category": "tone", "alt": "motivated / results-oriented"},
    "dominate": {"category": "tone", "alt": "lead / excel in"},
    "fearless": {"category": "tone", "alt": "confident / bold"},
    "hack": {"category": "vague", "alt": "build / develop / iterate on"},
    # Age-coded
    "young": {"category": "age", "alt": "energetic"},
    "energetic": {"category": "age", "alt": "high-impact (verify intent)"},
    "digital native": {"category": "age", "alt": "fluent with modern tooling"},
    "fresh graduate": {"category": "age", "alt": "recent graduate"},
    # Ability-coded (potential ADA issues)
    "able-bodied": {"category": "ability", "alt": "(remove unless physically required)"},
    "stand for long periods": {"category": "ability", "alt": "(verify job-essential)"},
    "walk long distances": {"category": "ability", "alt": "(verify job-essential)"},
    # Exclusionary phrases
    "must have X years": {"category": "experience-flexibility", "alt": "X+ years preferred"},
    "work hard play hard": {"category": "culture", "alt": "high-impact, supportive environment"},
    "family environment": {"category": "culture", "alt": "supportive environment"},
    # Vague
    "etc.": {"category": "vague", "alt": "(list specific examples)"},
    "various duties": {"category": "vague", "alt": "(name specific responsibilities)"},
    "as needed": {"category": "vague", "alt": "(define triggers and expectations)"},
    "other duties as assigned": {"category": "vague", "alt": "(acceptable boilerplate but cap at one line)"},
    "fast-paced": {"category": "vague", "alt": "high-velocity / shipping cadence"},
    "self-starter": {"category": "cliche", "alt": "proactive / owns work end-to-end"},
    "team player": {"category": "cliche", "alt": "collaborative / strong communicator"},
    "go-getter": {"category": "cliche", "alt": "driven / proactive"},
    "results-driven": {"category": "cliche", "alt": "outcome-focused / measurable impact"},
    "synergy": {"category": "cliche", "alt": "(remove)"},
    "rock-solid": {"category": "cliche", "alt": "reliable / production-grade"},
}

# Role-to-base-salary multipliers and titles (USD, US market baseline).
ROLE_BASE_USD = {
    "software engineer": 130000,
    "senior software engineer": 175000,
    "staff software engineer": 220000,
    "principal engineer": 260000,
    "engineering manager": 200000,
    "data engineer": 125000,
    "data scientist": 140000,
    "data analyst": 85000,
    "product manager": 150000,
    "senior product manager": 190000,
    "designer": 110000,
    "senior designer": 145000,
    "marketing manager": 95000,
    "sales development representative": 65000,
    "account executive": 95000,
    "customer success manager": 90000,
    "recruiter": 80000,
    "senior recruiter": 110000,
    "people operations": 85000,
    "operations manager": 95000,
    "finance analyst": 85000,
    "devops engineer": 140000,
    "security engineer": 155000,
    "machine learning engineer": 155000,
    "qa engineer": 95000,
    "technical writer": 90000,
    "project manager": 100000,
    "default": 100000,
}

LEVEL_MULT = {
    "intern": 0.4,
    "junior": 0.65,
    "entry": 0.7,
    "mid": 1.0,
    "senior": 1.35,
    "staff": 1.7,
    "principal": 2.0,
    "lead": 1.55,
    "manager": 1.5,
    "director": 1.9,
    "vp": 2.5,
    "default": 1.0,
}

REGION_MULT = {
    "us-sf": 1.45,
    "us-ny": 1.4,
    "us-sea": 1.35,
    "us-bos": 1.25,
    "us-la": 1.2,
    "us-chi": 1.1,
    "us-remote": 1.1,
    "us-other": 1.0,
    "canada-toronto": 1.0,
    "canada-vancouver": 1.0,
    "uk-london": 1.1,
    "eu-germany": 1.0,
    "eu-france": 1.0,
    "eu-netherlands": 1.05,
    "apac-singapore": 1.05,
    "apac-tokyo": 1.0,
    "default": 1.0,
}

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    db = sqlite3.connect(DB_PATH)
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS jds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            role_title TEXT NOT NULL,
            level TEXT,
            region TEXT,
            tone TEXT NOT NULL,
            score INTEGER NOT NULL,
            inputs_json TEXT NOT NULL,
            outputs_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS flags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            jd_id INTEGER NOT NULL,
            flag_type TEXT NOT NULL,
            severity TEXT NOT NULL,
            detail TEXT NOT NULL,
            FOREIGN KEY (jd_id) REFERENCES jds(id) ON DELETE CASCADE
        );
        """
    )
    db.commit()
    db.close()


# ---------------------------------------------------------------------------
# Input parsing
# ---------------------------------------------------------------------------

def _split_lines(s) -> list[str]:
    if not s:
        return []
    if isinstance(s, list):
        return [str(x).strip() for x in s if str(x).strip()]
    out = []
    for line in s.splitlines():
        line = line.strip()
        if not line:
            continue
        # Allow bullet markers
        line = re.sub(r"^[-*•·]+", "", line).strip()
        if line:
            out.append(line)
    return out


def _parse_inputs(payload: dict) -> dict:
    return {
        "role_title": (payload.get("role_title") or "").strip(),
        "level": (payload.get("level") or "mid").strip().lower(),
        "region": (payload.get("region") or "us-other").strip().lower(),
        "team": (payload.get("team") or "").strip(),
        "company": (payload.get("company") or "").strip(),
        "industry": (payload.get("industry") or "").strip(),
        "must_haves": _split_lines(payload.get("must_haves", "")),
        "nice_to_haves": _split_lines(payload.get("nice_to_haves", "")),
        "responsibilities": _split_lines(payload.get("responsibilities", "")),
        "culture_cues": (payload.get("culture_cues") or "").strip(),
        "benefits": _split_lines(payload.get("benefits", "")),
        "salary_band": (payload.get("salary_band") or "").strip(),
        "remote_policy": (payload.get("remote_policy") or "").strip(),
        "tone": (payload.get("tone") or "startup-casual").strip().lower(),
        "eoe_statement": bool(payload.get("eoe_statement", True)),
    }


# ---------------------------------------------------------------------------
# Bias + clarity scan
# ---------------------------------------------------------------------------

def scan_bias(text: str) -> list[dict]:
    """Return a list of flagged phrases found in `text`."""
    flags = []
    if not text:
        return flags
    lower = text.lower()
    for phrase, info in BIAS_LEXICON.items():
        # word-boundary match for short tokens
        if " " in phrase or phrase in ("etc.", "jr.", "sr."):
            if phrase in lower:
                flags.append(
                    {
                        "phrase": phrase,
                        "category": info["category"],
                        "suggestion": info["alt"],
                    }
                )
        else:
            if re.search(rf"\b{re.escape(phrase)}\b", lower):
                flags.append(
                    {
                        "phrase": phrase,
                        "category": info["category"],
                        "suggestion": info["alt"],
                    }
                )
    # de-dup
    seen = set()
    unique = []
    for f in flags:
        key = (f["phrase"], f["category"])
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


def _count_words(text: str) -> int:
    return len(re.findall(r"\b[\w'\-]+\b", text or ""))


def _sentence_count(text: str) -> int:
    if not text:
        return 0
    return max(1, len(re.findall(r"[.!?]+", text)))


def _has_numbers(s: str) -> bool:
    return bool(re.search(r"\d", s or ""))


def _specificity_score(items: list[str]) -> tuple[float, list[str]]:
    """Score 0-100 on how specific the bullet items are. Returns (score, suggestions)."""
    if not items:
        return 0.0, ["Add at least 3 responsibilities to give candidates clarity."]
    score = 100.0
    suggestions = []
    # Penalize very short bullets
    short = [i for i in items if _count_words(i) < 4]
    if short:
        score -= min(20, len(short) * 6)
        suggestions.append(
            f"{len(short)} bullet(s) are too short (<4 words). Add action + outcome."
        )
    # Reward quantified bullets
    quantified = [i for i in items if _has_numbers(i)]
    if quantified:
        score += min(10, len(quantified) * 4)
    else:
        score -= 8
        suggestions.append("Add numbers to ≥2 bullets (e.g. 'serve 50K MAU', 'cut p95 by 40%').")
    # Penalize very long bullets
    longb = [i for i in items if _count_words(i) > 35]
    if longb:
        score -= min(15, len(longb) * 5)
        suggestions.append(f"{len(longb)} bullet(s) are too long (>35 words). Split them.")
    score = max(0.0, min(100.0, score))
    return score, suggestions


# ---------------------------------------------------------------------------
# Salary band estimation
# ---------------------------------------------------------------------------

def estimate_salary(role_title: str, level: str, region: str) -> dict:
    base = ROLE_BASE_USD["default"]
    role_key = "default"
    rt = (role_title or "").lower()
    # Find longest matching role key
    matches = sorted(
        [k for k in ROLE_BASE_USD if k != "default" and k in rt],
        key=len,
        reverse=True,
    )
    if matches:
        role_key = matches[0]
        base = ROLE_BASE_USD[role_key]
    mult_l = LEVEL_MULT.get(level.lower(), LEVEL_MULT["default"])
    mult_r = REGION_MULT.get(region.lower(), REGION_MULT["default"])
    mid = base * mult_l * mult_r
    # Round to nearest 5K, with bands of ±15%
    mid_rounded = int(round(mid / 5000) * 5000)
    low = int(round(mid_rounded * 0.85 / 1000) * 1000)
    high = int(round(mid_rounded * 1.15 / 1000) * 1000)
    return {
        "role_match": role_key,
        "level": level,
        "region": region,
        "base_midpoint_usd": mid_rounded,
        "low_usd": low,
        "high_usd": high,
        "rationale": (
            f"Base midpoint for {role_key or role_title or 'this role'} at '{level or 'mid'}' "
            f"in region '{region}', adjusted ±15%."
        ),
    }


# ---------------------------------------------------------------------------
# Inclusivity + clarity score
# ---------------------------------------------------------------------------

def compute_score(parsed: dict, jd_text: str, bias_flags: list[dict]) -> dict:
    """0-100 composite across inclusivity, specificity, completeness, length-fit."""
    sub = {}

    # 1. Inclusivity  (0-100)
    inc = 100.0
    if bias_flags:
        inc -= min(60, len(bias_flags) * 8)
    # Hard requirements / years of experience penalty
    if re.search(r"\b\d{1,2}\+?\s*years\b", " ".join(parsed["must_haves"]).lower()):
        # not penalty per se, but flag if combined with gendered terms
        pass
    sub["inclusivity"] = max(0.0, min(100.0, inc))

    # 2. Specificity
    spec_score, spec_sugs = _specificity_score(parsed["responsibilities"])
    sub["specificity"] = spec_score

    # 3. Completeness  (does it have all the parts?)
    comp = 0.0
    if parsed["responsibilities"]:
        comp += 25
    if parsed["must_haves"]:
        comp += 20
    if parsed["nice_to_haves"]:
        comp += 10
    if parsed["benefits"]:
        comp += 10
    if parsed["salary_band"]:
        comp += 15
    elif parsed["tone"] in ("corporate-polished",):
        comp += 5  # corporate tone has slightly weaker expectation
    else:
        comp += 0
    if parsed["culture_cues"]:
        comp += 10
    if parsed["remote_policy"]:
        comp += 10
    sub["completeness"] = comp

    # 4. Length-fit
    wc = _count_words(jd_text)
    if 250 <= wc <= 800:
        length_score = 100.0
    elif wc < 250:
        length_score = max(40.0, wc / 250 * 100)
    else:
        length_score = max(40.0, 100 - (wc - 800) / 10)
    sub["length_fit"] = length_score

    # 5. Tone calibration
    tone_score = 100.0
    if parsed["tone"] == "startup-casual" and bias_flags:
        tone_score -= min(15, len(bias_flags) * 4)
    if parsed["tone"] == "corporate-polished" and not parsed["benefits"]:
        tone_score -= 10
    if parsed["tone"] == "technical-pragmatic" and not parsed["responsibilities"]:
        tone_score -= 30
    sub["tone_calibration"] = max(0.0, min(100.0, tone_score))

    overall = (
        sub["inclusivity"] * 0.30
        + sub["specificity"] * 0.20
        + sub["completeness"] * 0.25
        + sub["length_fit"] * 0.10
        + sub["tone_calibration"] * 0.15
    )
    return {
        "overall": round(overall, 1),
        "subscores": {k: round(v, 1) for k, v in sub.items()},
        "word_count": wc,
        "suggestions": spec_sugs,
    }


# ---------------------------------------------------------------------------
# Missing-essentials detector
# ---------------------------------------------------------------------------

def detect_missing(parsed: dict, bias_flags: list[dict]) -> list[dict]:
    missing = []

    def flag(severity, kind, msg, fix):
        missing.append(
            {"severity": severity, "kind": kind, "message": msg, "fix": fix}
        )

    # Salary band
    if not parsed["salary_band"]:
        flag(
            "high",
            "salary",
            "No salary band disclosed.",
            "Add a range (e.g. '$140K–$180K + equity') — improves apply rate by ~30% and trust.",
        )
    # Remote policy
    if not parsed["remote_policy"]:
        flag(
            "medium",
            "remote",
            "Remote / hybrid / on-site not stated.",
            "Add a one-line policy: 'Remote (US, ET–PT overlap)', 'Hybrid 3 days in SF office', etc.",
        )
    # Must-haves count
    if len(parsed["must_haves"]) < 3:
        flag(
            "high",
            "must_haves",
            f"Only {len(parsed['must_haves'])} must-have bullet(s).",
            "Aim for 4–6 must-haves, ideally each testable in a 30-min screen.",
        )
    elif len(parsed["must_haves"]) > 8:
        flag(
            "medium",
            "must_haves",
            f"{len(parsed['must_haves'])} must-haves — too many dilutes signal.",
            "Cap at 6 must-haves; move the rest to nice-to-haves.",
        )
    # Nice-to-haves
    if not parsed["nice_to_haves"]:
        flag(
            "low",
            "nice_to_haves",
            "No nice-to-haves listed.",
            "Adding 2–4 nice-to-haves widens the funnel without lowering the bar.",
        )
    # Responsibilities count
    if len(parsed["responsibilities"]) < 4:
        flag(
            "high",
            "responsibilities",
            f"Only {len(parsed['responsibilities'])} responsibility bullet(s).",
            "Aim for 5–7 day-in-the-life bullets, mixing project + ops + collaboration.",
        )
    # Benefits
    if not parsed["benefits"]:
        flag(
            "medium",
            "benefits",
            "No benefits mentioned.",
            "List 4–6 (health, retirement, PTO, learning budget, equipment, parental leave).",
        )
    # Culture cues
    if not parsed["culture_cues"]:
        flag(
            "low",
            "culture",
            "No culture cues captured.",
            "Add 1–2 sentences on how the team actually works (e.g. 'async-first, weekly demo, design partners').",
        )
    # EOE
    if not parsed["eoe_statement"]:
        flag(
            "medium",
            "eoe",
            "EEO / equal-opportunity statement not enabled.",
            "Append 'We are an equal-opportunity employer…' — required in many US states.",
        )
    # Bias phrases
    if bias_flags:
        flag(
            "high",
            "bias_language",
            f"{len(bias_flags)} potentially biased / exclusionary phrase(s) detected.",
            "Replace or remove the flagged items in the 'Flags' section.",
        )
    # Vague must-haves
    vague_words = {"etc.", "various", "as needed", "etc", "stuff", "things"}
    vague_hits = [
        m for m in parsed["must_haves"]
        if any(w in m.lower() for w in vague_words)
    ]
    if vague_hits:
        flag(
            "medium",
            "vague_must_haves",
            f"{len(vague_hits)} must-have(s) contain vague language.",
            "Replace 'etc.', 'various', 'as needed' with concrete, testable criteria.",
        )
    return missing


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------

TONE_PREFIXES = {
    "startup-casual": "We're {company_or_team} and we're hiring a {role_title}. ",
    "corporate-polished": "{company} is seeking a {role_title} to join our {team} team. ",
    "technical-pragmatic": "{company_or_team} is hiring a {role_title} to ship {scope}. ",
}

TONE_BULLET_PREFIXES = {
    "startup-casual": [
        "You'll",
        "You'll work on",
        "Expect to",
        "You'll partner with",
        "You'll own",
        "You'll help",
        "You'll shape",
    ],
    "corporate-polished": [
        "Lead",
        "Collaborate with",
        "Drive",
        "Own",
        "Partner with",
        "Contribute to",
        "Support",
    ],
    "technical-pragmatic": [
        "Build",
        "Operate",
        "Design",
        "Own",
        "Debug",
        "Ship",
        "Migrate",
    ],
}

TONE_TEMPLATES = {
    "startup-casual": {
        "header_emoji": "🚀",
        "intro_phrase": "What you'll do:",
        "req_phrase": "What we're looking for:",
        "nice_phrase": "Bonus points for:",
        "benefit_phrase": "What you get:",
        "closing": (
            "If this sounds like you, apply — even if you don't check every box. "
            "We read every application."
        ),
    },
    "corporate-polished": {
        "header_emoji": "📋",
        "intro_phrase": "Responsibilities:",
        "req_phrase": "Required qualifications:",
        "nice_phrase": "Preferred qualifications:",
        "benefit_phrase": "Benefits:",
        "closing": (
            "{company} is an equal-opportunity employer. We value diversity "
            "and are committed to building an inclusive team."
        ),
    },
    "technical-pragmatic": {
        "header_emoji": "🛠️",
        "intro_phrase": "Day-to-day:",
        "req_phrase": "Must-haves:",
        "nice_phrase": "Nice-to-haves:",
        "benefit_phrase": "Stack / perks:",
        "closing": (
            "You'll have autonomy over your stack choices and direct access to users. "
            "We bias toward boring tech, fast feedback loops, and shipping weekly."
        ),
    },
}


def _company_or_team(parsed: dict) -> str:
    if parsed["company"]:
        return parsed["company"]
    if parsed["team"]:
        return f"the {parsed['team']} team"
    return "our team"


def _bulletize(items: list[str], tone: str, role: str) -> list[str]:
    """Add tone-flavored prefixes to bullet items that don't already start verb-first."""
    prefixes = TONE_BULLET_PREFIXES.get(tone, TONE_BULLET_PREFIXES["startup-casual"])
    out = []
    for i, item in enumerate(items):
        s = item.rstrip(".")
        # Heuristic: if it already starts with a verb (capitalized + no preamble), leave it
        first_word = s.split(maxsplit=1)[0] if s else ""
        if first_word and first_word[0].isupper() and len(first_word) > 2:
            out.append(f"- {s}.")
        else:
            prefix = prefixes[i % len(prefixes)]
            out.append(f"- {prefix} {s}.")
    return out


def generate_jd(parsed: dict) -> str:
    tone = parsed["tone"]
    if tone not in TONE_TEMPLATES:
        tone = "startup-casual"
    tpl = TONE_TEMPLATES[tone]
    role = parsed["role_title"] or "this role"
    level = parsed["level"].title() if parsed["level"] else ""
    region_label = parsed["region"].upper().replace("-", " / ")
    company_or_team = _company_or_team(parsed)

    # === Summary ===
    role_label = f"{level} {role}".strip() if role != "this role" else role
    summary = TONE_PREFIXES[tone].format(
        company=parsed["company"] or "the company",
        company_or_team=company_or_team,
        role_title=role_label,
        team=parsed["team"] or "the team",
        scope=parsed["industry"] or "the product",
    )

    if parsed["culture_cues"]:
        summary += parsed["culture_cues"].rstrip(".") + ". "
    if parsed["remote_policy"]:
        summary += f"({parsed['remote_policy'].rstrip('.')})."

    # === Responsibilities ===
    sections = []
    sections.append(f"{tpl['header_emoji']} {role}")
    sections.append("")
    sections.append(summary.strip())
    sections.append("")
    sections.append(tpl["intro_phrase"])
    sections.extend(_bulletize(parsed["responsibilities"] or [
        "Lead work on the team's core product area end-to-end.",
        "Partner with adjacent teams to ship features behind clear metrics.",
        "Contribute to team rituals: planning, demos, post-mortems.",
        "Mentor peers and review code / designs across the team.",
    ], tone, role))

    # === Must-haves ===
    sections.append("")
    sections.append(tpl["req_phrase"])
    if parsed["must_haves"]:
        sections.extend(_bulletize(parsed["must_haves"], tone, role))
    else:
        sections.append(f"- {2}+ years relevant experience in {role.lower()} or adjacent role.")
        sections.append("- Strong written and verbal communication.")
        sections.append("- Track record of shipping impactful work, end-to-end.")

    # === Nice-to-haves ===
    if parsed["nice_to_haves"]:
        sections.append("")
        sections.append(tpl["nice_phrase"])
        sections.extend(_bulletize(parsed["nice_to_haves"], tone, role))

    # === Salary ===
    if parsed["salary_band"]:
        sections.append("")
        sections.append("Compensation")
        sections.append(f"- {parsed['salary_band'].rstrip('.')}.")

    # === Benefits ===
    if parsed["benefits"]:
        sections.append("")
        sections.append(tpl["benefit_phrase"])
        sections.extend(_bulletize(parsed["benefits"], tone, role))

    # === EEO ===
    if parsed["eoe_statement"]:
        sections.append("")
        sections.append(
            f"{parsed['company'] or 'The company'} is an equal-opportunity employer "
            "and value diversity at our company. We do not discriminate on the "
            "basis of race, religion, color, national origin, gender, sexual "
            "orientation, age, marital status, veteran status, or disability."
        )

    # === Closing ===
    sections.append("")
    closing = tpl["closing"].format(company=parsed["company"] or "The company")
    sections.append(closing)

    return "\n".join(sections).strip() + "\n"


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/salary", methods=["POST"])
def api_salary():
    payload = request.get_json(force=True)
    role = (payload.get("role_title") or "").strip()
    level = (payload.get("level") or "mid").strip().lower()
    region = (payload.get("region") or "us-other").strip().lower()
    return jsonify(estimate_salary(role, level, region))


@app.route("/api/scan", methods=["POST"])
def api_scan():
    payload = request.get_json(force=True)
    text = payload.get("text", "")
    bias = scan_bias(text)
    return jsonify({"bias_flags": bias, "word_count": _count_words(text)})


@app.route("/api/generate", methods=["POST"])
def api_generate():
    payload = request.get_json(force=True)
    parsed = _parse_inputs(payload)

    # Bias scan on inputs (responsibilities + must-haves + nice-to-haves + culture)
    blob = "\n".join(
        parsed["responsibilities"]
        + parsed["must_haves"]
        + parsed["nice_to_haves"]
        + [parsed["culture_cues"]]
    )
    bias_flags = scan_bias(blob)

    # Estimate salary
    salary = estimate_salary(parsed["role_title"], parsed["level"], parsed["region"])

    # Generate
    jd_text = generate_jd(parsed)

    # Missing-essentials detection
    missing = detect_missing(parsed, bias_flags)

    # Score
    score = compute_score(parsed, jd_text, bias_flags)

    # Persist
    db = get_db()
    cur = db.execute(
        """INSERT INTO jds
           (created_at, role_title, level, region, tone, score, inputs_json, outputs_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            datetime.utcnow().isoformat(timespec="seconds") + "Z",
            parsed["role_title"] or "(untitled)",
            parsed["level"],
            parsed["region"],
            parsed["tone"],
            int(score["overall"]),
            json.dumps(parsed),
            json.dumps(
                {
                    "jd_text": jd_text,
                    "bias_flags": bias_flags,
                    "missing": missing,
                    "score": score,
                    "salary": salary,
                }
            ),
        ),
    )
    jd_id = cur.lastrowid

    for f in bias_flags:
        db.execute(
            "INSERT INTO flags (jd_id, flag_type, severity, detail) VALUES (?, ?, ?, ?)",
            (jd_id, "bias", f["category"], f"{f['phrase']} → {f['suggestion']}"),
        )
    for m in missing:
        db.execute(
            "INSERT INTO flags (jd_id, flag_type, severity, detail) VALUES (?, ?, ?, ?)",
            (jd_id, "missing", m["severity"], f"{m['kind']}: {m['message']}"),
        )
    db.commit()

    return jsonify(
        {
            "id": jd_id,
            "jd_text": jd_text,
            "bias_flags": bias_flags,
            "missing": missing,
            "score": score,
            "salary": salary,
        }
    )


@app.route("/api/jds", methods=["GET"])
def api_list():
    db = get_db()
    rows = db.execute(
        "SELECT id, created_at, role_title, level, region, tone, score "
        "FROM jds ORDER BY id DESC LIMIT 50"
    ).fetchall()
    return jsonify(
        [
            {
                "id": r["id"],
                "created_at": r["created_at"],
                "role_title": r["role_title"],
                "level": r["level"],
                "region": r["region"],
                "tone": r["tone"],
                "score": r["score"],
            }
            for r in rows
        ]
    )


@app.route("/api/jds/<int:jd_id>", methods=["GET"])
def api_get(jd_id: int):
    db = get_db()
    row = db.execute(
        "SELECT id, created_at, role_title, level, region, tone, score, "
        "inputs_json, outputs_json FROM jds WHERE id = ?",
        (jd_id,),
    ).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    flag_rows = db.execute(
        "SELECT flag_type, severity, detail FROM flags WHERE jd_id = ?",
        (jd_id,),
    ).fetchall()
    return jsonify(
        {
            "id": row["id"],
            "created_at": row["created_at"],
            "role_title": row["role_title"],
            "level": row["level"],
            "region": row["region"],
            "tone": row["tone"],
            "score": row["score"],
            "inputs": json.loads(row["inputs_json"]),
            "outputs": json.loads(row["outputs_json"]),
            "flags": [dict(f) for f in flag_rows],
        }
    )


@app.route("/api/jds/<int:jd_id>", methods=["DELETE"])
def api_delete(jd_id: int):
    db = get_db()
    db.execute("DELETE FROM jds WHERE id = ?", (jd_id,))
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/export/<int:jd_id>", methods=["GET"])
def api_export(jd_id: int):
    fmt = (request.args.get("format") or "md").lower()
    db = get_db()
    row = db.execute(
        "SELECT outputs_json, role_title FROM jds WHERE id = ?", (jd_id,)
    ).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    out = json.loads(row["outputs_json"])
    text = out["jd_text"]
    if fmt == "json":
        return app.response_class(
            json.dumps(out, indent=2),
            mimetype="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="jd-{jd_id}.json"'
            },
        )
    # md
    return app.response_class(
        text, mimetype="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="jd-{jd_id}.md"'}
    )


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5057, debug=False)
