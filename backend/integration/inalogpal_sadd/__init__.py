"""Isolated InaLogPal SADD adapter (Phase 2b C5).

SADD (``satudata.inalogpal.go.id`` / SADD estimator) publishes *calculator
estimates*: an operator enters an affected-population baseline per village and
the service multiplies it by a per-category formula and a horizon. Nothing here
is observed aid, warehouse stock, or measured consumption, so every row this
package emits carries ``measure_kind = "calculator_estimate"`` and every value
is traceable to the exact JSON response it was computed from.

Access is **operator opt-in only**. The publisher's ``robots.txt`` allows ``*``
but names AI-training crawlers it disallows, and carries ``Content-Signal:
ai-train=no, use=reference``; this package therefore never presents a named
crawler identity and never bypasses a challenge. Network I/O happens only when
``SADD_ACCESS_ENABLED=1`` and a written authorization file are both present
(``cron.py``); :mod:`export` still reads a file the operator saved themselves.

Modules
-------
``access``             access policy, env gate, ``ManualExportRequired``
``http_client``        gated, throttled, retrying transport for the JSON API
``region_enumerator``  dynamic provinsi -> kabupaten -> kecamatan -> desa walk
``acquire``            resolve, fallback, stage and publish one period
``retrieval``          on-disk cache, checkpoint, change detection
``cron``               incremental scheduled entry point (dry-run by default)
``export``             saved response -> ``fact_needs`` rows
"""

__all__ = [
    "access",
    "acquire",
    "cron",
    "export",
    "http_client",
    "region_enumerator",
    "retrieval",
]
__version__ = "2aj.0"
