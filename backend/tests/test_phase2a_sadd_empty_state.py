"""Phase 2A — SADD empty-state root cause and cache schema validation."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.jsx"
DETAIL = Path(__file__).resolve().parents[2] / "frontend" / "src" / "components" / "DetailAlokasi.jsx"


class CacheSchemaTest(unittest.TestCase):
    """The dashboard payload is never restored from a stale browser copy.

    The old guard validated a localStorage copy of a ~8 MB payload. That copy
    is gone: it exceeded typical quotas and could outlive the backend snapshot.
    The contract now is an in-memory ETag: a refresh either gets the current
    snapshot or a 304, so a stale payload cannot be rendered at all.
    """

    def setUp(self):
        self.source = APP.read_text(encoding="utf-8")

    def test_no_stale_browser_cache_is_restored(self):
        self.assertNotIn("localStorage.getItem('sdss_data_cache_v3')", self.source)
        self.assertNotIn("localStorage.setItem('sdss_data_cache_v3'", self.source)

    def test_refresh_carries_the_etag(self):
        self.assertIn("'If-None-Match': etagRef.current", self.source)
        self.assertIn("if (res.status === 304)", self.source)

    def test_polling_is_single_flight(self):
        self.assertIn("if (inFlightRef.current) return;", self.source)

    def test_errors_surface_the_real_cause(self):
        self.assertIn("Gagal memuat data dari backend (", self.source)


class EmptyStateMessageTest(unittest.TestCase):
    """The message must not claim 'not published' when ADM4 is simply unknown."""

    def setUp(self):
        self.source = DETAIL.read_text(encoding="utf-8")

    def test_message_does_not_claim_catalog_unpublished(self):
        self.assertNotIn("katalog SADD untuk desa itu belum dipublikasikan", self.source)

    def test_message_names_the_real_cause(self):
        self.assertIn("kode ADM4-nya belum tersedia pada data dashboard", self.source)

    def test_no_borrowing_claim_kept(self):
        self.assertIn("tidak ada angka yang disalin dari desa lain", self.source)

    def test_parent_fallback_still_rendered(self):
        self.assertIn("fallbackBlock && Array.isArray(fallbackBlock.items)", self.source)
        self.assertIn("Data SADD {fbLevelLabel}", self.source)

    def test_unavailable_branch_requires_missing_adm4(self):
        self.assertIn("if (!adm4 && !data) {", self.source)


class NoRawMarkdownTest(unittest.TestCase):
    """The literal `**svg**` must not appear as UI text."""

    ROOT = Path(__file__).resolve().parents[2] / "frontend" / "src"

    def test_no_literal_svg_markdown_in_jsx(self):
        offenders = []
        for path in self.ROOT.rglob("*.jsx"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            if "**svg**" in text:
                offenders.append(path.name)
        self.assertEqual(offenders, [])

    def test_no_markdown_renderer_was_added(self):
        pkg = (Path(__file__).resolve().parents[2] / "frontend" / "package.json").read_text(encoding="utf-8")
        for lib in ("react-markdown", "marked", "remark"):
            self.assertNotIn(lib, pkg)

    def test_svg_usages_are_css_or_assets_only(self):
        jsx = [p for p in self.ROOT.rglob("*.jsx")
               if "svg" in p.read_text(encoding="utf-8", errors="ignore").lower()]
        self.assertEqual(jsx, [])


class CatalogStillDynamicTest(unittest.TestCase):
    """The detail panel never hardcodes a commodity list."""

    def test_no_fixed_seventeen_items(self):
        source = DETAIL.read_text(encoding="utf-8")
        for name in ("beras", "air_minum", "selimut", "matras"):
            self.assertNotIn(f"'{name}'", source)

    def test_rows_come_from_the_payload(self):
        source = DETAIL.read_text(encoding="utf-8")
        self.assertIn("block.items", source)


class ZeroValuePreservedTest(unittest.TestCase):
    """A published zero must render as zero, not as absence."""

    def test_detail_prints_the_raw_value(self):
        source = DETAIL.read_text(encoding="utf-8")
        self.assertIn("formatQty(", source)

    def test_zero_is_printed_not_swapped_for_a_dash(self):
        source = DETAIL.read_text(encoding="utf-8")
        body = source.split("function formatQty(value)", 1)[1].split("}", 1)[0]
        self.assertIn("toLocaleString", body)
        self.assertNotIn("return '-'", body)
        self.assertNotIn("return '&mdash;'", body)


if __name__ == "__main__":
    unittest.main()
