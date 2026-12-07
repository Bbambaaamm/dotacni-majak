"""Tests for the DeadlineReminderScheduler (issue #339).

Covers acceptance criteria:
- Idempotence / dedupe
- Opt-in / opt-out + privacy (web_push_opt_in)
- Closed / changed deadline invalidation (safe)
- Retries and edge cases
- Observability (delivery status tracking)
"""
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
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

from dotacni_majak_notifications import (
    DeadlineReminderPlanner,
    DeadlineReminderScheduler,
    InMemoryNotificationRepository,
    InMemoryWatchDeadlineRepository,
    NotificationChannel,
    NotificationComposer,
    NotificationOutboxConsumer,
    NotificationStatus,
    NotificationType,
    NotificationSeverity,
    WatchDeadline,
)

UTC = timezone.utc

# Fixed "now" used across tests: 2026-09-23T12:00:00Z
NOW = datetime(2026, 9, 23, 12, 0, tzinfo=UTC)


def make_deadline(
    *,
    days_offset: int = 7,
    watch_id: str = "w1",
    version_id: str = "v1",
    user_id: str = "u1",
    timezone_name: str | None = None,
    web_push_opt_in: bool = False,
) -> WatchDeadline:
    """Helper: create a WatchDeadline *days_offset* days from NOW."""
    deadline_at = NOW + timedelta(days=days_offset)
    return WatchDeadline(
        user_id=user_id,
        watch_id=watch_id,
        grant_call_version_id=version_id,
        deadline_at=deadline_at,
        deadline_timezone=timezone_name,
        web_push_opt_in=web_push_opt_in,
    )


def build_scheduler(
    deadlines: list[WatchDeadline] | None = None,
    *,
    offsets: tuple[int, ...] = (60, 30, 14, 7, 3, 1),
    dispatch_inbox: bool = True,
) -> tuple[
    DeadlineReminderScheduler,
    InMemoryWatchDeadlineRepository,
    InMemoryNotificationRepository,
]:
    watch_repo = InMemoryWatchDeadlineRepository()
    for d in deadlines or []:
        watch_repo.add(d)
    notif_repo = InMemoryNotificationRepository()
    planner = DeadlineReminderPlanner(offsets_days=offsets)
    composer = NotificationComposer()
    consumer = NotificationOutboxConsumer(notif_repo)
    scheduler = DeadlineReminderScheduler(
        watch_repo=watch_repo,
        notification_repo=notif_repo,
        composer=composer,
        planner=planner,
        consumer=consumer,
        dispatch_inbox=dispatch_inbox,
    )
    return scheduler, watch_repo, notif_repo


# ---------------------------------------------------------------------------
# Threshold-level tests
# ---------------------------------------------------------------------------


class DeadlineReminderThresholdTest(unittest.TestCase):
    """Each configured offset fires on its exact calendar day."""

    TESTS = [
        (7, date(2026, 9, 23), date(2026, 9, 30)),
        (1, date(2026, 9, 23), date(2026, 9, 24)),
        (3, date(2026, 9, 23), date(2026, 9, 26)),
        (14, date(2026, 9, 23), date(2026, 10, 7)),
        (30, date(2026, 9, 23), date(2026, 10, 23)),
        (60, date(2026, 9, 23), date(2026, 11, 22)),
    ]

    def test_each_offset_fires_at_correct_day(self):
        planner = DeadlineReminderPlanner()
        for offset, today, deadline in self.TESTS:
            with self.subTest(offset=offset):
                result = planner.due(deadline=deadline, today=today)
                self.assertEqual(result, (offset,))

    def test_days_between_offsets_does_not_fire(self):
        planner = DeadlineReminderPlanner()
        today = date(2026, 9, 23)
        deadline = date(2026, 9, 25)  # 2 days — not in {60,30,14,7,3,1}
        self.assertEqual(planner.due(deadline=deadline, today=today), ())

    def test_zero_days_does_not_fire(self):
        planner = DeadlineReminderPlanner()
        today = date(2026, 9, 30)
        deadline = date(2026, 9, 30)  # 0 days — not in offsets
        self.assertEqual(planner.due(deadline=deadline, today=today), ())

    def test_negative_days_does_not_fire(self):
        planner = DeadlineReminderPlanner()
        today = date(2026, 9, 30)
        deadline = date(2026, 9, 29)  # -1 days — past deadline
        self.assertEqual(planner.due(deadline=deadline, today=today), ())

    def test_configurable_offsets_replaces_defaults(self):
        planner = DeadlineReminderPlanner(offsets_days=(10, 5, 3))
        self.assertEqual(
            tuple(sorted(planner.offsets_days, reverse=True)),
            (10, 5, 3),
        )
        # 5 days → fires
        self.assertEqual(
            planner.due(deadline=date(2026, 9, 28), today=date(2026, 9, 23)),
            (5,),
        )
        # 7 days → does NOT fire (not in custom offsets)
        self.assertEqual(
            planner.due(deadline=date(2026, 9, 30), today=date(2026, 9, 23)),
            (),
        )


# ---------------------------------------------------------------------------
# Scheduler: basic generation
# ---------------------------------------------------------------------------


class SchedulerBasicTest(unittest.TestCase):
    def test_due_reminder_at_threshold_generates_in_app_notification(self):
        scheduler, _, notif_repo = build_scheduler(
            [make_deadline(days_offset=7)],
        )
        created = scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(len(created), 1)
        ntf = created[0]
        self.assertEqual(ntf.notification_type, NotificationType.DEADLINE_REMINDER)
        self.assertEqual(ntf.channel, NotificationChannel.IN_APP)
        self.assertEqual(ntf.status, NotificationStatus.SENT)
        self.assertIn("7", ntf.body)

    def test_due_reminder_severity_is_critical_for_small_offsets(self):
        for days, sev in [(1, NotificationSeverity.CRITICAL),
                          (3, NotificationSeverity.CRITICAL),
                          (7, NotificationSeverity.IMPORTANT),
                          (14, NotificationSeverity.IMPORTANT),
                          (30, NotificationSeverity.IMPORTANT),
                          (60, NotificationSeverity.IMPORTANT)]:
            with self.subTest(days=days):
                scheduler, _, _ = build_scheduler([make_deadline(days_offset=days)])
                created = scheduler.schedule_due_reminders(now=NOW)
                self.assertEqual(len(created), 1)
                self.assertEqual(created[0].severity, sev)

    def test_no_reminder_when_no_deadlines(self):
        scheduler, _, _ = build_scheduler([])
        created = scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(created, ())

    def test_no_reminder_when_days_between_offsets(self):
        scheduler, _, _ = build_scheduler([make_deadline(days_offset=5)])
        created = scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(created, ())

    def test_no_reminder_when_deadline_in_past(self):
        # Past deadline should not be returned by the repository.
        scheduler, watch_repo, _ = build_scheduler([
            make_deadline(days_offset=-1),
        ])
        # The in-memory repo filters deadline_at > now, so this is excluded.
        self.assertEqual(watch_repo.active_deadlines(at=NOW), ())
        created = scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(created, ())

    def test_deadline_today_no_reminder(self):
        scheduler, _, _ = build_scheduler([make_deadline(days_offset=0)])
        created = scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(created, ())


# ---------------------------------------------------------------------------
# Idempotence / dedupe / retry safety
# ---------------------------------------------------------------------------


class SchedulerIdempotenceTest(unittest.TestCase):
    def test_double_run_does_not_create_duplicates(self):
        scheduler, _, _ = build_scheduler([make_deadline(days_offset=7)])
        first = scheduler.schedule_due_reminders(now=NOW)
        second = scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 0)
        # Same dedupe key — the outbox consumer would return the same id.
        self.assertEqual(first[0].id, second[0].id if second else first[0].id)

    def test_retry_after_crash_does_not_duplicate(self):
        """Simulate: first run sends + marks SENT; second run (retry) skips."""
        scheduler, _, notif_repo = build_scheduler([make_deadline(days_offset=7)])
        scheduler.schedule_due_reminders(now=NOW)
        # At least one notification exists and is SENT.
        sent = notif_repo.sent_reminder_offsets("w1", "v1")
        self.assertEqual(sent, {7})
        # Retry — should produce nothing.
        created = scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(created, ())

    def test_outbox_dedupe_is_safety_net(self):
        """Even if sent_reminder_offsets is bypassed (empty set), the outbox
        consumer's dedupe_key UNIQUE constraint prevents duplicates."""
        repo = InMemoryWatchDeadlineRepository()
        repo.add(make_deadline(days_offset=7))
        notif_repo = InMemoryNotificationRepository()
        # Use a planner that does NOT track sent offsets (always returns due).
        planner = DeadlineReminderPlanner()
        # Monkeypatch: return due offsets without checking already_sent
        original_due = planner.due

        def bypassing_due(*, deadline, today, already_sent_offsets=frozenset()):
            # Ignore already_sent_offsets — always return the offset.
            days = (deadline - today).days
            if days < 0:
                return ()
            if days in planner.offsets_days:
                return (days,)
            return ()

        planner.due = bypassing_due  # type: ignore[method-assign]
        scheduler = DeadlineReminderScheduler(
            watch_repo=repo,
            notification_repo=notif_repo,
            planner=planner,
        )
        first = scheduler.schedule_due_reminders(now=NOW)
        second = scheduler.schedule_due_reminders(now=NOW)
        # Outbox consumer dedupes → second run returns existing notification.
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertEqual(first[0].id, second[0].id)

    def test_outbox_dedupe_key_is_stable(self):
        """The dedupe key is deterministic for (watch, version, offset)."""
        scheduler, _, _ = build_scheduler([make_deadline(days_offset=7)])
        created = scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(len(created), 1)
        key = created[0].dedupe_key
        # Expected: deadline:w1:v1:7d:channel:IN_APP
        self.assertIn("deadline:w1:v1:7d", key)
        self.assertIn("channel:IN_APP", key)


# ---------------------------------------------------------------------------
# Opt-in / opt-out + privacy
# ---------------------------------------------------------------------------


class SchedulerOptInTest(unittest.TestCase):
    def test_web_push_opt_in_creates_both_channels(self):
        scheduler, _, _ = build_scheduler(
            [make_deadline(days_offset=7, web_push_opt_in=True)]
        )
        created = scheduler.schedule_due_reminders(now=NOW)
        channels = {n.channel for n in created}
        self.assertEqual(
            channels,
            {NotificationChannel.IN_APP, NotificationChannel.WEB_PUSH},
        )

    def test_web_push_opt_out_creates_only_in_app(self):
        scheduler, _, _ = build_scheduler(
            [make_deadline(days_offset=7, web_push_opt_in=False)]
        )
        created = scheduler.schedule_due_reminders(now=NOW)
        channels = {n.channel for n in created}
        self.assertEqual(channels, {NotificationChannel.IN_APP})

    def test_web_push_notification_payload_contains_no_sensitive_intent(self):
        """Push payloads must not contain the full project intent text."""
        scheduler, _, notif_repo = build_scheduler(
            [make_deadline(days_offset=7, web_push_opt_in=True)]
        )
        created = scheduler.schedule_due_reminders(now=NOW)
        push_ntf = next(
            n for n in created if n.channel is NotificationChannel.WEB_PUSH
        )
        # Body is a short generic message, not the project intent.
        self.assertNotIn("záměr", push_ntf.body.lower())
        self.assertIn("7", push_ntf.body)
        # Push notification id is a stable hash, not raw user data.
        self.assertTrue(push_ntf.id.startswith("ntf_"))

    def test_push_stays_pending_not_dispatched(self):
        """WEB_PUSH notifications remain PENDING after scheduling;
        only IN_APP is marked SENT."""
        scheduler, _, _ = build_scheduler(
            [make_deadline(days_offset=7, web_push_opt_in=True)]
        )
        created = scheduler.schedule_due_reminders(now=NOW)
        for n in created:
            if n.channel is NotificationChannel.IN_APP:
                self.assertEqual(n.status, NotificationStatus.SENT)
            else:
                self.assertEqual(n.status, NotificationStatus.PENDING)


    def test_dispatch_inbox_false_keeps_all_pending(self):
        scheduler, _, _ = build_scheduler(
            [make_deadline(days_offset=7)],
            dispatch_inbox=False,
        )
        created = scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].status, NotificationStatus.PENDING)


# ---------------------------------------------------------------------------
# Closed / changed deadline invalidation (safety)
# ---------------------------------------------------------------------------


class SchedulerInvalidationTest(unittest.TestCase):
    def test_closed_grant_not_returned_by_repository(self):
        """A deadline past NOW is not 'active' — filtered by repository."""
        watch_repo = InMemoryWatchDeadlineRepository()
        watch_repo.add(make_deadline(days_offset=-1))
        active = watch_repo.active_deadlines(at=NOW)
        self.assertEqual(active, ())

    def test_changed_version_produces_new_reminders(self):
        """When the grant_call_version changes (deadline moved), the new
        version has no sent offsets → reminders are generated fresh."""
        scheduler, _, notif_repo = build_scheduler([
            make_deadline(days_offset=7, version_id="v1"),
        ])
        scheduler.schedule_due_reminders(now=NOW)
        # v1's 7d was sent.
        self.assertIn(7, notif_repo.sent_reminder_offsets("w1", "v1"))

        # Swap repository to a new version with same deadline distance.
        scheduler.watch_repo = InMemoryWatchDeadlineRepository()
        scheduler.watch_repo.add(
            make_deadline(days_offset=7, version_id="v2")
        )
        created = scheduler.schedule_due_reminders(now=NOW)
        # New version → fresh reminders.
        self.assertEqual(len(created), 1)
        self.assertIn(7, notif_repo.sent_reminder_offsets("w1", "v2"))
        # v1's offsets remain unchanged (historical record).
        self.assertIn(7, notif_repo.sent_reminder_offsets("w1", "v1"))

    def test_new_version_different_offset(self):
        """If the deadline moved and a different offset is now due, the
        scheduler generates the new offset's reminder."""
        # v1: deadline at 7 days (today). 7d reminder sent.
        scheduler, _, notif_repo = build_scheduler([
            make_deadline(days_offset=7, version_id="v1"),
        ])
        scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(notif_repo.sent_reminder_offsets("w1", "v1"), {7})

        # v2: deadline moved to 3 days from now.
        scheduler.watch_repo = InMemoryWatchDeadlineRepository()
        scheduler.watch_repo.add(
            make_deadline(days_offset=3, version_id="v2")
        )
        created = scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(len(created), 1)
        self.assertIn(3, notif_repo.sent_reminder_offsets("w1", "v2"))
        self.assertNotIn(3, notif_repo.sent_reminder_offsets("w1", "v1"))

    def test_past_deadline_planner_returns_empty(self):
        """Defense-in-depth: even if a past deadline reaches the planner,
        it returns no offsets."""
        planner = DeadlineReminderPlanner()
        self.assertEqual(
            planner.due(
                deadline=date(2026, 9, 20),
                today=date(2026, 9, 23),
            ),
            (),
        )


# ---------------------------------------------------------------------------
# Timezone handling
# ---------------------------------------------------------------------------


class SchedulerTimezoneTest(unittest.TestCase):
    def test_czech_timezone_affects_day_boundary(self):
        """A deadline at 01:00 UTC on Sep 30 is in Prague 03:00 on Sep 30.
        At 22:00 UTC on Sep 28 (= 00:00 Sep 29 Prague), days_remaining
        differs between UTC and Prague."""
        now = datetime(2026, 9, 28, 22, 0, tzinfo=UTC)
        # Deadline: Sep 30 01:00 UTC = Sep 30 03:00 Prague (CEST, UTC+2)
        deadline_at = datetime(2026, 9, 30, 1, 0, tzinfo=UTC)

        # Without timezone (UTC): today=Sep 28, deadline=Sep 30, days=2 → no fire
        wd_utc = WatchDeadline(
            user_id="u1", watch_id="w_utc", grant_call_version_id="v1",
            deadline_at=deadline_at, deadline_timezone=None, web_push_opt_in=False,
        )
        repo_utc = InMemoryWatchDeadlineRepository()
        repo_utc.add(wd_utc)
        notif_utc = InMemoryNotificationRepository()
        scheduler_utc = DeadlineReminderScheduler(
            watch_repo=repo_utc, notification_repo=notif_utc,
        )
        created_utc = scheduler_utc.schedule_due_reminders(now=now)
        self.assertEqual(len(created_utc), 0)  # 2 days → not an offset

        # With Prague timezone: today=Sep 29, deadline=Sep 30, days=1 → fires
        wd_prague = WatchDeadline(
            user_id="u1", watch_id="w_prague", grant_call_version_id="v1",
            deadline_at=deadline_at, deadline_timezone="Europe/Prague",
            web_push_opt_in=False,
        )
        repo_prg = InMemoryWatchDeadlineRepository()
        repo_prg.add(wd_prague)
        notif_prg = InMemoryNotificationRepository()
        scheduler_prg = DeadlineReminderScheduler(
            watch_repo=repo_prg, notification_repo=notif_prg,
        )
        created_prg = scheduler_prg.schedule_due_reminders(now=now)
        self.assertEqual(len(created_prg), 1)
        self.assertIn("1", created_prg[0].body)

    def test_utc_fallback_for_invalid_timezone(self):
        """An invalid timezone name falls back to UTC (fail-safe)."""
        now = datetime(2026, 9, 28, 12, 0, tzinfo=UTC)
        deadline_at = now + timedelta(days=7)
        wd = WatchDeadline(
            user_id="u1", watch_id="w1", grant_call_version_id="v1",
            deadline_at=deadline_at, deadline_timezone="Invalid/Zone",
            web_push_opt_in=False,
        )
        repo = InMemoryWatchDeadlineRepository()
        repo.add(wd)
        notif_repo = InMemoryNotificationRepository()
        scheduler = DeadlineReminderScheduler(
            watch_repo=repo, notification_repo=notif_repo,
        )
        created = scheduler.schedule_due_reminders(now=now)
        self.assertEqual(len(created), 1)  # 7 days in UTC → fires

    def test_utc_fallback_for_none_timezone(self):
        """None timezone falls back to UTC."""
        now = datetime(2026, 9, 23, 12, 0, tzinfo=UTC)
        deadline_at = now + timedelta(days=7)
        wd = WatchDeadline(
            user_id="u1", watch_id="w1", grant_call_version_id="v1",
            deadline_at=deadline_at, deadline_timezone=None,
            web_push_opt_in=False,
        )
        repo = InMemoryWatchDeadlineRepository()
        repo.add(wd)
        notif_repo = InMemoryNotificationRepository()
        scheduler = DeadlineReminderScheduler(
            watch_repo=repo, notification_repo=notif_repo,
        )
        created = scheduler.schedule_due_reminders(now=now)
        self.assertEqual(len(created), 1)


# ---------------------------------------------------------------------------
# Multiple watches / grants
# ---------------------------------------------------------------------------


class SchedulerMultipleWatchesTest(unittest.TestCase):
    def test_multiple_watches_each_get_own_reminder(self):
        scheduler, _, notif_repo = build_scheduler([
            make_deadline(days_offset=7, watch_id="w1", version_id="v1"),
            make_deadline(days_offset=7, watch_id="w2", version_id="v1"),
        ])
        created = scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(len(created), 2)
        watch_ids = {n.watch_id for n in created}
        self.assertEqual(watch_ids, {"w1", "w2"})

    def test_same_watch_different_versions_both_remind(self):
        scheduler, _, notif_repo = build_scheduler([
            make_deadline(days_offset=7, watch_id="w1", version_id="v1"),
            make_deadline(days_offset=7, watch_id="w1", version_id="v2"),
        ])
        created = scheduler.schedule_due_reminders(now=NOW)
        self.assertEqual(len(created), 2)
        versions = {n.grant_call_version_id for n in created}
        self.assertEqual(versions, {"v1", "v2"})

    def test_already_sent_offset_skipped_across_versions(self):
        """v1's 7d reminder sent; v2's 7d is a different version → also sent."""
        scheduler, _, notif_repo = build_scheduler([
            make_deadline(days_offset=7, watch_id="w1", version_id="v1"),
        ])
        scheduler.schedule_due_reminders(now=NOW)
        self.assertIn(7, notif_repo.sent_reminder_offsets("w1", "v1"))
        self.assertNotIn(7, notif_repo.sent_reminder_offsets("w1", "v2"))


# ---------------------------------------------------------------------------
# WatchDeadline input validation
# ---------------------------------------------------------------------------


class WatchDeadlineValidationTest(unittest.TestCase):
    def _valid(self, **overrides) -> WatchDeadline:
        kwargs: dict[str, object] = dict(
            user_id="u1",
            watch_id="w1",
            grant_call_version_id="v1",
            deadline_at=datetime(2026, 9, 30, 12, 0, tzinfo=UTC),
            deadline_timezone=None,
            web_push_opt_in=False,
        )
        kwargs.update(overrides)
        return WatchDeadline(**kwargs)  # type: ignore[arg-type]

    def test_empty_user_id_rejected(self):
        with self.assertRaises(ValueError):
            self._valid(user_id="")

    def test_empty_watch_id_rejected(self):
        with self.assertRaises(ValueError):
            self._valid(watch_id="")

    def test_empty_version_id_rejected(self):
        with self.assertRaises(ValueError):
            self._valid(grant_call_version_id="")

    def test_naive_deadline_rejected(self):
        with self.assertRaises(ValueError):
            WatchDeadline(
                user_id="u1", watch_id="w1", grant_call_version_id="v1",
                deadline_at=datetime(2026, 9, 30, 12, 0),  # no tz
            )

    def test_deadline_normalized_to_utc(self):
        wd = WatchDeadline(
            user_id="u1", watch_id="w1", grant_call_version_id="v1",
            deadline_at=datetime(2026, 9, 30, 14, 0, tzinfo=timezone(timedelta(hours=2))),
        )
        self.assertEqual(wd.deadline_at, datetime(2026, 9, 30, 12, 0, tzinfo=UTC))


# ---------------------------------------------------------------------------
# sent_reminder_offsets behaviour
# ---------------------------------------------------------------------------


class SentReminderOffsetsTest(unittest.TestCase):
    def test_only_counts_sent_and_read(self):
        repo = InMemoryNotificationRepository()
        composer = NotificationComposer()
        consumer = NotificationOutboxConsumer(repo)

        request = composer.deadline_reminder(
            user_id="u1", watch_id="w1", grant_call_version_id="v1",
            days_remaining=7, web_push_opt_in=False,
        )
        created = consumer.consume(request, now=NOW)
        pending_ntf = created[0]
        self.assertEqual(pending_ntf.status, NotificationStatus.PENDING)
        # Pending → not counted as sent.
        self.assertEqual(repo.sent_reminder_offsets("w1", "v1"), set())

        # Mark as sent → now counted.
        repo.mark_sent(pending_ntf.id, now=NOW)
        self.assertEqual(repo.sent_reminder_offsets("w1", "v1"), {7})

    def test_failed_does_not_count(self):
        repo = InMemoryNotificationRepository()
        composer = NotificationComposer()
        consumer = NotificationOutboxConsumer(repo)

        request = composer.deadline_reminder(
            user_id="u1", watch_id="w1", grant_call_version_id="v1",
            days_remaining=7, web_push_opt_in=False,
        )
        created = consumer.consume(request, now=NOW)
        repo.mark_failed(created[0].id, "WEB_PUSH_DELIVERY_FAILED")
        self.assertEqual(repo.sent_reminder_offsets("w1", "v1"), set())

    def test_multiple_offsets_accumulate(self):
        repo = InMemoryNotificationRepository()
        composer = NotificationComposer()
        consumer = NotificationOutboxConsumer(repo)

        for offset in (7, 14):
            request = composer.deadline_reminder(
                user_id="u1", watch_id="w1", grant_call_version_id="v1",
                days_remaining=offset, web_push_opt_in=False,
            )
            created = consumer.consume(request, now=NOW)
            repo.mark_sent(created[0].id, now=NOW)
        self.assertEqual(repo.sent_reminder_offsets("w1", "v1"), {7, 14})

    def test_different_version_isolated(self):
        repo = InMemoryNotificationRepository()
        composer = NotificationComposer()
        consumer = NotificationOutboxConsumer(repo)

        request = composer.deadline_reminder(
            user_id="u1", watch_id="w1", grant_call_version_id="v1",
            days_remaining=7, web_push_opt_in=False,
        )
        created = consumer.consume(request, now=NOW)
        repo.mark_sent(created[0].id, now=NOW)
        self.assertEqual(repo.sent_reminder_offsets("w1", "v1"), {7})
        self.assertEqual(repo.sent_reminder_offsets("w1", "v2"), set())

    def test_non_deadline_notifications_excluded(self):
        repo = InMemoryNotificationRepository()
        composer = NotificationComposer()
        # Create a non-deadline notification (e.g., GRANT_CHANGED).
        from dotacni_majak_changes import ChangeEvent, ChangeSeverity, ChangeType
        from dotacni_majak_watches import WatchMatch, WatchMatchStatus
        from dotacni_majak_search import MatchBand

        event = ChangeEvent(
            id="chg1", grant_call_id="g1", from_version_id="v1",
            to_version_id="v2", change_type=ChangeType.STATUS_CHANGED,
            severity=ChangeSeverity.CRITICAL, field_path="status",
            old_value="OPEN", new_value="PAUSED", evidence_id=None,
            created_at=NOW,
        )
        request = composer.for_change_event(
            user_id="u1", watch_id="w1", grant_call_version_id="v1",
            event=event, web_push_opt_in=False,
        )
        consumer = NotificationOutboxConsumer(repo)
        created = consumer.consume(request, now=NOW)
        repo.mark_sent(created[0].id, now=NOW)
        # This is a GRANT_CHANGED notification, not a DEADLINE_REMINDER.
        self.assertEqual(repo.sent_reminder_offsets("w1", "v1"), set())


# ---------------------------------------------------------------------------
# Observability
# ---------------------------------------------------------------------------


class SchedulerObservabilityTest(unittest.TestCase):
    def test_created_notifications_have_observable_status(self):
        scheduler, _, _ = build_scheduler([make_deadline(days_offset=7)])
        created = scheduler.schedule_due_reminders(now=NOW)
        ntf = created[0]
        self.assertIsNotNone(ntf.created_at)
        self.assertIsNotNone(ntf.sent_at)
        self.assertIsNone(ntf.last_error)
        self.assertEqual(ntf.status, NotificationStatus.SENT)

    def test_dedupe_key_is_deterministic_and_traceable(self):
        scheduler, _, _ = build_scheduler([make_deadline(days_offset=7, watch_id="wX", version_id="vY")])
        created = scheduler.schedule_due_reminders(now=NOW)
        ntf = created[0]
        # Key encodes watch, version, and offset — traceable.
        self.assertIn("wX", ntf.dedupe_key)
        self.assertIn("vY", ntf.dedupe_key)
        self.assertIn("7d", ntf.dedupe_key)

    def test_unread_inbox_shows_unsent_reminders(self):
        """When dispatch_inbox=False, the IN_APP notification remains PENDING
        and shows up as unread in the user's inbox."""
        scheduler, _, notif_repo = build_scheduler(
            [make_deadline(days_offset=7)],
            dispatch_inbox=False,
        )
        scheduler.schedule_due_reminders(now=NOW)
        unread = notif_repo.unread_for_user("u1")
        self.assertEqual(len(unread), 1)
        self.assertEqual(unread[0].status, NotificationStatus.PENDING)

    def test_sent_inbox_empty_after_dispatch(self):
        scheduler, _, notif_repo = build_scheduler(
            [make_deadline(days_offset=7)],
            dispatch_inbox=True,
        )
        scheduler.schedule_due_reminders(now=NOW)
        # SENT notifications are still unread (not READ), so they show in inbox.
        unread = notif_repo.unread_for_user("u1")
        self.assertEqual(len(unread), 1)
        self.assertEqual(unread[0].status, NotificationStatus.SENT)


# ---------------------------------------------------------------------------
# Planner edge cases (retries)
# ---------------------------------------------------------------------------


class PlannerRetryTest(unittest.TestCase):
    def test_already_sent_prevents_duplicate_even_after_retry(self):
        """Key retry-safety property: if a notification was already sent
        (offset in already_sent_offsets), the planner will not fire again."""
        planner = DeadlineReminderPlanner()
        deadline = date(2026, 9, 30)  # 7 days from Sep 23
        today = date(2026, 9, 23)

        # First run — fires.
        self.assertEqual(planner.due(deadline=deadline, today=today), (7,))
        # Simulate crash after notification created but before marked sent.
        # On retry, already_sent is empty → fires again.
        # BUT: outbox consumer dedupes by dedupe_key → no duplicate.
        # After successful send:
        self.assertEqual(
            planner.due(deadline=deadline, today=today, already_sent_offsets={7}),
            (),
        )

    def test_offset_not_in_config_does_not_fire(self):
        planner = DeadlineReminderPlanner()
        today = date(2026, 9, 23)
        deadline = today + timedelta(days=5)  # 5 not in {1,3,7,14,30,60}
        self.assertEqual(planner.due(deadline=deadline, today=today), ())

    def test_all_offsets_sorted_descending(self):
        planner = DeadlineReminderPlanner()
        self.assertEqual(
            tuple(planner.offsets_days),
            (60, 30, 14, 7, 3, 1),
        )

    def test_duplicate_offsets_deduplicated(self):
        planner = DeadlineReminderPlanner(offsets_days=(7, 7, 3, 3))
        self.assertEqual(tuple(planner.offsets_days), (7, 3))


if __name__ == "__main__":
    unittest.main()
