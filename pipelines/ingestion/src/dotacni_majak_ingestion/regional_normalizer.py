"""Deterministic normalizer for the regional connector suite.

The regional adapters intentionally keep their native source fields.  This
module maps those fields into the one shared grant model without guessing at
missing values: absent dates, finance, applicants or summaries stay absent and
are shown to the user as UNKNOWN.

Every regional record is PARTIALLY_VERIFIED: the source snapshot is the
evidence, but nobody has checked the extracted fields against the official
application form.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from urllib.parse import urlsplit

from dotacni_majak_source_sdk import DiscoveryItem, NativeRecord

from .local_publish import SearchableGrant, slugify, stable_id
from .normalization import (
    CANONICAL_STATUSES,
    record_content_hash,
    source_document_links,
)

_HTML_RE = re.compile(r"<[^>]+>")
_URL_RE = re.compile(r"^https?://", re.I)


def _raw_snapshot_id(snapshot_ids: list[str], content_hash: str) -> str | None:
    return next(
        (
            snapshot_id
            for snapshot_id in snapshot_ids
            if snapshot_id.rsplit(":", 1)[-1].lower() == content_hash
        ),
        None,
    )


def _plain_text(value: object) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float, Decimal)):
        return str(value)
    if not isinstance(value, str):
        if isinstance(value, (list, tuple, set)):
            return " · ".join(_plain_text(item) for item in value if _plain_text(item))
        return ""
    without_tags = _HTML_RE.sub(" ", html.unescape(value))
    return " ".join(without_tags.split())


def _first_text(raw: dict[str, Any], fields: tuple[str, ...]) -> str:
    for field in fields:
        value = _plain_text(raw.get(field))
        if value:
            return value
    return ""


def _minor(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(round(value))
    if isinstance(value, str):
        cleaned = value.strip().replace("\u00a0", "").replace(" ", "")
        if not cleaned:
            return None
        try:
            return int(Decimal(cleaned))
        except InvalidOperation:
            return None
    return None


def _money_kcz(minor: int | None) -> str | None:
    if minor is None:
        return None
    amount = (Decimal(int(minor)) / Decimal(100)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    return f"{int(amount):,}".replace(",", " ")


def _status(record: NativeRecord) -> str:
    native = str(record.native_status or "").strip().upper()
    if native in CANONICAL_STATUSES:
        return native
    # A missing/unmapped status is not a draft and not a guess that the call
    # is open.  ANNOUNCED means the source published a call without a mapped
    # lifecycle state.
    return "ANNOUNCED"


@dataclass(frozen=True, slots=True)
class RegionalMapping:
    source_id: str
    source_code: str
    source_name: str
    source_base_url: str
    adapter_key: str
    provider_id: str
    provider_name: str
    region_code: str
    region_name: str
    summary_fields: tuple[str, ...]
    supported_activities_fields: tuple[str, ...] = ()
    applicant_fields: tuple[str, ...] = ()
    allocation_fields: tuple[str, ...] = ()
    min_fields: tuple[str, ...] = ()
    max_fields: tuple[str, ...] = ()
    cofinancing_bps_fields: tuple[str, ...] = ()
    cofinancing_text_fields: tuple[str, ...] = ()
    programme_name_fields: tuple[str, ...] = ()
    default_programme_name: str = ""
    document_url_fields: tuple[str, ...] = ()
    document_title_fields: tuple[str, ...] = ()
    document_default_title: str = "Oficiální dokument zdroje"


@dataclass(frozen=True, slots=True)
class RegionalNormalizer:
    mapping: RegionalMapping
    allowed_hosts: tuple[str, ...] = ()

    def normalize(
        self,
        item: DiscoveryItem,
        record: NativeRecord,
        captured_at: datetime,
    ) -> SearchableGrant:
        if record.source_code != self.mapping.source_code:
            raise ValueError(
                f"record source {record.source_code!r} does not match "
                f"{self.mapping.source_code!r}"
            )
        if str(record.detail_url) != str(item.detail_url):
            raise ValueError("record detail URL differs from discovery item")

        raw = record.raw_fields
        content_hash = record_content_hash(record)
        grant_call_id = stable_id("grant", self.mapping.source_code.lower(), record.external_id)
        grant_version_id = stable_id(
            grant_call_id, "sha", content_hash[:24]
        )
        title = str(
            record.native_title
            or item.title_hint
            or _first_text(raw, ("title", "nativeTitle"))
            or record.external_id
        )

        summary_parts: list[str] = []
        for field in self.mapping.summary_fields:
            value = _plain_text(raw.get(field))
            if value and value not in summary_parts:
                summary_parts.append(value)
        summary = " · ".join(summary_parts)[:4000]

        supported_activities = _first_text(
            raw, self.mapping.supported_activities_fields
        ) or summary

        applicants = _first_text(raw, self.mapping.applicant_fields) or None

        finance: list[str] = []
        min_minor = _minor(
            next(
                (
                    raw.get(field)
                    for field in self.mapping.min_fields
                    if _minor(raw.get(field)) is not None
                ),
                None,
            )
        )
        max_minor = _minor(
            next(
                (
                    raw.get(field)
                    for field in self.mapping.max_fields
                    if _minor(raw.get(field)) is not None
                ),
                None,
            )
        )
        allocation_minor = _minor(
            next(
                (
                    raw.get(field)
                    for field in self.mapping.allocation_fields
                    if _minor(raw.get(field)) is not None
                ),
                None,
            )
        )
        if min_minor is not None or max_minor is not None:
            finance.append(
                "Dotace: "
                f"{_money_kcz(min_minor) or 'neznám'}–{_money_kcz(max_minor) or 'neznám'} Kč"
            )
        if allocation_minor is not None:
            finance.append(
                f"Celková alokace: {_money_kcz(allocation_minor) or 'neznám'} Kč"
            )
        cofinancing_bps = _minor(
            next(
                (
                    raw.get(field)
                    for field in self.mapping.cofinancing_bps_fields
                    if _minor(raw.get(field)) is not None
                ),
                None,
            )
        )
        cofinancing_text = _first_text(
            raw, self.mapping.cofinancing_text_fields
        )
        if cofinancing_bps is not None:
            finance.append(f"Spoluúčast: {cofinancing_bps / 100:g} %")
        elif cofinancing_text:
            finance.append(cofinancing_text)
        eligible_costs = " · ".join(finance)[:4000]

        programme_name = (
            _first_text(raw, self.mapping.programme_name_fields)
            or self.mapping.default_programme_name
            or self.mapping.provider_name
        )
        programme_id = stable_id(
            "programme", self.mapping.source_code.lower(), record.external_id
        )

        document_links = list(
            source_document_links(record, self.allowed_hosts)
        )
        seen_links = {url for _, url in document_links}
        for index, url_field in enumerate(self.mapping.document_url_fields):
            title_field = (
                self.mapping.document_title_fields[index]
                if index < len(self.mapping.document_title_fields)
                else ""
            )
            url = _plain_text(raw.get(url_field))
            if not _URL_RE.match(url) or url in seen_links:
                continue
            document_title = _plain_text(raw.get(title_field)) or self.mapping.document_default_title
            document_links.append((document_title, url))
            seen_links.add(url)
        document_links = tuple(document_links[:30])

        keywords = " ".join(
            part
            for part in (
                record.external_id,
                title,
                self.mapping.region_code,
                self.mapping.region_name,
                self.mapping.provider_name,
                programme_name,
                summary[:500],
                str(record.detail_url),
            )
            if part
        )[:4000]

        return SearchableGrant(
            source_id=self.mapping.source_id,
            source_code=self.mapping.source_code,
            source_name=self.mapping.source_name,
            source_base_url=self.mapping.source_base_url,
            adapter_key=self.mapping.adapter_key,
            source_external_id=record.external_id,
            source_url=str(record.detail_url),
            content_hash=content_hash,
            provider_id=self.mapping.provider_id,
            provider_name=self.mapping.provider_name,
            provider_type="REGIONAL",
            programme_id=programme_id,
            programme_name=programme_name,
            funding_origin="CZ_REGION",
            grant_call_id=grant_call_id,
            grant_version_id=grant_version_id,
            canonical_slug=slugify(f"{self.mapping.source_code.lower()}-{record.external_id}"),
            title=title[:500],
            summary=summary,
            status=_status(record),
            verification_status="PARTIALLY_VERIFIED",
            captured_at=captured_at.isoformat(),
            published_at=record.published_at.isoformat() if record.published_at else None,
            submission_open_at=_plain_text(raw.get("submissionOpenAt")) or None,
            submission_close_at=_plain_text(raw.get("submissionCloseAt")) or None,
            supported_activities=supported_activities[:4000],
            eligible_costs=eligible_costs,
            keywords=keywords,
            applicant_types_text=applicants[:2000] if applicants else None,
            document_links=document_links,
            raw_snapshot_id=_raw_snapshot_id(record.snapshot_ids, content_hash),
        )