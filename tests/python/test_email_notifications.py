import sqlite3
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for relative in (
    ("packages", "notifications", "src"),
    ("packages", "watches", "src"),
    ("packages", "change-detection", "src"),
    ("packages", "search", "src"),
    ("packages", "eligibility", "src"),
    ("packages", "finance", "src"),
):
    sys.path.insert(0, str(ROOT.joinpath(*relative)))

from dotacni_majak_changes import (  # noqa: E402
    ChangeEvent,
    ChangeSeverity,
    ChangeType,
)
from dotacni_majak_notifications import (  # noqa: E402
    DefaultUnsubscribeStrategy,
    EmailEnvelope,
    EmailTemplate,
    InMemoryBounceRegistry,
    InMemoryNotificationRepository,
    LocalEmailSink,
    Notification,
    NotificationChannel,
    NotificationComposer,
    NotificationDispatcher,
    NotificationOutboxConsumer,
    NotificationRequest,
    NotificationSeverity,
    NotificationStatus,
    NotificationType,
)
from dotacni_majak_search import MatchBand  # noqa: E402
from dotacni_majak_watches import (  # noqa: E402
    WatchMatch,
    WatchMatchStatus,
)

NOW = datetime(2026, 9, 23, 12, 0, tzinfo=timezone.utc)


def watch_match(status=WatchMatchStatus.MATCHED, candidate=True):
    return WatchMatch(
        id="wm1",
        watch_id="w1",
        project_id="p1",
        grant_call_id="g1",
        grant_call_version_id="v2",
        status=status,
        match_band=MatchBand.VERY_GOOD,
        relevance_score=0.9,
        reason_codes=("ONTOLOGY_MATCH",),
        notification_candidate=candidate,
        dedupe_key=f"watch:w1:g1:v2:{status.value}",
    )


def email_notification(user_id="u1", **overrides):
    """Helper: build a PENDING EMAIL notification directly."""
    defaults = dict(
        id="ntf_email_1",
        user_id=user_id,
        watch_id="w1",
        grant_call_version_id="v2",
        change_event_id=None,
        notification_type=NotificationType.NEW_MATCHING_GRANT,
        channel=NotificationChannel.EMAIL,
        severity=NotificationSeverity.IMPORTANT,
        title="Nalezena nová výzva",
        body="Byla nalezena nová relevantní výzva.",
        dedupe_key="email:dedupe:1",
        status=NotificationStatus.PENDING,
        created_at=NOW,
    )
    defaults.update(overrides)
    return Notification(**defaults)


def email_request(**overrides):
    """Helper: build a NotificationRequest with email_opt_in=True."""
    defaults = dict(
        user_id="u1",
        watch_id="w1",
        grant_call_version_id="v2",
        change_event_id=None,
        notification_type=NotificationType.NEW_MATCHING_GRANT,
        severity=NotificationSeverity.IMPORTANT,
        title="Test title",
        body="Test body",
        dedupe_base="test:dedupe:1",
        web_push_opt_in=False,
        email_opt_in=True,
    )
    defaults.update(overrides)
    return NotificationRequest(**defaults)


class EmailChannelCreationTest(unittest.TestCase):
    """Opt-in/opt-out and channel creation for EMAIL."""

    def test_email_opt_in_creates_email_channel_row(self):
        repo = InMemoryNotificationRepository()
        request = email_request()
        created = NotificationOutboxConsumer(repo).consume(request, now=NOW)
        channels = {item.channel for item in created}
        self.assertIn(NotificationChannel.EMAIL, channels)

    def test_email_opt_out_omits_email_channel_row(self):
        repo = InMemoryNotificationRepository()
        request = email_request(email_opt_in=False)
        created = NotificationOutboxConsumer(repo).consume(request, now=NOW)
        channels = {item.channel for item in created}
        self.assertNotIn(NotificationChannel.EMAIL, channels)

    def test_email_channel_dedupe_key_distinct_from_other_channels(self):
        repo = InMemoryNotificationRepository()
        request = email_request(web_push_opt_in=True)
        created = NotificationOutboxConsumer(repo).consume(request, now=NOW)
        dedupe_keys = {item.dedupe_key for item in created}
        self.assertEqual(len(dedupe_keys), len(created))
        for item in created:
            self.assertTrue(
                item.dedupe_key.endswith(f":{item.channel.value}")
            )

    def test_email_channel_idempotent_on_repeat_consume(self):
        repo = InMemoryNotificationRepository()
        consumer = NotificationOutboxConsumer(repo)
        request = email_request()
        first = consumer.consume(request, now=NOW)
        second = consumer.consume(request, now=NOW)
        self.assertEqual(
            {item.id for item in first},
            {item.id for item in second},
        )
        email_rows = [
            item
            for item in repo._items.values()
            if item.channel is NotificationChannel.EMAIL
        ]
        self.assertEqual(len(email_rows), 1)

    def test_deadline_reminder_generates_email_channel(self):
        from dotacni_majak_notifications import DeadlineReminderPlanner

        composer = NotificationComposer()
        request = composer.deadline_reminder(
            user_id="u1",
            watch_id="w1",
            grant_call_version_id="v2",
            days_remaining=7,
            web_push_opt_in=False,
        )
        request = email_request(
            user_id=request.user_id,
            watch_id=request.watch_id,
            grant_call_version_id=request.grant_call_version_id,
            change_event_id=request.change_event_id,
            notification_type=request.notification_type,
            severity=request.severity,
            title=request.title,
            body=request.body,
            dedupe_base=request.dedupe_base,
            web_push_opt_in=False,
            email_opt_in=True,
        )
        repo = InMemoryNotificationRepository()
        created = NotificationOutboxConsumer(repo).consume(request, now=NOW)
        channels = {item.channel for item in created}
        self.assertIn(NotificationChannel.IN_APP, channels)
        self.assertIn(NotificationChannel.EMAIL, channels)


class EmailDispatchTest(unittest.TestCase):
    """Dispatcher behaviour for the EMAIL channel."""

    def test_email_dispatch_success_via_local_sink(self):
        repo = InMemoryNotificationRepository()
        note = email_notification()
        repo._items[note.id] = note
        sink = LocalEmailSink()
        dispatcher = NotificationDispatcher(repo, email_provider=sink)
        result = dispatcher.dispatch(note, email_recipient="user@example.com")
        self.assertEqual(result.status, NotificationStatus.SENT)
        self.assertEqual(len(sink.deliveries), 1)
        self.assertEqual(sink.deliveries[0].recipient, "user@example.com")

    def test_email_dispatch_no_provider_fails_closed(self):
        repo = InMemoryNotificationRepository()
        note = email_notification()
        repo._items[note.id] = note
        dispatcher = NotificationDispatcher(repo)
        result = dispatcher.dispatch(note, email_recipient="user@example.com")
        self.assertEqual(result.status, NotificationStatus.FAILED)
        self.assertEqual(result.last_error, "EMAIL_NOT_AVAILABLE")

    def test_email_dispatch_no_recipient_fails_closed(self):
        repo = InMemoryNotificationRepository()
        note = email_notification()
        repo._items[note.id] = note
        sink = LocalEmailSink()
        dispatcher = NotificationDispatcher(repo, email_provider=sink)
        result = dispatcher.dispatch(note)
        self.assertEqual(result.status, NotificationStatus.FAILED)
        self.assertEqual(result.last_error, "EMAIL_NOT_AVAILABLE")
        self.assertEqual(len(sink.deliveries), 0)

    def test_local_email_sink_has_no_external_dependency(self):
        """LocalEmailSink works without any external service or network."""
        sink = LocalEmailSink()
        envelope = EmailEnvelope(
            recipient="user@example.com",
            subject="Test",
            body_text="Hello",
            body_html="<p>Hello</p>",
            headers={},
        )
        result = sink.send(envelope)
        self.assertTrue(result.delivered)
        self.assertIsNone(result.error_code)
        self.assertEqual(len(sink.deliveries), 1)

    def test_email_delivery_retry_after_transient_failure(self):
        repo = InMemoryNotificationRepository()
        request = email_request()
        created = NotificationOutboxConsumer(repo).consume(request, now=NOW)
        email = next(
            item for item in created
            if item.channel is NotificationChannel.EMAIL
        )

        # First attempt: transient failure.
        failing_sink = LocalEmailSink(deliver=False, error_code="SMTP_TIMEOUT")
        dispatcher = NotificationDispatcher(repo, email_provider=failing_sink)
        failed = dispatcher.dispatch(email, email_recipient="user@example.com")
        self.assertEqual(failed.status, NotificationStatus.FAILED)
        self.assertEqual(failed.last_error, "SMTP_TIMEOUT")

        # Retry with a working provider.
        working_sink = LocalEmailSink()
        retry_dispatcher = NotificationDispatcher(
            repo, email_provider=working_sink
        )
        recovered = retry_dispatcher.dispatch(
            email, email_recipient="user@example.com"
        )
        self.assertEqual(recovered.status, NotificationStatus.SENT)
        self.assertEqual(len(working_sink.deliveries), 1)


class EmailBounceTest(unittest.TestCase):
    """Bounce/failure hooks."""

    def test_bounce_recorded_in_registry(self):
        repo = InMemoryNotificationRepository()
        note = email_notification()
        repo._items[note.id] = note
        registry = InMemoryBounceRegistry()

        bouncing_sink = LocalEmailSink(deliver=False, bounced=True)
        dispatcher = NotificationDispatcher(
            repo, email_provider=bouncing_sink, bounce_handler=registry
        )
        result = dispatcher.dispatch(note, email_recipient="bad@example.com")
        self.assertEqual(result.status, NotificationStatus.FAILED)
        self.assertIn("bad@example.com", registry.bounced)
        self.assertEqual(registry.counts["bad@example.com"], 1)

    def test_bounced_recipient_suppressed_on_retry(self):
        repo = InMemoryNotificationRepository()
        note = email_notification()
        repo._items[note.id] = note
        registry = InMemoryBounceRegistry()
        registry.on_bounce("bad@example.com")

        sink = LocalEmailSink()
        dispatcher = NotificationDispatcher(
            repo, email_provider=sink, bounce_handler=registry
        )
        result = dispatcher.dispatch(note, email_recipient="bad@example.com")
        self.assertEqual(result.status, NotificationStatus.FAILED)
        self.assertEqual(result.last_error, "EMAIL_BOUNCED")
        self.assertEqual(len(sink.deliveries), 0)

    def test_bounce_count_tracks_multiple_bounces(self):
        registry = InMemoryBounceRegistry()
        registry.on_bounce("bad@example.com")
        registry.on_bounce("bad@example.com")
        registry.on_bounce("bad@example.com")
        self.assertEqual(registry.counts["bad@example.com"], 3)


class EmailUnsubscribeTest(unittest.TestCase):
    """Unsubscribe header strategy."""

    def test_unsubscribe_headers_present_in_envelope(self):
        repo = InMemoryNotificationRepository()
        strategy = DefaultUnsubscribeStrategy("https://majak.example.com")
        note = email_notification(user_id="user-abc")
        repo._items[note.id] = note
        sink = LocalEmailSink()
        dispatcher = NotificationDispatcher(
            repo,
            email_provider=sink,
            unsubscribe_strategy=strategy,
        )
        dispatcher.dispatch(note, email_recipient="user@example.com")
        envelope = sink.deliveries[0]
        self.assertIn("List-Unsubscribe", envelope.headers)
        self.assertIn("List-Unsubscribe-Post", envelope.headers)
        self.assertEqual(envelope.headers["List-Unsubscribe-Post"], "List-Unsafe")

    def test_unsubscribe_token_is_opaque(self):
        strategy = DefaultUnsubscribeStrategy("https://majak.example.com")
        token = strategy.token("user-secret-123")
        self.assertNotIn("user-secret-123", token)
        self.assertEqual(len(token), 32)

    def test_unsubscribe_token_is_deterministic_per_user(self):
        strategy = DefaultUnsubscribeStrategy("https://majak.example.com")
        self.assertEqual(strategy.token("u1"), strategy.token("u1"))
        self.assertNotEqual(strategy.token("u1"), strategy.token("u2"))

    def test_unsubscribe_url_contains_channel_param(self):
        strategy = DefaultUnsubscribeStrategy("https://majak.example.com")
        url = strategy.unsubscribe_url("u1")
        self.assertIn("channel=email", url)
        self.assertIn("token=", url)


class EmailTemplateTest(unittest.TestCase):
    """Email template rendering."""

    def test_render_subject_and_body_text(self):
        note = email_notification(
            title="Nalezena nová výzva",
            body="Podívejte se na detail.",
        )
        template = EmailTemplate()
        self.assertEqual(template.render_subject(note), note.title)
        text = template.render_body_text(note)
        self.assertIn(note.body, text)
        self.assertIn("Dotačním majákovi", text)

    def test_render_body_html_is_escaped(self):
        note = email_notification(
            title="<script>alert(1)</script>",
            body="5 < 10 & 3 > 2",
        )
        html = EmailTemplate().render_body_html(note, unsubscribe_url=None)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_render_body_html_has_mobile_viewport(self):
        note = email_notification()
        html = EmailTemplate().render_body_html(note, unsubscribe_url=None)
        self.assertIn("viewport", html)
        self.assertIn("lang='cs'", html)

    def test_render_body_html_includes_unsubscribe_link(self):
        note = email_notification()
        url = "https://majak.example.com/unsubscribe?token=xyz&channel=email"
        html = EmailTemplate().render_body_html(note, unsubscribe_url=url)
        # & is HTML-escaped to &amp; in attribute values
        self.assertIn(url.replace("&", "&amp;"), html)
        self.assertIn("Zrušit odběr", html)


class EmailPrivacyTest(unittest.TestCase):
    """Privacy: email addresses are not stored in the notification store."""

    def test_email_address_not_in_notification_fields(self):
        repo = InMemoryNotificationRepository()
        request = email_request()
        NotificationOutboxConsumer(repo).consume(request, now=NOW)
        for note in repo._items.values():
            self.assertNotIn("@example.com", note.body)
            self.assertNotIn("@example.com", note.title)
            self.assertNotIn("@example.com", note.dedupe_key)


class EmailFailureIsolationTest(unittest.TestCase):
    """Email failure does not block the in-app notification."""

    def test_email_failure_does_not_remove_in_app_notification(self):
        repo = InMemoryNotificationRepository()
        request = email_request()
        created = NotificationOutboxConsumer(repo).consume(request, now=NOW)
        in_app = next(
            item for item in created
            if item.channel is NotificationChannel.IN_APP
        )
        email = next(
            item for item in created
            if item.channel is NotificationChannel.EMAIL
        )
        dispatcher = NotificationDispatcher(repo)
        sent_in_app = dispatcher.dispatch(in_app)
        failed_email = dispatcher.dispatch(
            email, email_recipient="user@example.com"
        )
        self.assertEqual(sent_in_app.status, NotificationStatus.SENT)
        self.assertEqual(failed_email.status, NotificationStatus.FAILED)
        self.assertEqual(failed_email.last_error, "EMAIL_NOT_AVAILABLE")

    def test_unknown_channel_fails_closed(self):
        repo = InMemoryNotificationRepository()
        from dataclasses import replace
        note = replace(email_notification(), channel="COMPLETELY_UNKNOWN")
        repo._items[note.id] = note
        dispatcher = NotificationDispatcher(repo)
        result = dispatcher.dispatch(note)
        self.assertEqual(result.status, NotificationStatus.FAILED)
        self.assertEqual(result.last_error, "CHANNEL_NOT_AVAILABLE")


class EmailMigrationTest(unittest.TestCase):
    """Verify the email channel and email_recipients table in the DB schema."""

    def setUp(self):
        self.root = Path(__file__).resolve().parents[2]
        self.paths = sorted((self.root / "migrations").glob("*.sql"))
        self.connection = sqlite3.connect(":memory:")
        self.connection.execute("PRAGMA foreign_keys = ON")
        for path in self.paths:
            self.connection.executescript(path.read_text(encoding="utf-8"))

    def tearDown(self):
        self.connection.close()

    def test_email_channel_accepted_in_notifications(self):
        self.connection.execute(
            "INSERT INTO notifications(id, user_id, watch_id, "
            "grant_call_version_id, change_event_id, notification_type, "
            "channel, severity, title, body, dedupe_key, status, "
            "created_at) "
            "VALUES ('n1','u1',NULL,NULL,NULL,'NEW_MATCHING_GRANT',"
            "'EMAIL','IMPORTANT','Test','Body','dk1','PENDING',"
            "'2026-09-23T12:00:00Z')"
        )
        row = self.connection.execute(
            "SELECT channel FROM notifications WHERE id='n1'"
        ).fetchone()
        self.assertEqual(row[0], "EMAIL")

    def test_invalid_channel_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                "INSERT INTO notifications(id, user_id, watch_id, "
                "grant_call_version_id, change_event_id, notification_type, "
                "channel, severity, title, body, dedupe_key, status, "
                "created_at) "
                "VALUES ('n2','u1',NULL,NULL,NULL,'NEW_MATCHING_GRANT',"
                "'SMS','IMPORTANT','T','B','dk2','PENDING',"
                "'2026-09-23T12:00:00Z')"
            )

    def test_email_recipients_table_exists(self):
        tables = {
            row[0]
            for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        self.assertIn("email_recipients", tables)

    def test_email_recipients_opt_in_defaults_to_true(self):
        self.connection.execute(
            "INSERT INTO email_recipients(id, user_id, email_ciphertext, "
            "unsubscribe_token, created_at, updated_at) "
            "VALUES ('r1','u1','enc','token123','2026-09-23T12:00:00Z',"
            "'2026-09-23T12:00:00Z')"
        )
        row = self.connection.execute(
            "SELECT opt_in, bounce_count FROM email_recipients WHERE id='r1'"
        ).fetchone()
        self.assertEqual(row[0], 1)
        self.assertEqual(row[1], 0)


if __name__ == "__main__":
    unittest.main()
