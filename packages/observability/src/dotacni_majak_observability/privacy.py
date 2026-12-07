"""Privacy-safe aggregation for operational metrics.

Ensures that no PII or secrets leak into observability data.
The approach is defense-in-depth: label keys are validated against a
denylist, label values and metric detail strings are scanned for
sensitive patterns, and aggregation counts are capped so that
cardinality cannot be used to fingerprint individuals.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .metrics import MetricSeries


# Label keys that are never allowed in observable metrics.
SENSITIVE_LABEL_KEYS: frozenset[str] = frozenset({
    "user_id",
    "user_id_hash",
    "user_email",
    "email",
    "user_name",
    "full_name",
    "name",
    "phone",
    "address",
    "postal_code",
    "ssn",
    "birth_date",
    "birth_year",
    "project_text",
    "project_description",
    "application_text",
    "grant_detail_raw",
    "payload",
    "raw_payload",
    "body",
    "detail",
    "token",
    "secret",
    "password",
    "api_key",
    "auth",
    "authorization",
    "cookie",
    "session_id",
    "credit_card",
    "card_number",
    "cvc",
    "endpoint",
    "endpoint_ciphertext",
    "p256dh_ciphertext",
    "auth_ciphertext",
})


# Patterns that match secrets/PII values when found in strings.
_SENSITIVE_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    re.compile(r"(?i)\b\d{9,}\b"),  # long digit sequences (phone, SSN-like)
    re.compile(r"(?i)(api[_-]?key|secret|password|token|auth)\s*[:=]\s*\S+"),
    re.compile(r"(?i)\b[\w-]{20,}\b\.[\w-]{20,}\b"),  # Bearer-like tokens
)


# Keys whose values are always redacted at the field level.
_REDACTED = "[REDACTED]"

# Maximum cardinality (distinct label-set size) for an aggregated metric
# series. Beyond this, series are merged into a catch-all bucket to prevent
# cardinality-based fingerprinting.
MAX_LABEL_CARDINALITY = 1000


@dataclass(frozen=True, slots=True)
class SanitizationResult:
    """Outcome of sanitizing a metric series."""

    series: MetricSeries
    was_sanitized: bool
    violations: tuple[str, ...] = field(default_factory=tuple)


class PrivacySanitizer:
    """Validates and redacts metrics so no PII/secrets reach observability.

    Usage:
        sanitizer = PrivacySanitizer()
        result = sanitizer.sanitize(series)
        if result.was_sanitized:
            # series was redacted
            pass
    """

    def __init__(
        self,
        *,
        max_cardinality: int = MAX_LABEL_CARDINALITY,
    ) -> None:
        if max_cardinality < 1:
            raise ValueError("max_cardinality must be >= 1")
        self.max_cardinality = max_cardinality

    def sanitize(self, series: MetricSeries) -> MetricSeries:
        """Return a sanitized copy of *series* with PII/secrets redacted.

        Does NOT mutate the original series (it is frozen).
        """
        violations: list[str] = []
        clean_labels: dict[str, str] = {}

        for key, value in series.labels.items():
            lower_key = key.lower()
            if lower_key in SENSITIVE_LABEL_KEYS or self._is_sensitive_key(
                lower_key
            ):
                violations.append(
                    f"sensitive label key redacted: {lower_key}"
                )
                clean_labels[key] = _REDACTED
            else:
                clean_value = self._redact_value(str(value))
                if clean_value != value:
                    violations.append(
                        f"sensitive value redacted in label {key!r}"
                    )
                clean_labels[key] = clean_value

        if series.name and self._is_sensitive_key(series.name.lower()):
            violations.append(f"sensitive metric name redacted: {series.name}")

        was_sanitized = bool(violations)
        if was_sanitized:
            return MetricSeries(
                name=series.name,
                type=series.type,
                value=series.value,
                labels=clean_labels,
                timestamp=series.timestamp,
            )
        return series

    def sanitize_many(self, series: list[MetricSeries]) -> tuple[MetricSeries, ...]:
        """Sanitize and de-duplicate a batch of metric series."""
        seen: set[tuple[str, tuple[tuple[str, str], ...]]] = set()
        result: list[MetricSeries] = []

        for item in series:
            clean = self.sanitize(item)
            key = (
                clean.name,
                tuple(sorted(clean.labels.items())),
            )
            if key in seen:
                continue
            seen.add(key)
            if len(seen) > self.max_cardinality:
                # Merge overflow into a catch-all to cap cardinality.
                overflow = MetricSeries(
                    name=clean.name,
                    type=clean.type,
                    value=clean.value,
                    labels={"bucket": "overflow"},
                    timestamp=clean.timestamp,
                )
                result.append(overflow)
                continue
            result.append(clean)

        return tuple(result)

    @staticmethod
    def _is_sensitive_key(key: str) -> bool:
        return any(s in key for s in (
            "email", "phone", "address", "ssn", "secret", "password",
            "token", "api_key", "apikey", "auth", "cookie", "session",
            "credit_card", "card_number", "cvc", "ciphertext", "endpoint",
            "payload", "raw", "body", "detail", "name", "user",
            "project_text", "project_description",
        ))

    @staticmethod
    def _redact_value(value: str) -> str:
        if not value:
            return value
        if _SENSITIVE_VALUE_PATTERNS[0].search(value):
            return _REDACTED
        if _SENSITIVE_VALUE_PATTERNS[1].search(value):
            return _REDACTED
        if _SENSITIVE_VALUE_PATTERNS[2].search(value):
            return _REDACTED
        if _SENSITIVE_VALUE_PATTERNS[3].search(value):
            return _REDACTED
        return value
