from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from .local_publish import SearchableGrant, slugify, stable_id
from .normalization import GrantNormalizer, canonical_status, record_content_hash

_HTML_RE = re.compile(r"<[^>]+>")


def _plain_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    without_tags = _HTML_RE.sub(" ", html.unescape(value))
    return " ".join(without_tags.split())


def _money_kcz(minor: int | None) -> str | None:
    if minor is None:
        return None
    amount = (Decimal(int(minor)) / Decimal(100)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    return f"{int(amount):,}".replace(",", " ")


def _raw_snapshot_id(snapshot_ids: list[str], content_hash: str) -> str | None:
    return next(
        (
            snapshot_id
            for snapshot_id in snapshot_ids
            if snapshot_id.rsplit(":", 1)[-1].lower() == content_hash
        ),
        None,
    )


def _kkh_content_hash(record) -> str:
    """Use the record-specific detail snapshot, not the shared documents snapshot.

    KHK returns one documents collection for the whole programme, so the last
    snapshot can be identical for different grants.  The detail snapshot is the
    record-specific evidence and must drive version/content identity.
    """
    snapshots = record.snapshot_ids
    for index in (1, 0, 2):
        if index < len(snapshots):
            candidate = snapshots[index].rsplit(":", 1)[-1].lower()
            if (
                len(candidate) == 64
                and all(ch in "0123456789abcdef" for ch in candidate)
            ):
                return candidate
    return record_content_hash(record)


@dataclass(frozen=True, slots=True)
class KhkGrantNormalizer:
    """Normalize the verified KHK public API record into the shared grant model."""

    def normalize(
        self,
        item,
        record,
        captured_at: datetime,
    ) -> SearchableGrant:
        raw = record.raw_fields
        external_id = record.external_id
        content_hash = _kkh_content_hash(record)
        grant_call_id = stable_id("grant", "khk", external_id.replace("/", "-"))
        version_id = stable_id(grant_call_id, "sha", content_hash[:24])

        title = str(record.native_title or item.title_hint or external_id)
        description = _plain_text(raw.get("description") or "")
        purpose = _plain_text(raw.get("purposeText") or "")
        applicants = _plain_text(raw.get("eligibleApplicantsText") or "")
        program_code = str(raw.get("programCode") or item.metadata.get("programCode") or "")
        group_name = str(raw.get("groupName") or "").strip()
        region_name = str(raw.get("regionName") or "Královéhradecký kraj").strip()
        open_at = raw.get("submissionOpenAt")
        close_at = raw.get("submissionCloseAt")
        status = str(
            raw.get("normalizedStatus")
            or canonical_status(item.metadata.get("normalizedStatusHint"))
        )

        min_minor = raw.get("grantAmountMinMinor")
        max_minor = raw.get("grantAmountMaxMinor")
        allocation_minor = raw.get("allocationMinor")
        support_rate_bps = raw.get("supportRateMaxBps")

        finance: list[str] = []
        if min_minor is not None or max_minor is not None:
            finance.append(
                "Dotace: "
                f"{_money_kcz(min_minor) or 'neznám'}–{_money_kcz(max_minor) or 'neznám'} Kč"
            )
        if allocation_minor is not None:
            finance.append(f"Celková alokace: {_money_kcz(allocation_minor) or 'neznám'} Kč")
        if support_rate_bps is not None:
            finance.append(f"Maximální podpora: {support_rate_bps / 100:.0f} %")
        eligible_costs = " · ".join(finance)

        summary_parts = [description, purpose, applicants, eligible_costs]
        if raw.get("documentCoverage"):
            summary_parts.append("Dokumenty: jen metadata (stažení neověřeno).")
        summary = " · ".join(part for part in summary_parts if part)

        documents = raw.get("documents") or []
        document_links = tuple(
            (
                str(item.detail_url),
                f"Dokument {doc.get('id', '?')}: {doc.get('title', '')}",
            )
            for doc in documents
            if isinstance(doc, dict)
        )

        keywords = " ".join(
            part
            for part in (
                external_id,
                program_code,
                title,
                region_name,
                "eDotace",
                "krajské dotační tituly",
                purpose,
            )
            if part
        )

        return SearchableGrant(
            source_id="source:khk",
            source_code="KHK",
            source_name="Královéhradecký kraj",
            source_base_url="https://dotace.khk.cz/",
            adapter_key="khk-cz",
            retrieval_mode="API",
            source_external_id=external_id,
            source_url=str(item.detail_url),
            content_hash=content_hash,
            provider_id="provider:khk",
            provider_name="Královéhradecký kraj",
            provider_type="REGIONAL",
            programme_id=stable_id("programme", "khk", program_code or external_id),
            programme_name=group_name or f"KHK — {program_code or 'program'}",
            funding_origin="CZ_REGION",
            grant_call_id=grant_call_id,
            grant_version_id=version_id,
            canonical_slug=slugify(f"khk-{external_id}"),
            title=title,
            summary=summary[:4000],
            status=status,
            verification_status="PARTIALLY_VERIFIED",
            captured_at=captured_at.isoformat(),
            raw_snapshot_id=_raw_snapshot_id(record.snapshot_ids, content_hash),
            published_at=None,
            submission_open_at=open_at,
            submission_close_at=close_at,
            supported_activities=purpose,
            eligible_costs=eligible_costs,
            keywords=keywords[:4000],
            applicant_types_text=applicants,
            document_links=document_links,
        )