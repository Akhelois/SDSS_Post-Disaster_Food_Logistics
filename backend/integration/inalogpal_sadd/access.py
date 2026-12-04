"""Access policy for the InaLogPal SADD calculator.

What is actually verified (2026-12-03), not assumed:

* The calculator's JSON API base is ``/api-sadd/api`` (resolved from the page
  bundle ``scratch/c1.js``: ``const cs="/api-sadd/api"``) and is live:
  ``GET /api-sadd/api/get-kategori`` returns the 8 categories,
  ``/provinsi`` the 38 provinces, and
  ``POST /api-sadd/api/get-data/{categoryId}`` runs the calculation.
* ``POST /api-sadd/api/get-data/{categoryId}`` accepts a **list** of ADM codes
  in one call (``jumlah_penduduk``) and returns per-code rows under
  ``estimasi`` / ``bencana``. It serves villages *and* their coarser parents
  (``ID1103040015``, ``ID1103040``, ``ID1103``) and is idempotent (same body
  -> same response bytes).
* ``robots.txt``: ``User-agent: *`` has ``Allow: /`` (blank ``Disallow:``) and
  only names specific crawler bots with ``Disallow: /``. This client's User-Agent
  is not one of the named bots, and ``Content-Signal: search=yes,
  ai-train=no, use=reference`` means: do not train on it, only use/reference it.
  Retrieval for this thesis is reference use of the operator's own calculator,
  not AI training and not search indexing.

So automated retrieval through the operator's own calculator session is
permitted **only** with an explicit operator opt-in: the ``SADD_ACCESS_ENABLED=1``
environment gate *and* a written authorization file (see ``cron.py``). The named
AI-training bots remain blocked (we never identify as one). There is no
authentication challenge, CAPTCHA or CSRF bypass involved — the app calls these
endpoints with the same plain request a browser makes.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The page the adapter is scoped against.
PUBLISHER = "InaLogPal / SADD (Kementerian Sosial RI)"
PAGE_URL = "https://inalogpal.bnpb.go.id/sadd/"
#: Verified JSON API base of the calculator (see :mod:`http_client`).
API_BASE = "/api-sadd/api"
EVIDENCE_FILE = "backend/scratch/phase2b_audit/sadd_robots.txt"

#: Named AI-crawler user agents the publisher disallows. The client must never
#: present one of these; it uses :data:`APP_USER_AGENT` instead.
AI_CRAWER_AGENTS = (
    "ClaudeBot",
    "Claude-Web",
    "anthropic-ai",
    "GPTBot",
    "Google-Extended",
    "CCBot",
    "Bytespider",
    "Diffbot",
    "Applebot-Extended",
    "meta-externalagent",
    "GoogleOther",
    "Baiduspider",
    "PetalBot",
    "cohere-ai",
    "MistralAI-Training",
    "Amazonbot",
    "omgili",
    "AwarioSmartBot",
    "AwarioRssBot",
    "Google-CloudVertexBot",
    "QualifiedBot",
    "Cotoyogi",
    "ICC-Crawler",
    "atlassian-bot",
    "FishBot",
    "BorderxBot",
    "NavuBot",
    "SemrushBot-SWA",
    "WARDBot",
    "magpie-crawler",
    "KimiBot",
    "CitibotSiteCrawler",
)

#: User-Agent the app uses (and this adapter reuses). Not a named bot.
APP_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SDSS-Thesis/1.0"


class ManualExportRequired(RuntimeError):
    """Raised when a caller asks this adapter to fetch without operator consent."""


@dataclass(frozen=True)
class AccessPolicy:
    """The access classification for the verified JSON API.

    ``automated_fetch`` is ``True`` because the endpoint is the app's own
    verified HTTP API (not a hidden/internal route), reachable by the same plain
    request the page makes, with no auth bypass. It is still **off by default**
    and gated in code by ``SADD_ACCESS_ENABLED`` *and* a written operator
    authorization file before any network call is made.
    """

    automated_fetch: bool = True
    reason: str = (
        "verified calculator JSON API at /api-sadd/api; the page's own "
        "POST /get-data/{categoryId} accepts a multi-code selection and returns "
        "per-code SADD rows. robots.txt 'User-agent: *' allows; named "
        "AI-training crawlers are not used; Content-Signal ai-train=no / "
        "use=reference is respected (reference use only). Requires operator "
        "opt-in (SADD_ACCESS_ENABLED=1) plus a written authorization file."
    )
    evidence: str = EVIDENCE_FILE
    acceptable_sources: tuple[str, ...] = (
        "verified calculator JSON API (https://inalogpal.bnpb.go.id/api-sadd/api/...)",
        "browser session export saved as JSON (get-data response body)",
    )

    def refuse_fetch(self, url: str = "") -> "ManualExportRequired":
        target = f" for {url}" if url else ""
        return ManualExportRequired(
            f"SADD automated fetch refused{target}: {self.reason}"
        )

    def integration_mechanism(self) -> dict[str, str]:
        """The verified access classification, as data."""
        return {
            "kind": "verified_public_json_api_of_the_operator_calculator",
            "page_url": PAGE_URL,
            "api_base": API_BASE,
            "verified_endpoints": [
                "GET /api-sadd/api/get-kategori",
                "GET /api-sadd/api/provinsi",
                "GET /api-sadd/api/child-items",
                "POST /api-sadd/api/get-data/{categoryId}",
            ],
            "multi_code_selection": True,
            "cookie_session": "optional; server issues a session cookie",
            "authentication_bypass": "none",
            "named_ai_crawlers_blocked": list(AI_CRAWER_AGENTS),
            "content_signal": "search=yes,ai-train=no,use=reference",
            "automated_retrieval_authorized": "yes, with operator opt-in + authorization",
            "documented_api": "the calculator's own JSON API (from its bundle)",
            "operator_export": "manual JSON/Excel save (fallback path)",
        }


POLICY = AccessPolicy()

def enabled_from_env() -> bool:
    """Whether the operator's ``SADD_ACCESS_ENABLED=1`` opt-in is present.

    The one place the environment gate is read, so the enumerator and the
    acquisition path cannot disagree about whether the network is permitted.
    """
    import os

    return os.environ.get("SADD_ACCESS_ENABLED") == "1"


def check_user_agent(user_agent: str) -> None:
    """Refuse to present a named disallowed crawler identity."""
    lowered = (user_agent or "").lower()
    for bot in AI_CRAWER_AGENTS:
        if bot.lower() in lowered:
            raise ManualExportRequired(
                f"refusing to identify as disallowed crawler {bot!r}"
            )


def require_manual_export(path_like: object) -> None:
    """Guard used by ingest callers: the input must be a local file, not a URL."""
    text = str(path_like)
    if "://" in text:
        raise POLICY.refuse_fetch(text)
