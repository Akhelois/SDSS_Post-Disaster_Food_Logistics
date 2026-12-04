"""Phase 2a data-integration foundation.

Additive layer only. Nothing here writes to ``backend/output/`` or
``backend/model/``, calls a model, starts training, or performs a network
request. See ``docs/PHASE2A_IMPLEMENTATION_REPORT.md``.

Public entry points:

* :mod:`integration.paths`      - side-store layout + Asia/Jakarta clock
* :mod:`integration.registry`   - read-only desa index from ``batas_desa``
* :mod:`integration.validation` - record-level validators/normalizers
* :mod:`integration.sources`    - dataset specs + source registry
* :mod:`integration.store`      - staging, atomic publish, backup/restore
* :mod:`integration.audit`      - ``sync_run`` JSONL audit log, duplicate guard
* :mod:`integration.scheduler`  - disabled-by-default schedule skeleton
* :mod:`integration.inspect`    - read-only inventory of existing storage
"""

__all__ = [
    "paths",
    "registry",
    "validation",
    "sources",
    "store",
    "audit",
    "scheduler",
    "inspect",
]

__version__ = "2a.0"
