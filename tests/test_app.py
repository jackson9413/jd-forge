"""Tests for jd-forge. Run with: python -m unittest tests.test_app -v"""

import unittest
import sys
import os
import json
import tempfile
from pathlib import Path

# Make app importable — tests/ is a subdir, so add parent to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as app_module  # noqa: E402


class TestScanBias(unittest.TestCase):
    def test_clean_text_returns_empty(self):
        flags = app_module.scan_bias("We are looking for a backend engineer with 5+ years of Python.")
        self.assertEqual(flags, [])

    def test_detects_rockstar(self):
        flags = app_module.scan_bias("Looking for a rockstar developer")
        self.assertTrue(any(f["phrase"] == "rockstar" for f in flags))

    def test_detects_ninja(self):
        flags = app_module.scan_bias("Need a Python ninja for our team")
        self.assertTrue(any(f["phrase"] == "ninja" for f in flags))

    def test_detects_self_starter_cliche(self):
        flags = app_module.scan_bias("Must be a self-starter who can own work end-to-end")
        self.assertTrue(any(f["phrase"] == "self-starter" for f in flags))

    def test_detects_fast_paced(self):
        flags = app_module.scan_bias("We are a fast-paced environment")
        self.assertTrue(any(f["phrase"] == "fast-paced" for f in flags))

    def test_word_boundary(self):
        # "rock" should not match "rockstar" via word-boundary check.
        # But "rockstar" itself should match if present.
        flags = app_module.scan_bias("This role rocks because we rock the codebase")
        self.assertEqual(flags, [])

    def test_no_duplicate_flags(self):
        flags = app_module.scan_bias("rockstar ninja guru wizard")
        phrases = [f["phrase"] for f in flags]
        self.assertEqual(len(phrases), len(set(phrases)))


class TestParseInputs(unittest.TestCase):
    def test_basic(self):
        parsed = app_module._parse_inputs({
            "role_title": "Senior Engineer",
            "responsibilities": "- Ship features\n- Review code",
            "must_haves": "5 years Python\nStrong SQL",
        })
        self.assertEqual(parsed["role_title"], "Senior Engineer")
        self.assertEqual(parsed["responsibilities"], ["Ship features", "Review code"])
        self.assertEqual(parsed["must_haves"], ["5 years Python", "Strong SQL"])

    def test_strips_bullets(self):
        parsed = app_module._parse_inputs({
            "responsibilities": "• Item one\n* Item two\n- Item three\n· Item four",
        })
        self.assertEqual(len(parsed["responsibilities"]), 4)
        self.assertEqual(parsed["responsibilities"][0], "Item one")

    def test_defaults(self):
        parsed = app_module._parse_inputs({})
        self.assertEqual(parsed["level"], "mid")
        self.assertEqual(parsed["tone"], "startup-casual")
        self.assertTrue(parsed["eoe_statement"])

    def test_empty_lines_skipped(self):
        parsed = app_module._parse_inputs({
            "responsibilities": "First\n\n\nSecond\n   \nThird",
        })
        self.assertEqual(parsed["responsibilities"], ["First", "Second", "Third"])


class TestEstimateSalary(unittest.TestCase):
    def test_software_engineer_mid_us_other(self):
        s = app_module.estimate_salary("Software Engineer", "mid", "us-other")
        # base 130K * 1.0 * 1.0 = 130K
        self.assertEqual(s["base_midpoint_usd"], 130000)
        self.assertEqual(s["role_match"], "software engineer")

    def test_senior_engineer_sf(self):
        s = app_module.estimate_salary("Senior Software Engineer", "senior", "us-sf")
        # 175K * 1.35 * 1.45 ≈ 342K, rounded to nearest 5K
        # Acceptable range: 335K-345K
        self.assertGreater(s["base_midpoint_usd"], 330000)
        self.assertLess(s["base_midpoint_usd"], 350000)

    def test_intern_lower_than_senior(self):
        s_int = app_module.estimate_salary("Software Engineer", "intern", "us-other")
        s_sr = app_module.estimate_salary("Software Engineer", "senior", "us-other")
        self.assertLess(s_int["base_midpoint_usd"], s_sr["base_midpoint_usd"])

    def test_unknown_role_uses_default(self):
        s = app_module.estimate_salary("Underwater Basket Weaver", "mid", "us-other")
        self.assertEqual(s["role_match"], "default")

    def test_band_range_is_15pct(self):
        s = app_module.estimate_salary("Data Engineer", "mid", "us-other")
        self.assertAlmostEqual(s["low_usd"] / s["base_midpoint_usd"], 0.85, delta=0.02)
        self.assertAlmostEqual(s["high_usd"] / s["base_midpoint_usd"], 1.15, delta=0.02)

    def test_longest_role_match_wins(self):
        # "senior software engineer" should win over "software engineer"
        s = app_module.estimate_salary("Senior Software Engineer", "mid", "us-other")
        self.assertEqual(s["role_match"], "senior software engineer")


class TestSpecificityScore(unittest.TestCase):
    def test_empty_zero(self):
        score, sugs = app_module._specificity_score([])
        self.assertEqual(score, 0)
        self.assertTrue(len(sugs) > 0)

    def test_quantified_bullets_score_higher(self):
        score_with, _ = app_module._specificity_score([
            "Reduce p95 latency by 40%",
            "Ship 3 features per quarter to 50K MAU",
            "Mentor 2 junior engineers and grow them to mid-level",
            "Own $1M annual budget allocation",
            "Partner with PM to scope roadmap",
        ])
        score_without, _ = app_module._specificity_score([
            "Do work",
            "Help team",
            "Be involved",
            "Various duties",
            "Other things",
        ])
        self.assertGreater(score_with, score_without)

    def test_short_bullets_penalized(self):
        score, sugs = app_module._specificity_score(["hi", "ok", "ship", "win", "code"])
        self.assertLess(score, 80)
        self.assertTrue(any("too short" in s for s in sugs))

    def test_long_bullets_penalized(self):
        very_long = [" ".join(["word"] * 50)] * 3
        score, sugs = app_module._specificity_score(very_long)
        self.assertLess(score, 90)
        self.assertTrue(any("too long" in s for s in sugs))


class TestDetectMissing(unittest.TestCase):
    def test_full_jd_no_flags(self):
        parsed = app_module._parse_inputs({
            "responsibilities": "R1\nR2\nR3\nR4\nR5",
            "must_haves": "M1\nM2\nM3\nM4",
            "nice_to_haves": "N1\nN2",
            "benefits": "B1\nB2\nB3",
            "salary_band": "$140K–$180K",
            "remote_policy": "Remote (US)",
            "culture_cues": "Async-first",
        })
        flags = app_module.detect_missing(parsed, [])
        high = [m for m in flags if m["severity"] == "high"]
        self.assertEqual(len(high), 0)

    def test_no_salary_band_flagged(self):
        parsed = app_module._parse_inputs({})
        flags = app_module.detect_missing(parsed, [])
        salary = [m for m in flags if m["kind"] == "salary"]
        self.assertEqual(len(salary), 1)
        self.assertEqual(salary[0]["severity"], "high")

    def test_too_few_responsibilities_flagged(self):
        parsed = app_module._parse_inputs({
            "responsibilities": "Just one",
            "must_haves": "M1\nM2\nM3\nM4",
            "benefits": "B1\nB2\nB3\nB4",
            "salary_band": "$X",
        })
        flags = app_module.detect_missing(parsed, [])
        resp = [m for m in flags if m["kind"] == "responsibilities"]
        self.assertEqual(len(resp), 1)

    def test_too_many_must_haves_flagged(self):
        parsed = app_module._parse_inputs({
            "responsibilities": "R1\nR2\nR3\nR4\nR5",
            "must_haves": "\n".join(f"M{i}" for i in range(10)),
            "benefits": "B1\nB2\nB3",
            "salary_band": "$X",
        })
        flags = app_module.detect_missing(parsed, [])
        must = [m for m in flags if m["kind"] == "must_haves"]
        self.assertEqual(len(must), 1)
        self.assertEqual(must[0]["severity"], "medium")

    def test_bias_flags_trigger_missing_flag(self):
        parsed = app_module._parse_inputs({})
        flags = app_module.detect_missing(parsed, [{"phrase": "rockstar", "category": "gendered", "suggestion": "expert"}])
        bias_flag = [m for m in flags if m["kind"] == "bias_language"]
        self.assertEqual(len(bias_flag), 1)

    def test_vague_must_haves_flagged(self):
        parsed = app_module._parse_inputs({
            "responsibilities": "R1\nR2\nR3\nR4\nR5",
            "must_haves": "Strong Python\nVarious duties as needed\n5 years experience",
            "benefits": "B1\nB2\nB3",
            "salary_band": "$X",
        })
        flags = app_module.detect_missing(parsed, [])
        vague = [m for m in flags if m["kind"] == "vague_must_haves"]
        self.assertEqual(len(vague), 1)


class TestGenerateJD(unittest.TestCase):
    def test_includes_role_title(self):
        parsed = app_module._parse_inputs({"role_title": "Backend Engineer", "tone": "startup-casual"})
        out = app_module.generate_jd(parsed)
        self.assertIn("Backend Engineer", out)

    def test_includes_eoe_when_enabled(self):
        parsed = app_module._parse_inputs({"eoe_statement": True, "company": "Acme"})
        out = app_module.generate_jd(parsed)
        self.assertIn("equal-opportunity employer", out.lower())

    def test_excludes_eoe_when_disabled(self):
        parsed = app_module._parse_inputs({"eoe_statement": False})
        out = app_module.generate_jd(parsed)
        self.assertNotIn("equal-opportunity employer", out.lower())

    def test_tone_corporate_uses_corporate_phrases(self):
        parsed = app_module._parse_inputs({"tone": "corporate-polished", "company": "Acme"})
        out = app_module.generate_jd(parsed)
        self.assertIn("Responsibilities:", out)
        self.assertIn("Required qualifications:", out)

    def test_tone_startup_uses_casual_phrases(self):
        parsed = app_module._parse_inputs({"tone": "startup-casual"})
        out = app_module.generate_jd(parsed)
        self.assertIn("What you'll do:", out)

    def test_tone_technical_uses_tech_phrases(self):
        parsed = app_module._parse_inputs({
            "tone": "technical-pragmatic",
            "role_title": "Backend Engineer",
            "benefits": "B1\nB2\nB3\nB4",
        })
        out = app_module.generate_jd(parsed)
        self.assertIn("Day-to-day:", out)
        self.assertIn("Stack / perks:", out)
        self.assertIn("Backend Engineer", out)

    def test_salary_band_included_when_provided(self):
        parsed = app_module._parse_inputs({"salary_band": "$140K–$180K + equity"})
        out = app_module.generate_jd(parsed)
        self.assertIn("$140K–$180K", out)

    def test_remote_policy_in_summary(self):
        parsed = app_module._parse_inputs({"remote_policy": "Remote (US, ET–PT overlap)"})
        out = app_module.generate_jd(parsed)
        self.assertIn("Remote (US, ET–PT overlap)", out)

    def test_default_responsibilities_when_empty(self):
        parsed = app_module._parse_inputs({})
        out = app_module.generate_jd(parsed)
        self.assertIn("Lead work on the team's core product area", out)

    def test_falls_back_to_default_tone(self):
        parsed = app_module._parse_inputs({"tone": "invalid-tone-name"})
        out = app_module.generate_jd(parsed)
        # Should fall back to startup-casual phrasing
        self.assertIn("What you'll do:", out)


class TestComputeScore(unittest.TestCase):
    def test_perfect_jd_high_score(self):
        parsed = app_module._parse_inputs({
            "responsibilities": [
                "Reduce p95 latency by 40% across 50M daily requests",
                "Ship 3 features per quarter to 100K MAU users",
                "Mentor 2 junior engineers through promotion to mid",
                "Own $1M annual cloud budget allocation",
                "Partner with PM to scope $5M roadmap",
            ],
            "must_haves": [
                "5+ years Python experience",
                "Strong SQL and data modeling",
                "Experience with distributed systems",
                "Excellent written communication",
            ],
            "nice_to_haves": [
                "Familiarity with dbt",
                "Open-source contributions",
            ],
            "benefits": [
                "Equity",
                "Unlimited PTO (3-week min)",
                "$2K learning budget",
                "Top-tier health/dental/vision",
            ],
            "salary_band": "$140K–$180K + equity",
            "remote_policy": "Remote (US, ET–PT overlap)",
            "culture_cues": "Async-first, ship weekly",
            "tone": "startup-casual",
        })
        score = app_module.compute_score(parsed, app_module.generate_jd(parsed), [])
        self.assertGreater(score["overall"], 75)

    def test_bias_flags_lower_inclusivity(self):
        parsed = app_module._parse_inputs({})
        jd = "Looking for a rockstar ninja wizard to dominate the market."
        score_clean = app_module.compute_score(parsed, jd, [])
        score_dirty = app_module.compute_score(parsed, jd, [
            {"phrase": "rockstar", "category": "gendered", "suggestion": "expert"},
            {"phrase": "ninja", "category": "gendered", "suggestion": "specialist"},
            {"phrase": "wizard", "category": "gendered", "suggestion": "expert"},
        ])
        self.assertGreater(score_clean["subscores"]["inclusivity"],
                            score_dirty["subscores"]["inclusivity"])

    def test_word_count_reported(self):
        parsed = app_module._parse_inputs({})
        score = app_module.compute_score(parsed, app_module.generate_jd(parsed), [])
        self.assertGreater(score["word_count"], 100)

    def test_subscore_keys(self):
        parsed = app_module._parse_inputs({})
        score = app_module.compute_score(parsed, app_module.generate_jd(parsed), [])
        for k in ("inclusivity", "specificity", "completeness", "length_fit", "tone_calibration"):
            self.assertIn(k, score["subscores"])


class TestIntegration(unittest.TestCase):
    """End-to-end using Flask test client with a temp DB."""

    def setUp(self):
        # Redirect DB to temp file
        self._orig_db = app_module.DB_PATH
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        app_module.DB_PATH = Path(tmp.name)
        self.tmp_db = Path(tmp.name)
        app_module.init_db()
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        app_module.DB_PATH = self._orig_db
        try:
            os.unlink(self.tmp_db)
        except OSError:
            pass

    def test_full_generate_flow(self):
        res = self.client.post("/api/generate", json={
            "role_title": "Senior Backend Engineer",
            "level": "senior",
            "region": "us-sf",
            "responsibilities": "Reduce p95 latency by 40%\nShip 2 features per quarter\nMentor 2 juniors\nPartner with PM",
            "must_haves": "5+ years Python\nStrong SQL\nDistributed systems",
            "nice_to_haves": "Open-source contributions",
            "benefits": "Equity\nUnlimited PTO\n$2K learning",
            "salary_band": "$170K–$210K",
            "remote_policy": "Remote (US)",
            "culture_cues": "Async-first",
            "tone": "startup-casual",
            "company": "Acme",
        })
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn("jd_text", data)
        self.assertIn("Senior Backend Engineer", data["jd_text"])
        self.assertGreater(data["score"]["overall"], 60)
        # Salary band is base_midpoint rounded to nearest $5K, then ±15% rounded to nearest $1K.
        midpoint = data["salary"]["base_midpoint_usd"]
        expected_low = int(round(midpoint * 0.85 / 1000) * 1000)
        expected_high = int(round(midpoint * 1.15 / 1000) * 1000)
        # Allow ±$1K rounding wiggle.
        self.assertAlmostEqual(data["salary"]["low_usd"], expected_low, delta=1000)
        self.assertAlmostEqual(data["salary"]["high_usd"], expected_high, delta=1000)

    def test_generate_with_bias_flags(self):
        res = self.client.post("/api/generate", json={
            "role_title": "Engineer",
            "responsibilities": "Be a rockstar ninja wizard and dominate the market",
            "must_haves": "Self-starter mindset",
        })
        data = res.get_json()
        self.assertGreater(len(data["bias_flags"]), 0)
        bias_kinds = {m["kind"] for m in data["missing"]}
        self.assertIn("bias_language", bias_kinds)

    def test_salary_endpoint(self):
        res = self.client.post("/api/salary", json={
            "role_title": "Senior Data Engineer",
            "level": "senior",
            "region": "us-sf",
        })
        data = res.get_json()
        self.assertEqual(data["role_match"], "data engineer")  # "data engineer" matches because "data engineer" is in ROLE_BASE_USD; "senior data engineer" contains "data engineer"
        self.assertGreater(data["base_midpoint_usd"], 150000)

    def test_list_and_get_and_delete(self):
        # Generate
        r1 = self.client.post("/api/generate", json={"role_title": "Test Role 1"})
        id1 = r1.get_json()["id"]
        r2 = self.client.post("/api/generate", json={"role_title": "Test Role 2"})
        id2 = r2.get_json()["id"]

        # List
        lst = self.client.get("/api/jds").get_json()
        self.assertEqual(len(lst), 2)

        # Get
        g = self.client.get(f"/api/jds/{id1}").get_json()
        self.assertEqual(g["role_title"], "Test Role 1")
        self.assertIn("jd_text", g["outputs"])
        self.assertIn("flags", g)

        # Delete
        d = self.client.delete(f"/api/jds/{id1}")
        self.assertEqual(d.status_code, 200)
        lst2 = self.client.get("/api/jds").get_json()
        self.assertEqual(len(lst2), 1)

    def test_export_md(self):
        r = self.client.post("/api/generate", json={"role_title": "Export Test"})
        jd_id = r.get_json()["id"]
        res = self.client.get(f"/api/export/{jd_id}?format=md")
        self.assertEqual(res.status_code, 200)
        self.assertIn("text/markdown", res.content_type)
        self.assertIn("Export Test", res.data.decode())

    def test_export_json(self):
        r = self.client.post("/api/generate", json={"role_title": "ExportJSON Test"})
        jd_id = r.get_json()["id"]
        res = self.client.get(f"/api/export/{jd_id}?format=json")
        self.assertEqual(res.status_code, 200)
        body = json.loads(res.data)
        self.assertIn("jd_text", body)
        self.assertIn("score", body)

    def test_get_missing(self):
        res = self.client.get("/api/jds/9999")
        self.assertEqual(res.status_code, 404)


if __name__ == "__main__":
    unittest.main()
