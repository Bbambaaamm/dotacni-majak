from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from .models import ApplicantResolution, ResolutionStatus

logger = logging.getLogger("dotacni_majak.applicant.ares.cache")


@dataclass(frozen=True, slots=True)
class CachePolicy:
    """Konfigurace TTL keše ARES resolveru.

    Výchozí hodnoty jsou navrženy tak, aby veřejná data z ARES byla
    kešována bez nutnosti opakovaných sítí, při zachování rozumné freshness
    a bez rizika, že přechodná chyba se stal trvalou odpovědí.
    """

    resolved_ttl_seconds: int = 24 * 3600      # 24 hodin
    not_found_ttl_seconds: int = 60 * 60       # 1 hodina
    unavailable_ttl_seconds: int = 0           # přechodné chyby se nekešují


@dataclass(frozen=True, slots=True)
class ResolverMetrics:
    cache_hits: int = 0
    cache_misses: int = 0
    stale_evictions: int = 0
    network_errors: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "stale_evictions": self.stale_evictions,
            "network_errors": self.network_errors,
        }


class AresResolverCache:
    """Prostorová (in-memory) keš pro AresResolver s TTL a metrikami.

    Zero-cost-first: keš je čistě in-memory, nezávislá na externích službách,
    a lze ji vypnout (cache=None) pro testy nebo speciální scénáře.
    Provenance (observed_at, source_reference) se při kešování nezmění —
    zachová se skutečný čas pozorování z ARES, nikoliv čas osídlení keše.
    """

    def __init__(
        self,
        *,
        policy: CachePolicy | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.policy = CachePolicy() if policy is None else policy
        self._store: dict[str, tuple[ApplicantResolution, datetime]] = {}
        self._hits = 0
        self._misses = 0
        self._stale = 0
        self._errors = 0
        self._now = now or (lambda: datetime.now(timezone.utc))

    async def resolve_or_fetch(
        self,
        ico: str,
        fetch: Callable[[str], Awaitable[ApplicantResolution]],
    ) -> ApplicantResolution:
        entry = self._store.get(ico)
        if entry is not None:
            resolution, cached_at = entry
            ttl = self._ttl_for(resolution.status)
            now = self._now()
            if ttl > 0 and (now - cached_at).total_seconds() > ttl:
                del self._store[ico]
                self._stale += 1
                logger.debug(
                    "ARES cache stale evicted ico=%s age_seconds=%.0f ttl=%d",
                    ico,
                    (now - cached_at).total_seconds(),
                    ttl,
                )
            else:
                self._hits += 1
                logger.debug("ARES cache hit ico=%s", ico)
                return resolution

        self._misses += 1
        resolution = await fetch(ico)

        ttl = self._ttl_for(resolution.status)
        if ttl > 0:
            self._store[ico] = (resolution, self._now())

        if resolution.status == ResolutionStatus.UNAVAILABLE:
            self._errors += 1

        return resolution

    def _ttl_for(self, status: ResolutionStatus) -> int:
        if status == ResolutionStatus.RESOLVED:
            return self.policy.resolved_ttl_seconds
        if status == ResolutionStatus.NOT_FOUND:
            return self.policy.not_found_ttl_seconds
        if status == ResolutionStatus.UNAVAILABLE:
            return self.policy.unavailable_ttl_seconds
        return 0

    @property
    def metrics(self) -> ResolverMetrics:
        return ResolverMetrics(
            cache_hits=self._hits,
            cache_misses=self._misses,
            stale_evictions=self._stale,
            network_errors=self._errors,
        )

    def clear(self) -> None:
        self._store.clear()
        self._hits = 0
        self._misses = 0
        self._stale = 0
        self._errors = 0
