"""Fixtures for the Phase 2a integration tests.

Everything is synthetic and lives in a temporary directory: no test reads or
writes project data, starts the application, imports a model, or touches the
network. Administrative codes are shaped like real ones (``ID`` + kode
wilayah) but the registry is built in memory from :data:`DESA`.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from integration.inalogpal_sadd.crosswalk import KemendagriCrosswalk, Link  # noqa: E402
from integration.paths import StorePaths  # noqa: E402
from integration.registry import DesaRecord, DesaRegistry  # noqa: E402
from integration.store import IntegrationStore  # noqa: E402

# Eight desa in three kecamatan of two kabupaten of one province, all real
# ``batas_desa`` records. ``ID1101022001`` is Desa Kahat (Kec. Teupah Tengah,
# Simeulue), the BPS village whose code *collides* with Kemendagri
# ``1101022001`` (Fajar Harapan, Kluet Utara, Aceh Selatan); the four
# ``ID110304*`` villages are what the Kemendagri codes actually name.
DESA = [
    DesaRecord("ID1101022001", "ID1101022", "ID1101", "ID11", "ID", "Kahat", "Teupah Tengah", "Simeulue", "Aceh"),
    DesaRecord("ID1101022002", "ID1101022", "ID1101", "ID11", "ID", "Busung Indah", "Teupah Tengah", "Simeulue", "Aceh"),
    DesaRecord("ID1101023001", "ID1101030", "ID1101", "ID11", "ID", "Dihit", "Simeulue Tengah", "Simeulue", "Aceh"),
    DesaRecord("ID1101023002", "ID1101030", "ID1101", "ID11", "ID", "Lauke", "Simeulue Tengah", "Simeulue", "Aceh"),
    DesaRecord("ID1103040015", "ID1103040", "ID1103", "ID11", "ID", "Fajar Harapan", "Kluet Utara", "Aceh Selatan", "Aceh"),
    DesaRecord("ID1103040013", "ID1103040", "ID1103", "ID11", "ID", "Krueng Batee", "Kluet Utara", "Aceh Selatan", "Aceh"),
    DesaRecord("ID1103040014", "ID1103040", "ID1103", "ID11", "ID", "Pasi Kuala Asahan", "Kluet Utara", "Aceh Selatan", "Aceh"),
    DesaRecord("ID1103040011", "ID1103040", "ID1103", "ID11", "ID", "Gunong Pulo", "Kluet Utara", "Aceh Selatan", "Aceh"),
]

#: The four Kemendagri codes the fixture crosswalk proves, and the BPS village
#: each one is. The numbers are the same but the places are not: that is the
#: whole point of the crosswalk.
def _link(kode: str, adm4: str, desa: str) -> Link:
    evidence = (
        f"kemendagri {desa.upper()}/KLUET UTARA/ACEH SELATAN/ACEH "
        f"== bps {desa.upper()}/KLUET UTARA/ACEH SELATAN/ACEH"
    )
    return Link(kode, adm4, desa, "Kluet Utara", "Aceh Selatan", "Aceh", evidence)

CROSSWALK_LINKS = [
    _link("1101022001", "ID1103040015", "Fajar Harapan"),
    _link("1101022002", "ID1103040013", "Krueng Batee"),
    _link("1101022003", "ID1103040014", "Pasi Kuala Asahan"),
    _link("1101022004", "ID1103040011", "Gunong Pulo"),
]

#: A code inside the covered kecamatan (1101022) that the crosswalk records as a
#: proven *gap*: it must quarantine, never be bound by name or by ``"ID"+code``.
KEMENDAGRI_GAP = "1101022015"  # RUAK, no exact BPS village in Kluet Utara

#: Proven Kemendagri codes, in file order, for a payload writer.
KEMENDAGRI_A = "1101022001"  # -> ID1103040015 Fajar Harapan
KEMENDAGRI_B = "1101022002"  # -> ID1103040013 Krueng Batee


def fixture_crosswalk(*links: Link) -> KemendagriCrosswalk:
    """A crosswalk over the fixture villages, with a deliberate gap recorded."""
    table = KemendagriCrosswalk(
        links or CROSSWALK_LINKS,
        gaps=[
            {
                "kode_wilayah": "1101022015",
                "nama_wilayah": "RUAK",
                "kecamatan": "KLUET UTARA",
                "reason": "no BPS village in the parent kecamatan is named exactly 'RUAK'",
            }
        ],
    )
    return table


def household_rows(value: int = 1000) -> list[dict]:
    return [
        {
            "adm4": "ID1101022001",
            "period": "2024",
            "semester": "S2",
            "value": value,
            "source": "dukcapil",
            "unit": "kk",
        },
        {
            "adm4": "1101022002",  # bare 10-digit form must normalize
            "period": "2024",
            "semester": "S2",
            "value": value + 17,
            "source": "dukcapil",
            "unit": "kk",
        },
    ]


PROVENANCE = {
    "dataset_version": "DUKCAPIL-2024-S2",
    "importer": "test-suite",
    "unit": "kk",
    "source_url": "file://fixture",
}


class StoreCase(unittest.TestCase):
    """Base case with a throwaway store root and an in-memory registry."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="p2a-test-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.paths = StorePaths.at(self.root / "store").ensure()
        self.registry = DesaRegistry(DESA)
        # The Kemendagri -> BPS links the SADD path refuses to guess. Written
        # where the real cache lives, so the production loader reads it.
        self.crosswalk = fixture_crosswalk()
        self.crosswalk.save(self.paths)
        self.store = IntegrationStore(self.paths, registry=self.registry)

    def import_households(self, rows=None, provenance=None):
        batch = self.store.stage_rows(
            "fact_households",
            rows if rows is not None else household_rows(),
            source="dukcapil",
            provenance=provenance if provenance is not None else dict(PROVENANCE),
        )
        from integration.sources import get_spec

        spec = get_spec("fact_households")
        result = self.store.validate_batch(batch, spec)
        run = self.store.publish_batch(batch, spec, result)
        return batch, result, run
