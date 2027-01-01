"""Tests for quota_sidebar.py. Run with: python3 -m unittest discover -s tests -v"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import quota_sidebar as q  # noqa: E402


def make_executable(path: Path, body: str) -> Path:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


POPULATED = [
    {
        "provider": "opencodego",
        "rateWindowLabels": {"primary": "5h", "secondary": "Weekly", "tertiary": "Monthly"},
        "usage": {
            "primary": {"usedPercent": 10.0, "resetsAt": "2026-12-30T15:25:00Z"},
            "secondary": {"usedPercent": 17.0, "resetsAt": "2027-01-04T01:00:00Z"},
            "tertiary": {"usedPercent": 15.0, "resetsAt": "2027-01-22T01:00:00Z"},
        },
        "pace": {"primary": {"deltaPercent": -78.0}, "secondary": {"deltaPercent": 20.0}},
    },
    {
        "provider": "antigravity",
        "rateWindowLabels": {"primary": "Gemini Models", "secondary": "Claude"},
        "usage": {
            "extraRateWindows": [
                {"id": "antigravity-quota-summary-gemini-5h", "title": "Gemini 5-hour",
                 "window": {"usedPercent": 33.0, "resetsAt": "2026-12-30T16:03:11Z"}},
                {"id": "antigravity-quota-summary-gemini-weekly", "title": "Gemini weekly",
                 "window": {"usedPercent": 14.0, "resetsAt": "2027-01-04T01:21:58Z"}},
                {"id": "antigravity-quota-summary-3p-weekly", "title": "Claude weekly",
                 "window": {"usedPercent": 0.0}},
            ]
        },
    },
    {
        "provider": "minimax",
        "rateWindowLabels": {"primary": "Prompts", "secondary": "Window"},
        "usage": {
            "primary": {"usedPercent": 1.0, "resetsAt": "2026-12-30T15:00:00Z"},
            "secondary": {"usedPercent": 0.0, "resetDescription": "Unlimited"},
        },
    },
    {"provider": "cursor", "error": {"kind": "provider", "message": "no session"}},
]


class TempCacheCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="quota-sidebar-test-"))
        self.cache = self.tmp / "cache.json"
        self.patches = [
            mock.patch.object(q, "CACHE_PATH", self.cache),
            mock.patch.object(q, "LOGOS_DIR", self.tmp / "logos"),
            mock.patch.object(q, "CODEXBAR_RESOURCES", self.tmp / "CodexBarResources"),
        ]
        for p in self.patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))


class TestFormatting(TempCacheCase):
    def test_format_remaining_thresholds_and_clamping(self):
        self.assertIn(f"{q.GREEN} 50%", q.format_remaining(50))
        self.assertIn(f"{q.YELLOW} 49%", q.format_remaining(51))
        self.assertIn(f"{q.YELLOW} 20%", q.format_remaining(80))
        self.assertIn(f"{q.RED} 19%", q.format_remaining(81))
        self.assertIn(f"{q.RED}  0%", q.format_remaining(150))
        self.assertIn(f"{q.GREEN}100%", q.format_remaining(-50))

    def test_compact_label_replacements(self):
        self.assertEqual(q.compact_label("5-hour"), "5h")
        self.assertEqual(q.compact_label("Weekly"), "Wk")
        self.assertEqual(q.compact_label("Gemini 5-hour"), "Gem 5h")
        self.assertEqual(q.compact_label("Claude/GPT Monthly"), "Cld Mo")
        self.assertEqual(q.compact_label("Premium"), "Prem")
        self.assertEqual(q.compact_label("Prompts"), "5h")

    def test_format_reset_empty_and_past(self):
        self.assertEqual(q.format_reset(None), "")
        self.assertEqual(q.format_reset("not-a-date"), "")
        now = datetime.now(timezone.utc)
        soon = (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        later = (now + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertRegex(q.format_reset(soon), r"^\d{2}:\d{2}$")
        self.assertRegex(q.format_reset(later), r"^[A-Z][a-z]{2} \d{1,2}$")

    def test_format_subline_pace_and_reset(self):
        sub = q.format_subline({"deltaPercent": -77.4}, "2026-12-30T15:25:00Z")
        self.assertIn(f"{q.GREEN}+77%", sub)
        self.assertIn("·", sub)
        sub2 = q.format_subline({"deltaPercent": 20.0}, None)
        self.assertEqual(sub2, f"  {q.RED}-20%{q.RESET}")
        sub3 = q.format_subline({"deltaPercent": 14.0}, None)
        self.assertIn(f"{q.YELLOW}-14%", sub3)
        self.assertEqual(q.format_subline(None, None), "")

    def test_parse_csv(self):
        self.assertEqual(q._parse_csv(None), [])
        self.assertEqual(q._parse_csv(""), [])
        self.assertEqual(q._parse_csv("MiniMax, cursor ,, "), ["minimax", "cursor"])


class TestRender(TempCacheCase):
    def test_render_entry_hides_errors_and_unlimited(self):
        self.assertEqual(q.render_entry(POPULATED[3], use_logos=False), [])
        lines = q.render_entry(POPULATED[2], use_logos=False)
        self.assertIn("MiniMax", lines[0])
        self.assertTrue(any("5h" in line and "99%" in line for line in lines))
        self.assertFalse(any("Win" in line for line in lines))

    def test_render_entry_extra_windows(self):
        lines = q.render_entry(POPULATED[1], use_logos=False)
        joined = "\n".join(lines)
        self.assertIn("Gem 5h", joined)
        self.assertIn("67%", joined)
        self.assertIn("Gem wk", joined)
        self.assertIn("86%", joined)
        self.assertIn("Claude wk", joined)

    def test_render_all_hides_errors_order_and_hide(self):
        rendered = q.render_all(POPULATED, use_logos=False, order=["minimax", "cursor", "antigravity"],
                                hide={"opencodego"})
        self.assertNotIn("OpenCode Go", rendered)
        self.assertNotIn("Cursor", rendered)
        self.assertLess(rendered.index("MiniMax"), rendered.index("Antigravity"))
        with_logos = q.render_all(POPULATED, use_logos=True, order=None, hide=None)
        self.assertIn("OpenCode Go", with_logos)
        self.assertIn("MiniMax", with_logos)


class TestCacheAndFetch(TempCacheCase):
    def test_effective_cache_ttl(self):
        self.assertEqual(q.effective_cache_ttl(45, True), 45)
        self.assertEqual(q.effective_cache_ttl(45, False), q.REFRESH_CACHE_GRACE)
        self.assertEqual(q.effective_cache_ttl(0, False), 0)
        self.assertEqual(q.effective_cache_ttl(2, False), 2)

    def test_cache_roundtrip_and_ttl(self):
        q._write_cache(POPULATED)
        self.assertEqual(q.fetch_usage(cache_ttl=45), POPULATED)
        old = time.time() - 600
        os.utime(self.cache, (old, old))
        self.assertIsNone(q._read_cache(45))
        self.assertEqual(q._read_cache(float("inf")), POPULATED)

    def test_cache_ignores_corrupt_or_non_list(self):
        self.cache.write_text("{not json")
        self.assertIsNone(q._read_cache(45))
        self.cache.write_text(json.dumps({"provider": "minimax"}))
        self.assertIsNone(q._read_cache(45))

    def test_fetch_usage_parses_and_writes_cache(self):
        payload = json.dumps([{"provider": "minimax", "usage": {"primary": {"usedPercent": 5}}}])
        fake = make_executable(self.tmp / "codexbar", "#!/bin/sh\ncat <<'EOF'\n" + payload + "\nEOF\n")
        with mock.patch.object(q, "find_codexbar", return_value=str(fake)):
            data = q.fetch_usage(cache_ttl=45)
        self.assertEqual(data, json.loads(payload))
        self.assertTrue(self.cache.is_file())
        self.assertEqual(json.loads(self.cache.read_text()), data)

    def test_fetch_usage_errors(self):
        fake = make_executable(self.tmp / "codexbar_fail", "#!/bin/sh\necho boom >&2\nexit 1\n")
        with mock.patch.object(q, "find_codexbar", return_value=str(fake)):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                q.fetch_usage(cache_ttl=0)
        bad = make_executable(self.tmp / "codexbar_bad", "#!/bin/sh\necho '{\"provider\": 1}'\n")
        with mock.patch.object(q, "find_codexbar", return_value=str(bad)):
            with self.assertRaisesRegex(RuntimeError, "Unexpected JSON"):
                q.fetch_usage(cache_ttl=0)

    def test_run_bounded_timeout_kills_process_group(self):
        sleeper = make_executable(self.tmp / "sleeper", "#!/bin/sh\nsleep 30\n")
        start = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            q._run_bounded([str(sleeper)], 0.5)
        self.assertLess(time.monotonic() - start, 4.0)

    def test_fetch_usage_timeout_raises_runtime_error(self):
        sleeper = make_executable(self.tmp / "codexbar_slow", "#!/bin/sh\nsleep 30\n")
        with mock.patch.object(q, "find_codexbar", return_value=str(sleeper)):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                q.fetch_usage(cache_ttl=0, timeout=0.5)

    def test_find_codexbar_default_path(self):
        with mock.patch.object(q.shutil, "which", return_value="/custom/codexbar"):
            self.assertEqual(q.find_codexbar(), "/custom/codexbar")


class TestFrameAndSchedule(TempCacheCase):
    def test_next_tick_deadline(self):
        d, s = q.next_tick_deadline(0.0, 60.0, 3.0)
        self.assertEqual((d, s), (60.0, 57.0))
        d2, s2 = q.next_tick_deadline(0.0, 10.0, 30.0)
        self.assertEqual((d2, s2), (30.0, 0.0))

    def test_build_frame_with_cached_data(self):
        q._write_cache(POPULATED)
        frame = q.build_frame(False, cache_ttl=45, order=["minimax"], hide={"cursor"}, first_frame=True)
        self.assertTrue(frame.startswith("\x1b_Ga=d,d=A,q=2\x1b\\\x1b[2J\x1b[H\x1b[?25l"))
        self.assertFalse(frame.endswith("\n"))
        self.assertIn("MiniMax", frame)
        self.assertLess(frame.index("MiniMax"), frame.index("OpenCode Go"))

    def test_build_frame_falls_back_to_stale_cache_on_error(self):
        q._write_cache(POPULATED)
        old = time.time() - 600
        os.utime(self.cache, (old, old))
        failing = make_executable(self.tmp / "codexbar_fail2", "#!/bin/sh\nexit 1\n")
        with mock.patch.object(q, "find_codexbar", return_value=str(failing)):
            frame = q.build_frame(False, cache_ttl=45, first_frame=False)
        self.assertIn("MiniMax", frame)
        self.assertIn("stale:", frame)

    def test_build_frame_reports_error_without_cache(self):
        failing = make_executable(self.tmp / "codexbar_fail3", "#!/bin/sh\nexit 1\n")
        with mock.patch.object(q, "find_codexbar", return_value=str(failing)):
            frame = q.build_frame(False, cache_ttl=0, first_frame=True)
        self.assertIn("Error:", frame)


class TestLayoutHelpers(TempCacheCase):
    LAYOUT = {
        "rect": [0, 0, 1, 1],
        "split": {
            "split_id": "split:1",
            "direction": "horizontal",
            "ratio": 0.86,
            "before": {"block_id": "block:main"},
            "after": {"block_id": "block:side"},
        },
    }

    def test_contains_block(self):
        self.assertTrue(q._contains_block(self.LAYOUT, "block:main"))
        self.assertTrue(q._contains_block(self.LAYOUT, "block:side"))
        self.assertFalse(q._contains_block(self.LAYOUT, "block:other"))
        self.assertFalse(q._contains_block(None, "block:main"))

    def test_first_block_id(self):
        self.assertEqual(q._first_block_id(self.LAYOUT), "block:main")
        self.assertIsNone(q._first_block_id({}))

    def test_find_after_split(self):
        split, before = q._find_after_split(self.LAYOUT, "block:side")
        self.assertIs(split, self.LAYOUT["split"])
        self.assertEqual(before, "block:main")
        self.assertEqual(q._find_after_split(self.LAYOUT, "block:main"), (None, None))


class TestCliSmoke(TempCacheCase):
    """Run the script as a subprocess with a fake codexbar on PATH."""

    def test_prints_rendered_providers(self):
        bindir = self.tmp / "bin"
        bindir.mkdir()
        payload = json.dumps([
            {"provider": "minimax", "rateWindowLabels": {"primary": "5h"},
             "usage": {"primary": {"usedPercent": 12.0, "resetsAt": None}}},
        ])
        make_executable(bindir / "codexbar", "#!/bin/sh\ncat <<'EOF'\n" + payload + "\nEOF\n")
        env = dict(os.environ)
        env["PATH"] = f"{bindir}:{env.get('PATH', '')}"
        env["TMPDIR"] = str(self.tmp)
        proc = subprocess.run(
            [sys.executable, str(ROOT / "quota_sidebar.py"), "--no-logos", "--cache-ttl", "0",
             "--order", "minimax"],
            capture_output=True, text=True, env=env, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("MiniMax", proc.stdout)
        self.assertIn("88%", proc.stdout)

    def test_push_requires_target_arguments(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "quota_sidebar.py"), "--push"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--push requires", proc.stderr)


if __name__ == "__main__":
    unittest.main()
