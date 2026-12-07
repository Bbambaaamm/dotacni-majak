from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Protocol
from urllib.parse import urlsplit

from dotacni_majak_source_sdk import DiscoveryItem, NativeRecord

from .local_publish import SearchableGrant, slugify, stable_id


CANONICAL_STATUSES = frozenset({
    "DRAFT",
    "ANNOUNCED",
    "PLANNED",
    "OPEN",
    "PAUSED",
    "CLOSED",
    "CANCELLED",
    "ARCHIVED",
})

EU_STATUS_MAP = {
    "31094501": "PLANNED",
    "31094502": "OPEN",
    "31094503": "CLOSED",
}

_HTML_RE = re.compile(r"<[^>]+>")


class GrantNormalizer(Protocol):
    def normalize(
        self,
        item: DiscoveryItem,
        record: NativeRecord,
        captured_at: datetime,
    ) -> SearchableGrant: ...


def source_document_links(record: NativeRecord, allowed_hosts: Iterable[str]) -> tuple[tuple[str, str], ...]:
    """Document references observed on an official page, without fetching their contents."""
    hosts = set(allowed_hosts)
    seen: set[str] = set()
    links: list[tuple[str, str]] = []
    for artifact in record.artifacts:
        url = str(artifact.url)
        parsed = urlsplit(url)
        title = (artifact.title or "").strip()
        if (not title or len(title) > 400 or len(url) > 2048 or url in seen
                or parsed.scheme != "https" or parsed.hostname not in hosts
                or parsed.username is not None or parsed.password is not None):
            continue
        links.append((title, url))
        seen.add(url)
        if len(links) == 30:
            break
    return tuple(links)


def record_content_hash(record: NativeRecord) -> str:
    for snapshot_id in record.snapshot_ids:
        candidate = snapshot_id.rsplit(":", 1)[-1].lower()
        if len(candidate) == 64 and all(ch in "0123456789abcdef" for ch in candidate):
            return candidate
    payload = record.model_dump_json().encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def canonical_status(value: str | None, *, mapping: dict[str, str] | None = None) -> str:
    native = (value or "").strip().upper()
    if mapping and native in mapping:
        return mapping[native]
    return native if native in CANONICAL_STATUSES else "DRAFT"


def stable_programme_identity(namespace: str, name: str, fallback: str) -> tuple[str, str]:
    cleaned = " ".join((name or "").split()) or fallback
    digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:16]
    return stable_id("programme", namespace, digest), cleaned


def _plain_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    without_tags = _HTML_RE.sub(" ", html.unescape(value))
    return " ".join(without_tags.split())


def _first(value: object) -> object:
    if isinstance(value, list):
        return value[0] if value else None
    return value


@dataclass(frozen=True, slots=True)
class NsaGrantNormalizer:
    def normalize(
        self,
        item: DiscoveryItem,
        record: NativeRecord,
        captured_at: datetime,
    ) -> SearchableGrant:
        listing_url = str(item.metadata.get("listing_url") or "")
        if "dotace-investicni-parasport" in listing_url:
            programme_id, programme_name = "programme:nsa:parasport", "NSA — Parasport"
        elif "dotace-neinvesticni-parasport" in listing_url:
            programme_id, programme_name = (
                "programme:nsa:parasport-noninvestment",
                "NSA — Neinvestiční parasport",
            )
        elif "dotace-investicni" in listing_url:
            programme_id, programme_name = "programme:nsa:investment", "NSA — Investiční výzvy"
        else:
            programme_id, programme_name = "programme:nsa:noninvestment", "NSA — Neinvestiční výzvy"

        external_id = record.external_id
        content_hash = record_content_hash(record)
        grant_call_id = stable_id("grant", "nsa", external_id.replace("/", "-"))
        version_id = stable_id(grant_call_id, "sha", content_hash[:24])
        description = str(record.raw_fields.get("descriptionText") or "").strip()
        call_type = str(record.raw_fields.get("callType") or "").strip()

        return SearchableGrant(
            source_id="source:nsa",
            source_code="NSA",
            source_name="Národní sportovní agentura",
            source_base_url="https://nsa.gov.cz/",
            adapter_key="nsa-cz",
            retrieval_mode="HTML",
            source_external_id=external_id,
            source_url=str(record.detail_url),
            content_hash=content_hash,
            provider_id="provider:nsa",
            provider_name="Národní sportovní agentura",
            provider_type="NATIONAL",
            programme_id=programme_id,
            programme_name=programme_name,
            funding_origin="CZ_NATIONAL",
            grant_call_id=grant_call_id,
            grant_version_id=version_id,
            canonical_slug=slugify(f"nsa-{external_id}"),
            title=(record.native_title or item.title_hint or external_id).strip(),
            summary=description[:4000],
            status=canonical_status(record.native_status),
            verification_status="PARTIALLY_VERIFIED",
            captured_at=captured_at.isoformat(),
            raw_snapshot_id=(
                record.snapshot_ids[-1] if record.snapshot_ids else None
            ),
            currency_code="CZK",
            published_at=record.raw_fields.get("announcedAt") or (record.published_at.isoformat() if record.published_at else None),
            submission_open_at=record.raw_fields.get("submissionOpenAt"),
            submission_close_at=record.raw_fields.get("submissionCloseAt"),
            supported_activities=description,
            eligible_costs="",
            keywords=" ".join(
                part for part in (call_type, external_id, "Národní sportovní agentura") if part
            ),
        )


@dataclass(frozen=True, slots=True)
class DotaceEuGrantNormalizer:
    def programme_identity(
        self,
        item: DiscoveryItem,
        record: NativeRecord,
    ) -> tuple[str, str]:
        programme_name = (
            " ".join(str(record.raw_fields.get("programme") or "").split())
            or "DotaceEU — program neuveden"
        )
        period = slugify(
            str(record.raw_fields.get("programmingPeriod") or "period-unspecified")
        )
        match = re.search(r"/(\d{2,3})-[^/]+/", str(item.detail_url))
        programme_code = match.group(1) if match else "catalogue"
        return (
            stable_id("programme", "dotaceeu", period, programme_code),
            programme_name,
        )

    def normalize(
        self,
        item: DiscoveryItem,
        record: NativeRecord,
        captured_at: datetime,
    ) -> SearchableGrant:
        programme_id, programme_name = self.programme_identity(item, record)
        content_hash = record_content_hash(record)
        external_id = record.external_id
        grant_call_id = stable_id("grant", "dotaceeu", external_id)
        version_id = stable_id(grant_call_id, "sha", content_hash[:24])

        call_type = str(record.raw_fields.get("callType") or "").strip()
        priority = str(record.raw_fields.get("priorityAxis") or "").strip()
        applicants = str(record.raw_fields.get("eligibleApplicantsText") or "").strip()
        period = str(record.raw_fields.get("programmingPeriod") or "").strip()
        call_code = str(record.raw_fields.get("callCode") or "").strip()

        summary = " · ".join(
            part
            for part in (
                f"Program: {programme_name}" if programme_name else "",
                f"Priorita: {priority}" if priority else "",
                f"Typ výzvy: {call_type}" if call_type else "",
                f"Oprávnění žadatelé: {applicants}" if applicants else "",
            )
            if part
        )
        searchable_context = " ".join(
            part
            for part in (
                record.native_title or "",
                programme_name,
                priority,
                call_type,
                applicants,
            )
            if part
        )

        return SearchableGrant(
            source_id="source:dotaceeu",
            source_code="DOTACEEU",
            source_name="DotaceEU.cz",
            source_base_url="https://www.dotaceeu.cz/",
            adapter_key="dotaceeu-cz",
            retrieval_mode="HTML",
            source_external_id=external_id,
            source_url=str(record.detail_url),
            content_hash=content_hash,
            provider_id="provider:dotaceeu:unspecified",
            provider_name="Poskytovatel neuveden v agregovaném záznamu",
            provider_type="NATIONAL",
            programme_id=programme_id,
            programme_name=programme_name,
            funding_origin="EU_SHARED",
            grant_call_id=grant_call_id,
            grant_version_id=version_id,
            canonical_slug=slugify(f"dotaceeu-{external_id}"),
            title=(record.native_title or external_id).strip(),
            summary=summary[:4000],
            status=canonical_status(record.native_status),
            verification_status="PARTIALLY_VERIFIED",
            captured_at=captured_at.isoformat(),
            raw_snapshot_id=(
                record.snapshot_ids[-1] if record.snapshot_ids else None
            ),
            currency_code="CZK",
            submission_open_at=record.raw_fields.get("submissionOpenAt"),
            submission_close_at=record.raw_fields.get("submissionCloseAt"),
            supported_activities=searchable_context,
            eligible_costs="",
            applicant_types_text=applicants or None,
            keywords=" ".join(
                part for part in (call_code, call_type, period, programme_name) if part
            ),
        )


@dataclass(frozen=True, slots=True)
class PlzenskyGrantNormalizer:
    def programme_identity(self, record: NativeRecord) -> tuple[str, str]:
        return stable_programme_identity(
            "plzensky",
            str(record.raw_fields.get("programme") or "").strip(),
            "Plzeňský kraj — krajské dotační tituly",
        )

    def normalize(
        self,
        item: DiscoveryItem,
        record: NativeRecord,
        captured_at: datetime,
    ) -> SearchableGrant:
        programme_id, programme_name = self.programme_identity(record)
        content_hash = record_content_hash(record)
        external_id = record.external_id
        grant_call_id = stable_id("grant", "plzensky", external_id)
        version_id = stable_id(grant_call_id, "sha", content_hash[:24])

        raw = record.raw_fields
        purpose = _plain_text(raw.get("supportedActivitiesText"))
        reason = _plain_text(raw.get("supportReasonText"))
        applicants = _plain_text(raw.get("eligibleApplicantsText"))
        total_allocation = raw.get("totalAllocationMinor")
        max_grant = raw.get("grantAmountMaxMinor")

        finance_parts: list[str] = []
        if isinstance(total_allocation, int):
            finance_parts.append(
                f"Předpokládaný celkový objem: {_format_minor(total_allocation)}"
            )
        if isinstance(max_grant, int):
            finance_parts.append(
                f"Maximální požadovaná částka: {_format_minor(max_grant)}"
            )
        finance = "; ".join(finance_parts)

        summary = " ".join(
            part for part in (purpose or reason, applicants, finance) if part
        )
        supported_activities = " ".join(part for part in (purpose, reason, applicants) if part)
        keywords = " ".join(
            part
            for part in (
                external_id,
                programme_name,
                "Plzeňský kraj",
                "eDotace",
                "krajské dotační tituly",
            )
            if part
        )

        return SearchableGrant(
            source_id="source:plzensky",
            source_code="PLK",
            source_name="Plzeňský kraj — eDotace",
            source_base_url="https://dotace.plzensky-kraj.cz/",
            adapter_key="plzensky-edotace",
            retrieval_mode="HTML",
            source_external_id=external_id,
            source_url=str(record.detail_url),
            content_hash=content_hash,
            provider_id="provider:plzensky",
            provider_name="Plzeňský kraj",
            provider_type="REGIONAL",
            programme_id=programme_id,
            programme_name=programme_name,
            funding_origin="CZ_REGION",
            grant_call_id=grant_call_id,
            grant_version_id=version_id,
            canonical_slug=slugify(f"plzensky-{external_id}"),
            title=(record.native_title or item.title_hint or external_id).strip(),
            summary=summary[:4000],
            status=canonical_status(record.native_status),
            verification_status="PARTIALLY_VERIFIED",
            captured_at=captured_at.isoformat(),
            currency_code="CZK",
            submission_open_at=raw.get("submissionOpenAt"),
            submission_close_at=raw.get("submissionCloseAt"),
            supported_activities=supported_activities[:12000],
            eligible_costs=finance,
            keywords=keywords,
        )


def _format_minor(value: int) -> str:
    return f"{value // 100:,}".replace(",", " ") + " Kč"


@dataclass(frozen=True, slots=True)
class EuFundingGrantNormalizer:
    def normalize(
        self,
        item: DiscoveryItem,
        record: NativeRecord,
        captured_at: datetime,
    ) -> SearchableGrant:
        meta = record.raw_fields.get("metadata")
        metadata = meta if isinstance(meta, dict) else {}

        framework = _first(metadata.get("frameworkProgramme"))
        framework_key = str(
            framework or item.metadata.get("framework_programme") or ""
        ).strip()
        framework_name = str(
            _first(metadata.get("frameworkProgrammeName"))
            or framework_key
            or "EU Funding & Tenders"
        ).strip()
        stable_framework_key = (
            framework_key
            if re.fullmatch(r"[A-Za-z0-9_.:-]{2,64}", framework_key)
            else "catalogue"
        )
        programme_id = stable_id("programme", "eu-ft", stable_framework_key)
        programme_name = framework_name or "EU Funding & Tenders"

        content_hash = record_content_hash(record)
        external_id = record.external_id
        grant_call_id = stable_id("grant", "eu-ft", external_id)
        version_id = stable_id(grant_call_id, "sha", content_hash[:24])

        summary = _plain_text(record.raw_fields.get("summary"))
        if not summary:
            summary = (record.native_title or item.title_hint or external_id).strip()

        conditions = _plain_text(_first(metadata.get("topicConditions")))
        support_info = _plain_text(_first(metadata.get("supportInfo")))
        description = _plain_text(_first(metadata.get("descriptionByte")))
        supported = " ".join(part for part in (summary, conditions, support_info, description) if part)

        start = record.raw_fields.get("submissionOpenAt") or _first(metadata.get("startDate"))
        deadline = record.raw_fields.get("submissionCloseAt") or _first(metadata.get("deadlineDate"))
        call_title = _first(metadata.get("callTitle"))
        topic_type = _first(metadata.get("type"))

        return SearchableGrant(
            source_id="source:eu-ft",
            source_code="EU_FT",
            source_name="EU Funding & Tenders Portal",
            source_base_url="https://ec.europa.eu/info/funding-tenders/opportunities/portal/",
            adapter_key="eu-funding-tenders",
            retrieval_mode="API",
            source_external_id=external_id,
            source_url=str(record.detail_url),
            content_hash=content_hash,
            provider_id="provider:ec",
            provider_name="European Commission",
            provider_type="EU",
            programme_id=programme_id,
            programme_name=programme_name,
            funding_origin="EU_DIRECT",
            grant_call_id=grant_call_id,
            grant_version_id=version_id,
            canonical_slug=slugify(f"eu-ft-{external_id}"),
            title=(record.native_title or item.title_hint or external_id).strip(),
            summary=summary[:4000],
            status=canonical_status(record.native_status, mapping=EU_STATUS_MAP),
            verification_status="PARTIALLY_VERIFIED",
            captured_at=captured_at.isoformat(),
            raw_snapshot_id=(
                record.snapshot_ids[-1] if record.snapshot_ids else None
            ),
            currency_code="EUR",
            submission_open_at=str(start) if start else None,
            submission_close_at=str(deadline) if deadline else None,
            supported_activities=supported[:12000],
            eligible_costs="",
            keywords=" ".join(
                str(part)
                for part in (
                    external_id,
                    call_title,
                    topic_type,
                    framework_name,
                    record.raw_fields.get("reference"),
                )
                if part
            ),
        )


NORMALIZERS: dict[str, GrantNormalizer] = {
    "NSA": NsaGrantNormalizer(),
    "DOTACEEU": DotaceEuGrantNormalizer(),
    "PLK": PlzenskyGrantNormalizer(),
    "EU_FT": EuFundingGrantNormalizer(),
}


def normalizer_for(source_code: str) -> GrantNormalizer:
    try:
        return NORMALIZERS[source_code]
    except KeyError as exc:
        raise KeyError(f"no grant normalizer registered for source {source_code!r}") from exc
