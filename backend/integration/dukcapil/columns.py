"""Shared vocabulary for the Dukcapil KK adapters."""

from __future__ import annotations

SOURCE = "dukcapil"
UNIT = "kk"

STATUS_MATCHED = "matched"
STATUS_UNMATCHED = "unmatched"
STATUS_AMBIGUOUS = "ambiguous"

JABAR_PUBLISHER = "Open Data Jawa Barat (Diskominfo Jabar) / Dukcapil"
JABAR_URL = (
    "https://galura.jabarprov.go.id/api/bigdata/disdukcapil_2/"
    "od_15919_jumlah_kepala_keluarga_berdasarkan_desakelurahan_v3?download=csv"
)
JABAR_RESOURCE_ID = "5900fbb3-662f-44ce-a501-cc7393dffdd6"
JABAR_LICENSE = "Open Data Jawa Barat terms (galura.jabarprov.go.id)"
JABAR_PERIOD_SEMESTER = "NA"  # the file publishes a year, not a semester

DEMAK_PUBLISHER = "Dukcapil Kabupaten Demak"
DEMAK_SEMESTER = "NA"  # the workbook carries no semester label


def adm4_of_10digit(code: str) -> str:
    """``'1101022001'`` -> ``'ID1101022001'``; never pads a short code."""
    text = "".join(ch for ch in str(code).strip() if ch.isdigit())
    if len(text) != 10:
        return ""
    return "ID" + text
