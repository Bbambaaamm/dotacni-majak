PRAGMA foreign_keys = ON;

-- Issue #346: Optional e-mail channel (M11)
-- Email is NOT a hard dependency; it is an optional provider abstraction.
-- This migration adds EMAIL to the notification channel constraint and
-- adds an email_recipients table for opt-in persistence + unsubscribe tokens.

-- SQLite cannot ALTER a CHECK constraint; rebuild the notifications table
-- with EMAIL added to the channel enum. All data is preserved.
CREATE TABLE notifications_new (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  watch_id TEXT REFERENCES watches(id) ON DELETE SET NULL,
  grant_call_version_id TEXT
    REFERENCES grant_call_versions(id) ON DELETE SET NULL,
  change_event_id TEXT REFERENCES change_events(id) ON DELETE SET NULL,
  notification_type TEXT NOT NULL CHECK (
    notification_type IN (
      'NEW_MATCHING_GRANT',
      'MATCH_NEEDS_INFORMATION',
      'GRANT_CHANGED',
      'DEADLINE_REMINDER'
    )
  ),
  channel TEXT NOT NULL CHECK (channel IN ('IN_APP','WEB_PUSH','EMAIL')),
  severity TEXT NOT NULL CHECK (
    severity IN ('INFO','IMPORTANT','CRITICAL')
  ),
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  dedupe_key TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL CHECK (
    status IN ('PENDING','SENT','READ','FAILED','SUPPRESSED')
  ),
  created_at TEXT NOT NULL,
  sent_at TEXT,
  read_at TEXT,
  last_error TEXT
);

INSERT INTO notifications_new
  SELECT id, user_id, watch_id, grant_call_version_id, change_event_id,
         notification_type, channel, severity, title, body, dedupe_key,
         status, created_at, sent_at, read_at, last_error
FROM notifications;

DROP TABLE notifications;
ALTER TABLE notifications_new RENAME TO notifications;

CREATE INDEX idx_notifications_user_status
  ON notifications(user_id, status, created_at DESC);
CREATE INDEX idx_notifications_watch
  ON notifications(watch_id, created_at DESC);

-- Email recipient registry for opt-in persistence.
-- email_ciphertext stores the encrypted email address; the actual
-- encryption/key-management implementation belongs to the security/deployment
-- layer. unsubscribe_token is an opaque token used by the unsubscribe endpoint.
CREATE TABLE email_recipients (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL UNIQUE,
  email_ciphertext TEXT NOT NULL,
  opt_in INTEGER NOT NULL DEFAULT 1 CHECK (opt_in IN (0,1)),
  unsubscribe_token TEXT NOT NULL UNIQUE,
  bounce_count INTEGER NOT NULL DEFAULT 0 CHECK (bounce_count >= 0),
  last_bounce_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX idx_email_recipients_active
  ON email_recipients(opt_in, created_at DESC);
