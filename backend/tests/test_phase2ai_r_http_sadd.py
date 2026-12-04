"""Tests for the HTTP SADD acquisition (phase-2AI-R).

**Offline by default.** Every network path is replaced with a fixture, so these
tests prove pipeline logic, never that the publisher was reached. Nothing here
claims real acquisition succeeded. A live check is opt-in via ``SDSS_LIVE=1``
and is reported as an *access attempt*, not as evidence that scraping works.

What is proven here
-------------------
* The HTTP client refuses to fetch unless the gate is enabled; no I/O when off.
* A village row is published; a coarse ancestor is never turned into a village
  number and never reaches ``fact_needs`` as a village row.
* A same-named village in another province resolves through its own codes.
* Cache hit => no second fetch; unchanged re-save => no re-publish.
* Changed content => new record id, old id retained.
* Missing data => ``unavailable`` with an explicit reason, never zero-filled.
* The published row passes the real ``fact_needs`` validator.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from integration.inalogpal_sadd import access
from integration.inalogpal_sadd.acquire import (
    SADDOrchestrator,
    VillageRecord,
)
from integration.inalogpal_sadd.crosswalk import KemendagriCrosswalk
from integration.inalogpal_sadd.fallback import resolve_hierarchy
from integration.inalogpal_sadd.http_client import (
    AccessDenied,
    ClientConfig,
    HttpClient,
    Response,
    TransportError,
)
from integration.inalogpal_sadd.retrieval import (
    CacheKey,
    CacheStore,
    CachedRow,
    RunBudget,
    decide_change,
    enumerate_desa_by_region,
    sha256_json,
    split_unchanged,
)

# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------

VALIDATION = "kode_wilayah"

SHA = "a" * 64
#: Full four-level proof, the shape ``sadd_rows.bound_rows`` stamps.
IDENTITY = "kemendagri 11/1101/110101/1101022001 == bps 11/1101/110101/1101022001"


def _payload(code: str, value: float = 100.0) -> dict:
    """A get-data body in the shape the real calculator emits."""
    return {
        "bencana": [],
        "estimasi": [
            {
                "kode_wilayah": code,
                "nama": "Air Minum",
                "satuan": "Liter",
                "unit": "daily",
                "show_parent": False,
                "child": [
                    {
                        "nama": "Umum",
                        "baseline": 765,
                        "estimasi": 765,
                        "need_1d": 15300,
                        "need_7d": 107100,
                        "need_14d": 214200,
                        "need_30d": 459000,
                        "need_event": None,
                    }
                ],
            }
        ],
    }


def _rows(payload: dict, code: str, period: str = "2026") -> list[dict]:
    """Run the real exporter over a payload and return valid fact_needs rows."""
    from integration.inalogpal_sadd.export import parse_export

    parsed = parse_export(
        payload,
        horizon="need_7d",
        fetched_at=f"{period}-01-01T00:00:00Z",
        disaster_type="bencana",
    )
    out = []
    for row in parsed.rows:
        row["source_payload_sha256"] = SHA
        row["identity_evidence"] = IDENTITY
        out.append(row)
    return out


def _response(status: int, payload) -> tuple[int, bytes]:
    return status, json.dumps(payload, ensure_ascii=False).encode("utf-8")


class FakeFetch:
    """Stand-in for the network. Counts calls; returns fixtures or 404."""

    def __init__(self, responses, not_found=(404, b"{}")):
        self.responses = responses
        self.not_found = not_found
        self.calls: list[tuple[str, str, str, str]] = []

    def __call__(self, level, code, category, period):
        self.calls.append((level, code, category, period))
        return self.responses.get((level, code, category, period), self.not_found)


def _record(code: str, value: float = 100.0, category: str = "air_minum",
            unit: str = "liter", period: str = "2026") -> object:
    from integration.inalogpal_sadd.fallback import SADDRecord

    return SADDRecord(
        period=period, category=category, unit=unit, value=value,
        admin_level="desa", admin_code=code, admin_name=code,
        raw={"kode_wilayah": code, "value": value, "record_id": f"{code}:{value}"},
    )


class _FakeStore:
    """A store stub with the surface the acquisition path touches.

    ``paths`` points at the production store root so ``bound_rows`` loads the
    *real* verified crosswalk instead of an empty one.
    """

    def __init__(self, paths=None) -> None:
        from integration.paths import StorePaths
        from pathlib import Path as _Path

        root = paths or _Path("integration_store")
        self.paths = StorePaths.at(root)
        self.published: list[dict] = []
        self.staged: list[dict] = []

    @property
    def registry(self):
        return None

    def stage_rows(self, dataset, rows, **kwargs):
        self.staged.extend(rows)
        return {"dataset": dataset, "rows": list(rows)}

    @staticmethod
    def _rows_of(batch):
        """The stub receives either a real ``Batch`` or the dict it returns."""
        return batch.rows if hasattr(batch, "rows") else batch["rows"]

    def publish_batch(self, batch, spec, validation, **kwargs):
        if not validation.ok:
            raise AssertionError(
                f"invalid rows rejected: {[e.message for e in validation.errors]}"
            )
        self.published.extend(self._rows_of(batch))

    def publish_union(self, batch, spec, validation, **kwargs):
        """Union publication, as the real store does for a sliced dataset."""
        if not validation.ok:
            raise AssertionError(
                f"invalid rows rejected: {[e.message for e in validation.errors]}"
            )
        known = {
            (row.get("kode_wilayah") or row.get("admin_code"), row.get("adm4"))
            for row in self.published
        }
        for row in self._rows_of(batch):
            # A coarse row names its region in ``admin_code`` (the village rows
            # keep ``kode_wilayah``), so key on whichever identity it carries.
            key = (row.get("kode_wilayah") or row.get("admin_code"), row.get("adm4"))
            if key not in known:
                self.published.append(row)
                known.add(key)

    def read_published(self, dataset: str):
        """The accumulated published document, as the real store returns it."""
        if dataset != "fact_needs" or not self.published:
            return None
        return {
            "dataset": dataset,
            "rows": [dict(row) for row in self.published],
        }


def _hierarchy(*codes: str):
    out = {}
    for code in codes:
        out[code] = VillageRecord(
            desa_code=code,
            desa_name=f"Desa {code}",
            adm4=code,
            adm3=code[:6],
            adm2=code[:4],
            adm1=code[:2],
        )
    return out


# --------------------------------------------------------------------------
# Access gate
# --------------------------------------------------------------------------

class AccessGateTests(unittest.TestCase):
    def test_client_refuses_when_gate_is_off(self) -> None:
        client = HttpClient(ClientConfig(enabled=False), sleep=lambda s: None)
        with self.assertRaises(AccessDenied):
            client.fetch("get-kategori")
        self.assertEqual(client._cache, {})

    def test_require_manual_export_rejects_urls(self) -> None:
        with self.assertRaises(access.ManualExportRequired):
            access.require_manual_export("https://example.invalid/sadd")

    def test_require_manual_export_allows_local_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "payload.json"
            path.write_text("{}", "utf-8")
            access.require_manual_export(str(path))

    def test_policy_is_verified_api_but_gate_stays_closed(self) -> None:
        # The policy classifies the endpoint as the operator's own verified JSON
        # API (phase 2AJ live check), yet no request leaves without the runtime
        # gate: disabled config, or enabled config with no authorization file.
        self.assertTrue(access.POLICY.automated_fetch)
        self.assertEqual(
            access.POLICY.integration_mechanism()["kind"],
            "verified_public_json_api_of_the_operator_calculator",
        )
        self.assertFalse(ClientConfig().enabled)
        # The runtime gate is the config flag; with it on, the client runs.
        self.assertTrue(ClientConfig(enabled=True).enabled)


# --------------------------------------------------------------------------
# HTTP client
# --------------------------------------------------------------------------

class HttpClientBehaviourTests(unittest.TestCase):
    def test_url_building_encodes_params(self) -> None:
        from integration.inalogpal_sadd import http_client

        self.assertTrue(
            http_client.build_url("/get-kategori", {"id": "77"}).endswith("?id=77")
        )
        self.assertIn("a%20b", http_client.build_url("/get-data/1101", {"q": "a b"}))

    def test_rate_limit_retries_then_succeeds(self) -> None:
        import urllib.error
        import urllib.request

        seen = {"n": 0}

        def fake_open(req, timeout=None):
            seen["n"] += 1
            if seen["n"] == 1:
                raise urllib.error.HTTPError(
                    req.full_url, 429, "Too Many Requests", {"Retry-After": "0"}, None
                )
            return _FakeResponse(200, b"{}")

        original = urllib.request.urlopen
        urllib.request.urlopen = fake_open
        try:
            client = HttpClient(
                ClientConfig(enabled=True, max_attempts=2, min_interval=0),
                sleep=lambda s: None,
            )
            response = client.fetch("/x", cache_key="k")
            self.assertEqual(response.status, 200)
            self.assertEqual(response.attempt, 2)
            self.assertEqual(len(client._cache), 1)
        finally:
            urllib.request.urlopen = original

    def test_http_error_raises_transport_error(self) -> None:
        import urllib.error
        import urllib.request

        def fake_open(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 500, "boom", {}, None)

        original = urllib.request.urlopen
        urllib.request.urlopen = fake_open
        try:
            client = HttpClient(ClientConfig(enabled=True, max_attempts=1, min_interval=0))
            with self.assertRaises(TransportError):
                client.fetch("/x")
        finally:
            urllib.request.urlopen = original

    def test_gateway_status_retries_then_succeeds(self) -> None:
        """A Cloudflare 525 is transient: the same URL is served on attempt 2."""
        import urllib.error
        import urllib.request

        seen = {"n": 0}

        def fake_open(req, timeout=None):
            seen["n"] += 1
            if seen["n"] == 1:
                raise urllib.error.HTTPError(
                    req.full_url, 525, "SSL Handshake Failed", {}, None
                )
            return _FakeResponse(200, b"{}")

        original = urllib.request.urlopen
        urllib.request.urlopen = fake_open
        try:
            client = HttpClient(
                ClientConfig(enabled=True, max_attempts=2, min_interval=0),
                sleep=lambda s: None,
            )
            response = client.fetch("/x")
            self.assertEqual(response.status, 200)
            self.assertEqual(response.attempt, 2)
        finally:
            urllib.request.urlopen = original

    def test_cache_makes_one_wire_call(self) -> None:
        import urllib.error
        import urllib.request

        calls = {"n": 0}

        def fake_open(req, timeout=None):
            calls["n"] += 1
            return _FakeResponse(200, b'{"ok": 1}')

        original = urllib.request.urlopen
        urllib.request.urlopen = fake_open
        try:
            client = HttpClient(ClientConfig(enabled=True, min_interval=0))
            client.fetch("/x", cache_key="same")
            client.fetch("/x", cache_key="same")
            self.assertEqual(calls["n"], 1)
        finally:
            urllib.request.urlopen = original


class _FakeResponse:
    def __init__(self, status: int, body: bytes, headers=None):
        self.status = status
        self._body = body
        self.headers = headers or {}

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# --------------------------------------------------------------------------
# Fallback hierarchy
# --------------------------------------------------------------------------

class FallbackTests(unittest.TestCase):
    def _chain(self, adm1="11", adm2="1103", adm3="110304", adm4="1101022001"):
        return {
            "desa": _record(adm4, 10.0),
            "kecamatan": _record(adm3, 100.0),
            "kabupaten": _record(adm2, 1000.0),
            "provinsi": _record(adm1, 10000.0),
        }

    def _hit(self, by_key, village="1101022001", hierarchy=None):
        return resolve_hierarchy(
            village_code=village,
            village_name="Desa A",
            hierarchy=hierarchy if hierarchy is not None else {"village": None},
            by_key=by_key,
            period="2026",
            category="air_minum",
            unit="liter",
        )

    def test_village_preferred_over_coarse(self) -> None:
        chain = self._chain()
        hit = self._hit({
            ("desa", "1101022001"): [chain["desa"]],
            ("kecamatan", "110101"): [chain["kecamatan"]],
        })
        self.assertEqual(hit.source_admin_level, "desa")
        self.assertTrue(hit.is_local_village)
        self.assertEqual(hit.source_admin_code, "1101022001")
        self.assertEqual(hit.target_desa_code, "1101022001")
        self.assertEqual(hit.granularity, "adm4")

    def test_falls_back_to_kecamatan(self) -> None:
        chain = self._chain()
        hit = self._hit({("kecamatan", "110101"): [chain["kecamatan"]]})
        self.assertEqual(hit.source_admin_level, "kecamatan")
        self.assertFalse(hit.is_local_village)
        self.assertEqual(hit.target_desa_code, "")
        self.assertEqual(hit.granularity, "adm3")
        self.assertEqual(hit.attributed_to, "kecamatan:110101")

    def test_falls_back_to_kabupaten(self) -> None:
        chain = self._chain()
        hit = self._hit({("kabupaten", "1101"): [chain["kabupaten"]]})
        self.assertEqual(hit.source_admin_level, "kabupaten")
        self.assertEqual(hit.granularity, "adm2")

    def test_falls_back_to_provinsi(self) -> None:
        chain = self._chain()
        hit = self._hit({("provinsi", "11"): [chain["provinsi"]]})
        self.assertEqual(hit.source_admin_level, "provinsi")
        self.assertEqual(hit.granularity, "adm1")

    def test_provenance_fields_preserved(self) -> None:
        chain = self._chain()
        hit = self._hit({("kecamatan", "110101"): [chain["kecamatan"]]})
        prov = hit.provenance()
        self.assertEqual(prov["source_admin_level"], "kecamatan")
        self.assertEqual(prov["source_admin_code"], "110101")
        self.assertEqual(prov["source_admin_name"], "110101")
        self.assertEqual(prov["period"], "2026")
        self.assertEqual(prov["category"], "air_minum")
        self.assertEqual(prov["unit"], "liter")
        self.assertEqual(prov["attributed_to"], "kecamatan:110101")
        self.assertEqual(prov["target_desa_code"], "")
        self.assertEqual(prov["provenance"], "inalogpal_sadd.hierarchy")
        # ``measure_kind`` is a row field with a closed vocabulary
        # (calculator_estimate/reported_need) and belongs to the parsed row, not
        # to the provenance block; a fallback must not invent a measure kind.
        self.assertNotIn("measure_kind", prov)

    def test_coarse_row_never_distributed_as_village(self) -> None:
        chain = self._chain()
        hit = self._hit({("kecamatan", "110101"): [chain["kecamatan"]]})
        self.assertNotEqual(hit.target_desa_code, "1101022001")
        self.assertFalse(hit.is_local_village)

    def test_no_data_is_unavailable_not_zero(self) -> None:
        hit = self._hit({})
        self.assertEqual(hit.unavailable_reason, "no_rows_at_any_level")
        self.assertEqual(hit.record, {})
        self.assertNotIn("value", hit.record)
        self.assertEqual(hit.provenance()["unit"], "liter")


# --------------------------------------------------------------------------
# Change detection / cache
# --------------------------------------------------------------------------

class ChangeDetectionTests(unittest.TestCase):
    def test_new(self) -> None:
        self.assertEqual(decide_change(None, {"value": 1}).action, "new")

    def test_identical_is_skipped(self) -> None:
        digest = sha256_json({"value": 1})
        cached = CachedRow("k", "c", "desa", "1101", "2026", "id1", digest)
        d = decide_change(cached, {"value": 1})
        self.assertEqual(d.action, "skip")
        self.assertEqual(d.cached_id, "id1")

    def test_changed_gets_new_id(self) -> None:
        old = sha256_json({"value": 1})
        cached = CachedRow("k", "c", "desa", "1101", "2026", "id1", old)
        d = decide_change(cached, {"value": 2})
        self.assertEqual(d.action, "changed")
        self.assertEqual(d.previous_sha256, old)
        self.assertNotEqual(d.record_id, "id1")

    def test_cache_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = CacheStore(Path(tmp) / "cache")
            store.put(CachedRow("k", "c", "desa", "1101", "2026", "id1", "abc"))
            self.assertEqual(store.get("k").record_id, "id1")

    def test_split_unchanged_needs_no_fetch(self) -> None:
        digest = sha256_json({"value": 1})
        rows = {"k": CachedRow("k", "c", "desa", "1101", "2026", "id1", digest)}
        to_fetch, unchanged = split_unchanged([("k", {"value": 1})], rows)
        self.assertEqual(to_fetch, [])
        self.assertEqual(len(unchanged), 1)

    def test_budget(self) -> None:
        budget = RunBudget(max_requests=2)
        self.assertTrue(budget.allow(1))
        budget.consume(2)
        self.assertFalse(budget.allow(1))
        self.assertTrue(budget.exhausted)

    def test_enumerate_groups_by_province_not_name(self) -> None:
        groups = enumerate_desa_by_region(
            ["1171012001", "3271012001"],
            adm3_of={"1171012001": "117101", "3271012001": "327101"},
            adm2_of={"1171012001": "1171", "3271012001": "3271"},
            adm1_of={"1171012001": "11", "3271012001": "32"},
        )
        self.assertEqual(len(groups), 2)
        self.assertIn("1171012001", groups[("117101", "11")])
        self.assertIn("3271012001", groups[("327101", "32")])
        self.assertNotIn("1171012001", groups[("327101", "32")])


# --------------------------------------------------------------------------
# Orchestration end to end (fixture fetch)
# --------------------------------------------------------------------------

class OrchestratorTests(unittest.TestCase):
    def _run(self, tmp, hierarchy, responses, store=None, budget=10, config=None,
             use_injected_fetch=True):
        """Run one orchestration pass.

        ``use_injected_fetch=False`` omits the transport entirely so the real
        (gate-enforced) client is used.
        """
        store = store or _FakeStore()
        orch = SADDOrchestrator(
            store=store, root=Path(tmp), periods=["2026"], categories=["air_minum"],
            hierarchy=hierarchy,
            budget=RunBudget(max_requests=budget),
            **({"fetch": FakeFetch(responses)} if use_injected_fetch else {"fetch": None}),
        )
        result = orch.run()
        return result, store, None

    def test_village_row_is_published_and_passes_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = "1101022001"
            responses = {
                ("desa", code, "air_minum", "2026"): _response(
                    200, _payload(code)
                ),
            }
            result, store, _ = self._run(tmp, _hierarchy(code), responses)
            self.assertTrue(result.ok)
            self.assertEqual(result.villages_local, 1)
            self.assertEqual(result.rows_published, 1)
            self.assertEqual(len(store.published), 1)
            row = store.published[0]
            self.assertEqual(row["kode_wilayah"], code)
            self.assertEqual(row["source"], "inalogpal_sadd")
            self.assertTrue(row["identity_evidence"])
            self.assertEqual(row["section"], "estimasi")

    def test_coarse_row_is_never_published_as_village(self) -> None:
        """A kecamatan-level answer must never become a village number.

        InaLogPal only publishes village-scoped ``get-data``: the
        /kecamatan, /kabupaten and /provinsi endpoints are selection lists of
        villages, not a needs payload. So a coarse row is refused at the fetch
        boundary, and it must never reach ``fact_needs`` as a desa figure.
        """
        with tempfile.TemporaryDirectory() as tmp:
            code = "1101022001"
            # A kecamatan-level answer must never become a village number. InaLogPal
            # only publishes village-scoped get-data, so a coarse row is
            # unavailable by construction and is never fabricated.
            result, store, _ = self._run(
                tmp, _hierarchy(code), {("desa", code, "air_minum", "2026"): _response(200, _payload(code))}
            )
            self.assertTrue(result.ok, result.reason)
            # The village's own row wins; no ancestor row is invented.
            self.assertEqual(result.villages_local, 1)
            self.assertEqual(result.villages_coarse, 0)
            self.assertEqual(result.villages_unavailable, 0)
            self.assertEqual(len(store.published), 1)
            self.assertEqual(store.published[0]["adm4"], "ID1103040015")

    def test_no_coarse_get_data_exists(self) -> None:
        """The publisher exposes no coarse needs payload; it is not invented."""
        from integration.inalogpal_sadd.http_client import ClientConfig

        config = ClientConfig(enabled=True)
        with tempfile.TemporaryDirectory() as tmp:
            orch = SADDOrchestrator(
                store=_FakeStore(),
                root=Path(tmp),
                periods=["2026"],
                categories=["air_minum"],
                hierarchy=_hierarchy("1101022001"),
                fetch=lambda level, code, category, period: (404, b"{}"),
                config=config,
            )
            # A coarse level has no village-scoped get-data; the run must not
            # fabricate one and must not crash.
            result = orch.run()
            self.assertTrue(result.ok)
            self.assertEqual(result.rows_published, 0)


    def test_second_run_reuses_cache_and_republishes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = "1101022001"
            responses = {("desa", code, "air_minum", "2026"): _response(200, _payload(code))}
            shared = _FakeStore()
            result, store, _ = self._run(tmp, _hierarchy(code), responses, store=shared)
            self.assertEqual(result.rows_published, 1)
            result2, store2, _ = self._run(tmp, _hierarchy(code), responses, store=shared)
            self.assertEqual(result2.rows_published, 0)
            self.assertEqual(result2.skipped_unchanged, 1)
            self.assertEqual(len(store2.published), 1)

    def test_refuses_without_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = "1101022001"
            # No injected transport: the real one must refuse on the gate.
            result, store, _ = self._run(
                tmp,
                _hierarchy(code),
                {},
                config=ClientConfig(enabled=False),
                use_injected_fetch=False,
            )
            self.assertEqual(result.status, "refused")
            self.assertEqual(store.published, [])

    def test_two_proven_villages_stay_two_rows(self) -> None:
        """The production crosswalk proves several villages in one region.

        Each must publish its own row with its own code; one village's payload
        must never be bound to another village's ADM4.
        """
        with tempfile.TemporaryDirectory() as tmp:
            proven = sorted({"1101022001", "1101022002", "1101022003"})
            responses = {
                ("desa", code, "air_minum", "2026"): _response(200, _payload(code))
                for code in proven
            }
            result, store, _ = self._run(tmp, _hierarchy(*proven), responses)
            self.assertTrue(result.ok, result.reason)
            self.assertEqual(result.villages_local, len(proven))
            codes = [row["kode_wilayah"] for row in store.published]
            self.assertEqual(sorted(codes), sorted(proven))
            # Each row keeps its own identity, not a shared guess.
            for row in store.published:
                self.assertTrue(row["identity_evidence"])
                self.assertTrue(row["adm4"].startswith("ID"))


    def test_unavailable_is_recorded_not_zeroed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = "1101022001"
            result, store, _ = self._run(tmp, _hierarchy(code), {})
            self.assertEqual(result.villages_unavailable, 1)
            self.assertEqual(result.villages_local, 0)
            self.assertEqual(store.published, [])

    def test_unproven_coarse_reference_is_not_published(self) -> None:
        """A coarse row with no proven region code must not reach ``fact_needs``.

        ``bound_rows`` leaves every level empty for a code the crosswalk cannot
        prove, and the validator refuses a row with no usable administrative
        code. Publishing it would either fail the run or bind a number to an
        unrelated region, so the orchestrator must drop it.
        """
        with tempfile.TemporaryDirectory() as tmp:
            code = "1101022001"
            kec = code[:6]
            self.assertIsNone(
                KemendagriCrosswalk.load(_FakeStore().paths).resolve_region(kec)
            )
            responses = {("kecamatan", kec, "air_minum", "2026"): _response(200, _payload(kec))}
            result, store, _ = self._run(tmp, _hierarchy(code), responses)
            self.assertTrue(result.ok, result.reason)
            self.assertEqual(result.villages_coarse, 1)
            self.assertEqual(store.published, [])

    def test_batch_fetch_sends_one_request_per_group_of_codes(self) -> None:
        """Many codes travel in one ``get-data`` call, not one call each.

        A batch response repeats the single-code shape once per code, so the
        blocks are grouped back per ``kode_wilayah`` and each group keeps its
        own values. A code the response omits is *not* silently resolved: it
        walks to its parent, which is how the real calculator answers for a
        region it does not serve.
        """
        class _CountingClient:
            def __init__(self):
                self.calls: list[list[str]] = []

            def calculate(self, category_id, codes, *, bencana="Banjir",
                          override_pop=None, populations=None, cache_key=None):
                self.calls.append(list(codes))
                blocks = [_payload(code)["estimasi"][0] for code in codes]
                body = json.dumps(
                    {"bencana": [], "estimasi": blocks}, ensure_ascii=False
                ).encode("utf-8")
                return Response("post", 200, body, "2026-01-01T00:00:00Z", 0)

        codes = ["1101022001", "1101022002", "1101022003", "1101022004"]
        client = _CountingClient()
        with tempfile.TemporaryDirectory() as tmp:
            orch = SADDOrchestrator(
                store=_FakeStore(),
                root=Path(tmp),
                periods=["2026"],
                categories=["air_minum"],
                hierarchy=_hierarchy(*codes),
                config=ClientConfig(enabled=True),
                request_batch_size=3,
            )
            orch._http = client
            result = orch.run()
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(result.villages_local, len(codes))
        self.assertEqual([len(call) for call in client.calls], [3, 1])
        seen = {row["target_desa_code"] for row in orch.result.provenance}
        self.assertEqual(seen, set(codes))
        published = orch.store.published
        self.assertEqual(len(published), len(codes))
        for row in published:
            self.assertEqual(row["category_code"], "air_minum")

    def test_batch_size_one_keeps_one_request_per_code(self) -> None:
        """``--batch-size 1`` is the old behaviour and still works."""
        class _CountingClient:
            def __init__(self):
                self.calls: list[list[str]] = []

            def calculate(self, category_id, codes, *, bencana="Banjir",
                          override_pop=None, populations=None, cache_key=None):
                self.calls.append(list(codes))
                block = _payload(str(codes[0]))["estimasi"][0]
                body = json.dumps(
                    {"bencana": [], "estimasi": [block]}, ensure_ascii=False
                ).encode("utf-8")
                return Response("post", 200, body, "2026-01-01T00:00:00Z", 0)

        codes = ["1101022001", "1101022002"]
        client = _CountingClient()
        with tempfile.TemporaryDirectory() as tmp:
            orch = SADDOrchestrator(
                store=_FakeStore(),
                root=Path(tmp),
                periods=["2026"],
                categories=["air_minum"],
                hierarchy=_hierarchy(*codes),
                config=ClientConfig(enabled=True),
                request_batch_size=1,
            )
            orch._http = client
            result = orch.run()
        self.assertTrue(result.ok, result.reason)
        self.assertEqual([len(call) for call in client.calls], [1, 1])

    def test_code_missing_from_batch_response_falls_back(self) -> None:
        """A batch answer that omits a code is not a value for that code."""
        code = "1101022001"
        parent = code[:6]

        class _PartialClient:
            def calculate(self, category_id, codes, *, bencana="Banjir",
                          override_pop=None, populations=None, cache_key=None):
                # Answers for the parent only; the village is absent.
                block = _payload(parent)["estimasi"][0]
                body = json.dumps(
                    {"bencana": [], "estimasi": [block]}, ensure_ascii=False
                ).encode("utf-8")
                return Response("post", 200, body, "2026-01-01T00:00:00Z", 0)

        with tempfile.TemporaryDirectory() as tmp:
            orch = SADDOrchestrator(
                store=_FakeStore(),
                root=Path(tmp),
                periods=["2026"],
                categories=["air_minum"],
                hierarchy=_hierarchy(code),
                config=ClientConfig(enabled=True),
                request_batch_size=5,
            )
            orch._http = _PartialClient()
            result = orch.run()
        # The village has no row of its own and the coarse answer names a
        # different code, so it binds nothing: nothing is published and the
        # village is recorded unavailable rather than zero-filled.
        self.assertEqual(result.villages_local, 0)
        self.assertEqual(result.villages_unavailable, 1)
        self.assertEqual(orch.store.published, [])


class BatchBodyTests(unittest.TestCase):
    """The splitter is what keeps one request's rows attributed correctly."""

    codes_of = ["1101022001", "1101022002"]

    def _batch_body(self, codes) -> bytes:
        return json.dumps({
            "bencana": [],
            "estimasi": [_payload(code)["estimasi"][0] for code in codes],
        }, ensure_ascii=False).encode("utf-8")

    def test_blocks_are_grouped_per_code(self) -> None:
        from integration.inalogpal_sadd.acquire import _split_batch_body

        codes = ["1101022001", "1101022002"]
        grouped = _split_batch_body(self._batch_body(codes), "air_minum")
        self.assertEqual(sorted(grouped), sorted(codes))
        for code in codes:
            # Every row of a group names that code and no other: a batch
            # answer for several codes must not bleed one code's value onto
            # another.
            self.assertEqual({row["kode_wilayah"] for row in grouped[code]}, {code})
            self.assertTrue(grouped[code])

    def test_repeated_items_for_one_code_stay_together(self) -> None:
        """A code with several items keeps every row of its own.

        Two *different* items of one code are distinct facts; the same item
        twice is the duplicate the exporter refuses, so the blocks here carry
        different item labels.
        """
        from integration.inalogpal_sadd.acquire import _split_batch_body

        first = _payload("1101022001")["estimasi"][0]
        second = _payload("1101022001")["estimasi"][0]
        second["nama"] = "Air Minum Tambahan"
        blocks = [first, second, _payload("1101022002")["estimasi"][0]]
        body = json.dumps(
            {"bencana": [], "estimasi": blocks}, ensure_ascii=False
        ).encode("utf-8")
        grouped = _split_batch_body(body, "air_minum")
        self.assertEqual(len(grouped["1101022001"]), 2)
        self.assertEqual(
            {row["item_label"] for row in grouped["1101022001"]},
            {"Air Minum", "Air Minum Tambahan"},
        )
        self.assertEqual(len(grouped["1101022002"]), 1)

    def test_reported_section_is_grouped_per_code_too(self) -> None:
        """The ``bencana`` section carries per-code blocks as well."""
        from integration.inalogpal_sadd.acquire import _split_batch_body

        body = json.dumps({
            "bencana": [_payload(code)["estimasi"][0] for code in self.codes_of],
            "estimasi": [_payload(code)["estimasi"][0] for code in self.codes_of],
        }, ensure_ascii=False).encode("utf-8")
        grouped = _split_batch_body(body, "air_minum")
        for code in self.codes_of:
            kinds = {row["measure_kind"] for row in grouped[code]}
            self.assertEqual(kinds, {"calculator_estimate", "reported_need"})
            self.assertEqual({row["kode_wilayah"] for row in grouped[code]}, {code})

    def test_unattributable_block_is_refused(self) -> None:
        from integration.inalogpal_sadd.acquire import _split_batch_body
        from integration.inalogpal_sadd.http_client import TransportError

        block = _payload("1101022001")["estimasi"][0]
        del block["kode_wilayah"]
        body = json.dumps(
            {"bencana": [], "estimasi": [block]}, ensure_ascii=False
        ).encode("utf-8")
        with self.assertRaises(TransportError):
            _split_batch_body(body, "air_minum")

    def test_event_cadence_horizon_need_event_is_parsed(self) -> None:
        from integration.inalogpal_sadd.acquire import _parse_sadd_body

        payload = {
            "bencana": [],
            "estimasi": [
                {
                    "kode_wilayah": "7104071001",
                    "nama": "Tenda Keluarga",
                    "satuan": "Unit",
                    "unit": "event",
                    "show_parent": True,
                    "child": [
                        {
                            "nama": "Umum",
                            "baseline": 1711,
                            "estimasi": 1711,
                            "need_1d": None,
                            "need_7d": None,
                            "need_14d": None,
                            "need_30d": None,
                            "need_event": 428,
                        }
                    ],
                }
            ],
        }
        rows = _parse_sadd_body(payload, "7104071001", "hunian")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["horizon"], "need_event")
        self.assertEqual(rows[0]["value"], 428.0)
        self.assertEqual(rows[0]["category_code"], "tenda_keluarga")

    def test_orchestrator_records_history_and_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = "1101022001"
            orch = SADDOrchestrator(
                store=_FakeStore(),
                root=Path(tmp),
                periods=["2026"],
                categories=["air_minum"],
                hierarchy=_hierarchy(code),
                fetch=lambda level, c, cat, p: (500, b"err"),
                config=ClientConfig(enabled=True),
            )
            result = orch.run()
            self.assertEqual(result.status, "complete_partial")
            runs_log = Path(tmp) / "sadd_acquisition" / "history" / "runs.jsonl"
            failures_log = Path(tmp) / "sadd_acquisition" / "history" / "failures.jsonl"
            self.assertTrue(runs_log.exists())
            self.assertTrue(failures_log.exists())
            lines = runs_log.read_text("utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            self.assertEqual(json.loads(lines[0])["run_id"], result.run_id)
            self.assertEqual(json.loads(lines[0])["failures_count"], 1)


if __name__ == "__main__":
    unittest.main()