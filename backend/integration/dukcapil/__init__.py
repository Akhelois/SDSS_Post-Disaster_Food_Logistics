"""Isolated Dukcapil household (KK) adapter (Phase 2b C6).

KK is a household registration count, never a population. Nothing here converts
KK to people, fills a missing KK with a WorldPop figure, or merges KK into
``fact_population``. Every row that leaves this package is a ``fact_households``
row carrying its own period, unit ``kk``, source ``dukcapil``, and a recorded
join status.

Two publishers are supported because neither covers the whole country:

``jabar_csv``
    Open Data Jawa Barat (``galura.jabarprov.go.id``) CSV, 5,957 desa in 27
    kabupaten for 2020 / 2022 / 2023. ``bps_kode_desa_kelurahan`` is already a
    10-digit BPS village code, so it joins to ``ADM4_PCODE`` directly.

``demak_xls``
    A Dukcapil *Demak* Excel (SpreadsheetML 2003) report: one kabupaten, one
    period, printed per kecamatan. Its per-desa "Kode" is only the last 4 digits
    **and does not follow BPS ordering** (Mranggen section lists Banyumeneng as
    ``2001`` where BPS has ``3321010001``), so the code cannot be joined by
    position. Rows are kept as unmatched with the original code preserved, and
    no village-name matching is attempted.

Modules
-------
``columns``  shared vocabulary
``jabar``    Jawa Barat CSV loader
``demak``    Demak SpreadsheetML loader
"""

__all__ = ["columns", "jabar", "demak"]
__version__ = "2b.0"
