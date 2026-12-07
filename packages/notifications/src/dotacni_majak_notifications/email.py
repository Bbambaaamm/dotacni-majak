from __future__ import annotations

import hashlib
from dataclasses import dataclass
from html import escape
from typing import Protocol, TYPE_CHECKING

if TYPE_CHECKING:
    from .service import Notification


@dataclass(frozen=True, slots=True)
class EmailEnvelope:
    """A complete email message ready for delivery.

    The recipient address is NOT persisted in the notification store; it is
    supplied at dispatch time to keep PII out of logs and the notifications table.
    """

    recipient: str
    subject: str
    body_text: str
    body_html: str
    headers: dict[str, str]


@dataclass(frozen=True, slots=True)
class EmailDeliveryResult:
    """Result of an email delivery attempt."""

    delivered: bool
    provider_message_id: str | None = None
    error_code: str | None = None
    bounced: bool = False


class EmailProvider(Protocol):
    """Optional email delivery interface.

    Implementations must be optional (no hard dependency). When the provider is
    ``None``, the ``NotificationDispatcher`` marks email notifications as
    ``FAILED`` with ``EMAIL_NOT_AVAILABLE`` rather than raising.
    """

    def send(self, envelope: EmailEnvelope) -> EmailDeliveryResult: ...


class LocalEmailSink:
    """In-process email provider that records deliveries in memory.

    No external dependency, no network calls. Suitable for local development,
    tests, and as a graceful fallback when no real email provider is configured.
    Emails are never transmitted over the network; they are captured for
    inspection.

    This satisfies the “no paid dependency” requirement: the system works
    end-to-end with this sink and no third-party email service is ever
    required to run tests or local development.
    """

    def __init__(
        self,
        *,
        deliver: bool = True,
        error_code: str | None = None,
        bounced: bool = False,
    ) -> None:
        self._deliver = deliver
        self._error_code = error_code
        self._bounced = bounced
        self.deliveries: list[EmailEnvelope] = []

    def send(self, envelope: EmailEnvelope) -> EmailDeliveryResult:
        self.deliveries.append(envelope)
        return EmailDeliveryResult(
            delivered=self._deliver,
            provider_message_id=(
                f"local-{len(self.deliveries)}" if self._deliver else None
            ),
            error_code=self._error_code,
            bounced=self._bounced,
        )


class BounceHandler(Protocol):
    """Called when an email bounces to update delivery suppression state."""

    def is_bounced(self, recipient: str) -> bool: ...
    def on_bounce(
        self, recipient: str, error_code: str | None
    ) -> None: ...


class InMemoryBounceRegistry:
    """Tracks bounced email addresses to suppress retry spam.

    Once an address bounces, subsequent dispatch attempts for the same address
    are short-circuited with ``EMAIL_BOUNCED`` instead of retrying.
    """

    def __init__(self) -> None:
        self.bounced: set[str] = set()
        self.counts: dict[str, int] = {}

    def is_bounced(self, recipient: str) -> bool:
        return recipient in self.bounced

    def on_bounce(
        self, recipient: str, error_code: str | None = None
    ) -> None:
        self.bounced.add(recipient)
        self.counts[recipient] = self.counts.get(recipient, 0) + 1


class UnsubscribeStrategy(Protocol):
    """Generates unsubscribe tokens and ``List-Unsubscribe`` headers."""

    def token(self, user_id: str) -> str: ...
    def unsubscribe_url(self, user_id: str) -> str: ...
    def headers(self, user_id: str) -> dict[str, str]: ...


class DefaultUnsubscribeStrategy:
    """Builds ``List-Unsubscribe`` headers from a base URL.

    The unsubscribe token is a deterministic, opaque hash of the ``user_id``
    (not the notification ID) so a compromised token cannot be used to infer
    or correlate specific notifications — preserving privacy.
    """

    def __init__(self, base_url: str) -> None:
        self._base_url = base_url.rstrip("/")

    def token(self, user_id: str) -> str:
        digest = hashlib.sha256(user_id.encode("utf-8")).hexdigest()
        return digest[:32]

    def unsubscribe_url(self, user_id: str) -> str:
        token = self.token(user_id)
        return f"{self._base_url}/unsubscribe?token={token}&channel=email"

    def headers(self, user_id: str) -> dict[str, str]:
        url = self.unsubscribe_url(user_id)
        return {
            "List-Unsubscribe": f"<{url}>",
            "List-Unsubscribe-Post": "List-Unsafe",
        }


class EmailTemplate:
    """Renders email subject and body (text + mobile-friendly HTML).

    The template uses the notification's ``title`` and ``body`` as the primary
    content. HTML is escaped and wrapped in a responsive layout that renders
    well on mobile devices.
    """

    def render_subject(self, notification: Notification) -> str:
        return notification.title

    def render_body_text(self, notification: Notification) -> str:
        lines = [
            notification.title,
            "",
            notification.body,
            "",
            "Tento e-mail jste dostali na základě nastavení ve Dotačním majákovi.",
            "Pokud nechcete dostávat e-mailové upozornění, použijte odkaz "
            "pro odhlášení uvedený v zprávě.",
        ]
        return "\n".join(lines)

    def render_body_html(
        self,
        notification: Notification,
        unsubscribe_url: str | None = None,
    ) -> str:
        title = escape(notification.title)
        body = escape(notification.body).replace("\n", "<br>")
        parts: list[str] = [
            "<!DOCTYPE html>",
            "<html lang='cs'>",
            "<head>",
            "<meta charset='utf-8'>",
            "<meta name='viewport' content='width=device-width, "
            "initial-scale=1.0'>",
            f"<title>{title}</title>",
            "</head>",
            "<body>",
            f"<h1>{title}</h1>",
            f"<p>{body}</p>",
            "<hr>",
            "<p>Dotační maják — Najde. Pohlídá. Dotáhne.</p>",
        ]
        if unsubscribe_url:
            safe_url = escape(unsubscribe_url, quote=True)
            parts.append(
                "<p><a href='"
                f"{safe_url}"
                "'>Zrušit odběr e-mailových upozornění</a></p>"
            )
        parts.extend(["</body>", "</html>"])
        return "\n".join(parts)
