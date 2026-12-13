import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api import api_router
from app.config import get_settings
from app.db import Base, SessionLocal, engine
from app.integrations.registry import get_adapter, list_transports
import app.models  # noqa: F401 — register ORM metadata
from app.seed import seed_database

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def ensure_schema() -> None:
    # Bootstrap / legacy patches. New durable changes should go through Alembic
    # (see backend/alembic). Stamp existing DBs: `alembic stamp 0001_baseline`.
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Roles moved from channel scope to department scope. The legacy
        # role_channels ACL is converted once, when the new column is added.
        had_role_scope = (
            await conn.execute(
                text(
                    "SELECT 1 FROM information_schema.columns "
                    "WHERE table_name = 'access_roles' AND column_name = 'all_departments'"
                )
            )
        ).scalar_one_or_none()
        await conn.execute(
            text(
                "ALTER TABLE access_roles ADD COLUMN IF NOT EXISTS "
                "all_departments BOOLEAN NOT NULL DEFAULT TRUE"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE access_roles ADD COLUMN IF NOT EXISTS "
                "own_only BOOLEAN NOT NULL DEFAULT FALSE"
            )
        )
        if not had_role_scope:
            try:
                async with conn.begin_nested():
                    await conn.execute(
                        text("UPDATE access_roles SET all_departments = all_channels")
                    )
                    await conn.execute(
                        text(
                            "INSERT INTO role_departments (role_id, department_id) "
                            "SELECT DISTINCT rc.role_id, c.department_id "
                            "FROM role_channels rc "
                            "JOIN channels c ON c.id = rc.channel_id "
                            "JOIN access_roles r ON r.id = rc.role_id "
                            "WHERE c.department_id IS NOT NULL AND r.all_channels = FALSE "
                            "AND NOT EXISTS ("
                            "SELECT 1 FROM role_departments rd WHERE rd.role_id = rc.role_id"
                            ")"
                        )
                    )
            except Exception:
                logger.warning("Legacy role scope migration skipped (fresh database)")
        await conn.execute(
            text("ALTER TABLE channels ADD COLUMN IF NOT EXISTS poll_marker BIGINT")
        )
        await conn.execute(
            text(
                "ALTER TABLE messages ADD COLUMN IF NOT EXISTS reply_to_message_id "
                "INTEGER REFERENCES messages(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_messages_reply_to_message_id "
                "ON messages (reply_to_message_id)"
            )
        )
        await conn.execute(
            text("ALTER TABLE messages ADD COLUMN IF NOT EXISTS edited_at TIMESTAMPTZ")
        )
        await conn.execute(
            text("ALTER TABLE messages ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ")
        )
        await conn.execute(
            text("ALTER TABLE dialogs ADD COLUMN IF NOT EXISTS last_direction VARCHAR(8)")
        )
        await conn.execute(
            text("ALTER TABLE dialogs ADD COLUMN IF NOT EXISTS last_status VARCHAR(16)")
        )
        await conn.execute(
            text("ALTER TABLE dialogs ADD COLUMN IF NOT EXISTS contact_avatar_url TEXT")
        )
        await conn.execute(
            text(
                """
                UPDATE dialogs AS d
                SET last_direction = m.direction,
                    last_status = m.status
                FROM (
                    SELECT DISTINCT ON (dialog_id)
                        dialog_id, direction, status
                    FROM messages
                    WHERE deleted_at IS NULL
                    ORDER BY dialog_id, created_at DESC, id DESC
                ) AS m
                WHERE d.id = m.dialog_id
                  AND (d.last_direction IS NULL OR d.last_status IS NULL)
                """
            )
        )
        await conn.execute(
            text("ALTER TABLE templates ADD COLUMN IF NOT EXISTS kind VARCHAR(32) DEFAULT 'general'")
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS template_categories (
                    id SERIAL PRIMARY KEY,
                    name VARCHAR(255) NOT NULL,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    created_by_id INTEGER NOT NULL REFERENCES users(id),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE template_categories "
                "ADD COLUMN IF NOT EXISTS icon VARCHAR(64)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_template_categories_created_by_id "
                "ON template_categories (created_by_id)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE templates ADD COLUMN IF NOT EXISTS category_id "
                "INTEGER REFERENCES template_categories(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_templates_category_id ON templates (category_id)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS appeals (
                    id SERIAL PRIMARY KEY,
                    dialog_id INTEGER NOT NULL REFERENCES dialogs(id) ON DELETE CASCADE,
                    number INTEGER NOT NULL DEFAULT 1,
                    status VARCHAR(16) NOT NULL DEFAULT 'open',
                    opened_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    closed_at TIMESTAMPTZ,
                    closed_by_id INTEGER REFERENCES users(id),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    CONSTRAINT uq_appeal_dialog_number UNIQUE (dialog_id, number)
                )
                """
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_appeals_dialog_id ON appeals (dialog_id)")
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_appeals_status ON appeals (status)")
        )
        await conn.execute(
            text(
                "ALTER TABLE dialogs ADD COLUMN IF NOT EXISTS current_appeal_id "
                "INTEGER REFERENCES appeals(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_dialogs_current_appeal_id "
                "ON dialogs (current_appeal_id)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE messages ADD COLUMN IF NOT EXISTS appeal_id "
                "INTEGER REFERENCES appeals(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_messages_appeal_id ON messages (appeal_id)")
        )
        # Backfill: one open appeal per dialog without current_appeal.
        await conn.execute(
            text(
                """
                INSERT INTO appeals (dialog_id, number, status, opened_at, created_at)
                SELECT d.id, 1, 'open', COALESCE(d.created_at, NOW()), COALESCE(d.created_at, NOW())
                FROM dialogs d
                WHERE d.current_appeal_id IS NULL
                  AND NOT EXISTS (SELECT 1 FROM appeals a WHERE a.dialog_id = d.id)
                """
            )
        )
        await conn.execute(
            text(
                """
                UPDATE dialogs d
                SET current_appeal_id = a.id
                FROM appeals a
                WHERE a.dialog_id = d.id
                  AND a.number = 1
                  AND d.current_appeal_id IS NULL
                """
            )
        )
        await conn.execute(
            text(
                """
                UPDATE messages m
                SET appeal_id = d.current_appeal_id
                FROM dialogs d
                WHERE m.dialog_id = d.id
                  AND m.appeal_id IS NULL
                  AND d.current_appeal_id IS NOT NULL
                """
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS access_role_id "
                "INTEGER REFERENCES access_roles(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_users_access_role_id ON users (access_role_id)")
        )
        await conn.execute(
            text(
                "ALTER TABLE channels ADD COLUMN IF NOT EXISTS department_id "
                "INTEGER REFERENCES departments(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_channels_department_id ON channels (department_id)")
        )
        await conn.execute(
            text(
                "ALTER TABLE dialogs ADD COLUMN IF NOT EXISTS department_id "
                "INTEGER REFERENCES departments(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_dialogs_department_id ON dialogs (department_id)")
        )
        await conn.execute(
            text("ALTER TABLE dialogs ADD COLUMN IF NOT EXISTS contact_phone VARCHAR(64)")
        )
        await conn.execute(
            text(
                "ALTER TABLE messages ADD COLUMN IF NOT EXISTS is_internal "
                "BOOLEAN NOT NULL DEFAULT FALSE"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_messages_is_internal ON messages (is_internal)"
            )
        )
        await conn.execute(text("DROP INDEX IF EXISTS uq_field_def_client_key"))
        await conn.execute(
            text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_field_def_client_global_key
                ON field_definitions (key)
                WHERE scope = 'client' AND department_id IS NULL
                """
            )
        )
        await conn.execute(
            text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_field_def_client_dept_key
                ON field_definitions (department_id, key)
                WHERE scope = 'client' AND department_id IS NOT NULL
                """
            )
        )
        await conn.execute(
            text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_field_def_appeal_dept_key
                ON field_definitions (department_id, key) WHERE scope = 'appeal'
                """
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS field_value_history (
                    id SERIAL PRIMARY KEY,
                    scope VARCHAR(16) NOT NULL,
                    owner_id INTEGER NOT NULL,
                    field_key VARCHAR(64) NOT NULL,
                    old_value TEXT NOT NULL DEFAULT '',
                    new_value TEXT NOT NULL DEFAULT '',
                    changed_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    source VARCHAR(32) NOT NULL DEFAULT 'user',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_field_value_history_owner "
                "ON field_value_history (scope, owner_id, created_at)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE dialogs ADD COLUMN IF NOT EXISTS contact_id "
                "INTEGER REFERENCES contacts(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_dialogs_contact_id ON dialogs (contact_id)")
        )
        await conn.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_messages_dialog_created_id
                ON messages (dialog_id, created_at, id)
                """
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version "
                "INTEGER NOT NULL DEFAULT 0"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS webhook_outbox (
                    id SERIAL PRIMARY KEY,
                    webhook_id INTEGER NOT NULL
                        REFERENCES outbound_webhooks(id) ON DELETE CASCADE,
                    event_type VARCHAR(64) NOT NULL,
                    body_json TEXT NOT NULL,
                    status VARCHAR(16) NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    last_error TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_webhook_outbox_webhook_id "
                "ON webhook_outbox (webhook_id)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_webhook_outbox_status "
                "ON webhook_outbox (status)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_webhook_outbox_pending "
                "ON webhook_outbox (status, next_attempt_at)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS presence_statuses (
                    id SERIAL PRIMARY KEY,
                    name VARCHAR(128) NOT NULL,
                    slug VARCHAR(64) NOT NULL UNIQUE,
                    color VARCHAR(16) NOT NULL DEFAULT '#9ca3af',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    is_system BOOLEAN NOT NULL DEFAULT FALSE,
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    participates_in_routing BOOLEAN NOT NULL DEFAULT FALSE,
                    can_write_chats BOOLEAN NOT NULL DEFAULT TRUE,
                    on_duty BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_presence_statuses_slug "
                "ON presence_statuses (slug)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS presence_status_id "
                "INTEGER REFERENCES presence_statuses(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_users_presence_status_id "
                "ON users (presence_status_id)"
            )
        )
        # Mailing anti-ban / pacing columns
        await conn.execute(
            text(
                "ALTER TABLE mailing_campaigns ADD COLUMN IF NOT EXISTS max_per_hour "
                "INTEGER NOT NULL DEFAULT 30"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_campaigns ADD COLUMN IF NOT EXISTS max_per_day "
                "INTEGER NOT NULL DEFAULT 150"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_campaigns ADD COLUMN IF NOT EXISTS fail_pause_pct "
                "INTEGER NOT NULL DEFAULT 40"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_campaigns ADD COLUMN IF NOT EXISTS quiet_start_hour INTEGER"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_campaigns ADD COLUMN IF NOT EXISTS quiet_end_hour INTEGER"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_campaigns ADD COLUMN IF NOT EXISTS write_to_crm "
                "BOOLEAN NOT NULL DEFAULT TRUE"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_campaign_channels ADD COLUMN IF NOT EXISTS paused_until TIMESTAMPTZ"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_campaign_channels ADD COLUMN IF NOT EXISTS pause_reason TEXT"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_recipients ADD COLUMN IF NOT EXISTS peer_chat_id VARCHAR(64)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_recipients ADD COLUMN IF NOT EXISTS peer_contact_id VARCHAR(64)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_recipients ADD COLUMN IF NOT EXISTS peer_name VARCHAR(255)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_recipients ADD COLUMN IF NOT EXISTS peer_username VARCHAR(255)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_recipients ADD COLUMN IF NOT EXISTS attempts "
                "INTEGER NOT NULL DEFAULT 0"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE mailing_recipients ADD COLUMN IF NOT EXISTS next_attempt_at TIMESTAMPTZ"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_mailing_recipients_next_attempt_at "
                "ON mailing_recipients (next_attempt_at)"
            )
        )
        await conn.execute(
            text("ALTER TABLE templates ADD COLUMN IF NOT EXISTS media_kind VARCHAR(16)")
        )
        await conn.execute(
            text("ALTER TABLE templates ADD COLUMN IF NOT EXISTS media_path VARCHAR(512)")
        )
        await conn.execute(
            text("ALTER TABLE templates ADD COLUMN IF NOT EXISTS media_name VARCHAR(255)")
        )
        await conn.execute(
            text("ALTER TABLE templates ADD COLUMN IF NOT EXISTS mime_type VARCHAR(128)")
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS template_attachments (
                    id SERIAL PRIMARY KEY,
                    template_id INTEGER NOT NULL REFERENCES templates(id) ON DELETE CASCADE,
                    kind VARCHAR(16) NOT NULL DEFAULT 'image',
                    file_name VARCHAR(255) NOT NULL DEFAULT 'image.jpg',
                    mime_type VARCHAR(128),
                    size_bytes INTEGER,
                    storage_path VARCHAR(512) NOT NULL,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_template_attachments_template_id "
                "ON template_attachments (template_id)"
            )
        )
        # Migrate legacy single-media rows into template_attachments once.
        await conn.execute(
            text(
                """
                INSERT INTO template_attachments (
                    template_id, kind, file_name, mime_type, storage_path, sort_order, created_at
                )
                SELECT
                    t.id,
                    COALESCE(t.media_kind, 'image'),
                    COALESCE(t.media_name, 'image.jpg'),
                    t.mime_type,
                    t.media_path,
                    0,
                    COALESCE(t.created_at, NOW())
                FROM templates t
                WHERE t.media_path IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM template_attachments a WHERE a.template_id = t.id
                  )
                """
            )
        )
        # Contacts: call outcomes (create_all won't ALTER existing contacts table).
        await conn.execute(
            text("ALTER TABLE contacts ADD COLUMN IF NOT EXISTS last_outcome VARCHAR(32)")
        )
        await conn.execute(
            text("ALTER TABLE contacts ADD COLUMN IF NOT EXISTS last_outcome_at TIMESTAMPTZ")
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_contacts_last_outcome ON contacts (last_outcome)")
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS contact_call_results (
                    id SERIAL PRIMARY KEY,
                    contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
                    author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    outcome VARCHAR(32) NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_contact_call_results_contact_id "
                "ON contact_call_results (contact_id)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_contact_call_results_author_id "
                "ON contact_call_results (author_id)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_contact_call_results_outcome "
                "ON contact_call_results (outcome)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS fleet_sync_state (
                    id INTEGER PRIMARY KEY,
                    client_id VARCHAR(255) NOT NULL DEFAULT '',
                    park_id VARCHAR(64) NOT NULL DEFAULT '',
                    api_key_enc TEXT,
                    sync_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                    interval_sec INTEGER NOT NULL DEFAULT 3600,
                    work_statuses VARCHAR(128) NOT NULL DEFAULT 'working,not_working',
                    last_started_at TIMESTAMPTZ,
                    last_finished_at TIMESTAMPTZ,
                    last_ok BOOLEAN,
                    last_fetched INTEGER NOT NULL DEFAULT 0,
                    last_created INTEGER NOT NULL DEFAULT 0,
                    last_updated INTEGER NOT NULL DEFAULT 0,
                    last_skipped INTEGER NOT NULL DEFAULT 0,
                    last_purged INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE fleet_sync_state ADD COLUMN IF NOT EXISTS client_id "
                "VARCHAR(255) NOT NULL DEFAULT ''"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE fleet_sync_state ADD COLUMN IF NOT EXISTS park_id "
                "VARCHAR(64) NOT NULL DEFAULT ''"
            )
        )
        await conn.execute(
            text("ALTER TABLE fleet_sync_state ADD COLUMN IF NOT EXISTS api_key_enc TEXT")
        )
        await conn.execute(
            text(
                "ALTER TABLE contacts ADD COLUMN IF NOT EXISTS department_id "
                "INTEGER REFERENCES departments(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_contacts_department_id ON contacts (department_id)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS appeal_statuses (
                    id SERIAL PRIMARY KEY,
                    name VARCHAR(128) NOT NULL,
                    slug VARCHAR(64) NOT NULL UNIQUE,
                    color VARCHAR(16) NOT NULL DEFAULT '#9ca3af',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    is_system BOOLEAN NOT NULL DEFAULT FALSE,
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    is_terminal BOOLEAN NOT NULL DEFAULT FALSE,
                    needs_callback BOOLEAN NOT NULL DEFAULT FALSE,
                    counts_as_open BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_appeal_statuses_slug ON appeal_statuses (slug)")
        )
        await conn.execute(
            text(
                "ALTER TABLE appeals ADD COLUMN IF NOT EXISTS contact_id "
                "INTEGER REFERENCES contacts(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_appeals_contact_id ON appeals (contact_id)")
        )
        await conn.execute(
            text(
                "ALTER TABLE appeals ADD COLUMN IF NOT EXISTS status_id "
                "INTEGER REFERENCES appeal_statuses(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_appeals_status_id ON appeals (status_id)")
        )
        await conn.execute(text("ALTER TABLE appeals ALTER COLUMN dialog_id DROP NOT NULL"))
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_dialogs_assignee_last_at "
                "ON dialogs (assignee_id, last_at DESC)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_dialogs_department_last_at "
                "ON dialogs (department_id, last_at DESC)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_dialogs_assignee_id ON dialogs (assignee_id)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS system_news (
                    id SERIAL PRIMARY KEY,
                    title VARCHAR(255) NOT NULL,
                    body TEXT NOT NULL,
                    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    published_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_system_news_published_at "
                "ON system_news (published_at)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_system_news_created_by_id "
                "ON system_news (created_by_id)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS system_news_reads (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    news_id INTEGER NOT NULL REFERENCES system_news(id) ON DELETE CASCADE,
                    read_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    CONSTRAINT uq_system_news_read_user_news UNIQUE (user_id, news_id)
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_system_news_reads_user_id "
                "ON system_news_reads (user_id)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS channel_events (
                    id SERIAL PRIMARY KEY,
                    channel_id INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
                    level VARCHAR(16) NOT NULL DEFAULT 'info',
                    kind VARCHAR(32) NOT NULL,
                    message TEXT NOT NULL DEFAULT '',
                    detail TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_channel_events_channel_created "
                "ON channel_events (channel_id, created_at)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_channel_events_created_at "
                "ON channel_events (created_at)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_channel_events_kind ON channel_events (kind)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS dispatcher_rule_groups (
                    id SERIAL PRIMARY KEY,
                    name VARCHAR(255) NOT NULL,
                    active BOOLEAN NOT NULL DEFAULT TRUE,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS dispatcher_rules (
                    id SERIAL PRIMARY KEY,
                    group_id INTEGER NOT NULL REFERENCES dispatcher_rule_groups(id) ON DELETE CASCADE,
                    name VARCHAR(255) NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    active BOOLEAN NOT NULL DEFAULT TRUE,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    trigger VARCHAR(64) NOT NULL,
                    conditions_json TEXT NOT NULL DEFAULT '[]',
                    actions_json TEXT NOT NULL DEFAULT '[]',
                    last_applied_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_dispatcher_rules_group_id "
                "ON dispatcher_rules (group_id)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_dispatcher_rules_trigger "
                "ON dispatcher_rules (trigger)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS dispatcher_rule_runs (
                    id SERIAL PRIMARY KEY,
                    rule_id INTEGER NOT NULL REFERENCES dispatcher_rules(id) ON DELETE CASCADE,
                    appeal_id INTEGER NOT NULL REFERENCES appeals(id) ON DELETE CASCADE,
                    dialog_id INTEGER REFERENCES dialogs(id) ON DELETE SET NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    CONSTRAINT uq_dispatcher_rule_appeal UNIQUE (rule_id, appeal_id)
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_dispatcher_rule_runs_rule_id "
                "ON dispatcher_rule_runs (rule_id)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_dispatcher_rule_runs_appeal_id "
                "ON dispatcher_rule_runs (appeal_id)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS kb_folders (
                    id SERIAL PRIMARY KEY,
                    parent_id INTEGER REFERENCES kb_folders(id) ON DELETE CASCADE,
                    title VARCHAR(255) NOT NULL DEFAULT '',
                    icon VARCHAR(64),
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_kb_folders_parent_id ON kb_folders (parent_id)")
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS kb_articles (
                    id SERIAL PRIMARY KEY,
                    folder_id INTEGER NOT NULL REFERENCES kb_folders(id) ON DELETE CASCADE,
                    title VARCHAR(255) NOT NULL DEFAULT '',
                    slug VARCHAR(255) NOT NULL,
                    body_html TEXT NOT NULL DEFAULT '',
                    is_published BOOLEAN NOT NULL DEFAULT TRUE,
                    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    CONSTRAINT uq_kb_articles_slug UNIQUE (slug)
                )
                """
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_kb_articles_folder_id ON kb_articles (folder_id)")
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_kb_articles_slug ON kb_articles (slug)")
        )
        await conn.execute(
            text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS send_mode "
                "VARCHAR(16) NOT NULL DEFAULT 'ctrl_enter'"
            )
        )
        await conn.execute(
            text("ALTER TABLE messages ADD COLUMN IF NOT EXISTS delivery_error TEXT")
        )
        await conn.execute(
            text(
                "ALTER TABLE messages ADD COLUMN IF NOT EXISTS is_ai "
                "BOOLEAN NOT NULL DEFAULT FALSE"
            )
        )
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_messages_is_ai ON messages (is_ai)")
        )
        await conn.execute(
            text(
                "ALTER TABLE dialogs ADD COLUMN IF NOT EXISTS ai_paused "
                "BOOLEAN NOT NULL DEFAULT FALSE"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE kb_folders ADD COLUMN IF NOT EXISTS department_id "
                "INTEGER REFERENCES departments(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_kb_folders_department_id "
                "ON kb_folders (department_id)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ai_global_settings (
                    id INTEGER PRIMARY KEY,
                    enabled BOOLEAN NOT NULL DEFAULT FALSE,
                    client_id VARCHAR(255) NOT NULL DEFAULT '',
                    client_secret_enc TEXT,
                    scope VARCHAR(128) NOT NULL DEFAULT 'GIGACHAT_API_PERS',
                    auth_url VARCHAR(512) NOT NULL DEFAULT 'https://ngw.devices.sberbank.ru:9443/api/v2/oauth',
                    api_base VARCHAR(512) NOT NULL DEFAULT 'https://gigachat.devices.sberbank.ru/api/v1',
                    default_model VARCHAR(128) NOT NULL DEFAULT 'GigaChat',
                    verify_ssl BOOLEAN NOT NULL DEFAULT TRUE,
                    temperature VARCHAR(16) NOT NULL DEFAULT '0.3',
                    max_tokens INTEGER NOT NULL DEFAULT 512,
                    repetition_penalty VARCHAR(16) NOT NULL DEFAULT '1.0',
                    max_reply_words INTEGER NOT NULL DEFAULT 150,
                    require_rag_for_auto BOOLEAN NOT NULL DEFAULT TRUE,
                    use_kb_articles BOOLEAN NOT NULL DEFAULT TRUE,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE ai_global_settings ADD COLUMN IF NOT EXISTS temperature "
                "VARCHAR(16) NOT NULL DEFAULT '0.3'"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE ai_global_settings ADD COLUMN IF NOT EXISTS max_tokens "
                "INTEGER NOT NULL DEFAULT 512"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE ai_global_settings ADD COLUMN IF NOT EXISTS repetition_penalty "
                "VARCHAR(16) NOT NULL DEFAULT '1.0'"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE ai_global_settings ADD COLUMN IF NOT EXISTS max_reply_words "
                "INTEGER NOT NULL DEFAULT 150"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE ai_global_settings ADD COLUMN IF NOT EXISTS require_rag_for_auto "
                "BOOLEAN NOT NULL DEFAULT TRUE"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE ai_global_settings ADD COLUMN IF NOT EXISTS use_kb_articles "
                "BOOLEAN NOT NULL DEFAULT TRUE"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ai_department_profiles (
                    id SERIAL PRIMARY KEY,
                    department_id INTEGER NOT NULL UNIQUE REFERENCES departments(id) ON DELETE CASCADE,
                    enabled BOOLEAN NOT NULL DEFAULT FALSE,
                    mode VARCHAR(16) NOT NULL DEFAULT 'hybrid',
                    system_prompt TEXT NOT NULL DEFAULT '',
                    auto_confidence_min INTEGER NOT NULL DEFAULT 55,
                    max_auto_replies_per_dialog INTEGER NOT NULL DEFAULT 10,
                    gigachat_model VARCHAR(128) NOT NULL DEFAULT 'GigaChat',
                    primary_intents TEXT NOT NULL DEFAULT 'faq,status,hours,greeting,thanks',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_ai_department_profiles_department_id "
                "ON ai_department_profiles (department_id)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ai_suggestions (
                    id SERIAL PRIMARY KEY,
                    dialog_id INTEGER NOT NULL REFERENCES dialogs(id) ON DELETE CASCADE,
                    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
                    department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
                    status VARCHAR(16) NOT NULL DEFAULT 'pending',
                    draft_text TEXT NOT NULL DEFAULT '',
                    confidence INTEGER NOT NULL DEFAULT 0,
                    intent VARCHAR(64),
                    category VARCHAR(32),
                    needs_human BOOLEAN NOT NULL DEFAULT TRUE,
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    raw_response_json TEXT,
                    auto_sent_message_id INTEGER REFERENCES messages(id) ON DELETE SET NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    resolved_at TIMESTAMPTZ,
                    resolved_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_ai_suggestions_dialog_id ON ai_suggestions (dialog_id)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_ai_suggestions_message_id ON ai_suggestions (message_id)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_ai_suggestions_dialog_status "
                "ON ai_suggestions (dialog_id, status)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE ai_suggestions ADD COLUMN IF NOT EXISTS category VARCHAR(32)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_ai_suggestions_category "
                "ON ai_suggestions (category)"
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ai_learning_examples (
                    id SERIAL PRIMARY KEY,
                    department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE CASCADE,
                    dialog_id INTEGER REFERENCES dialogs(id) ON DELETE SET NULL,
                    suggestion_id INTEGER REFERENCES ai_suggestions(id) ON DELETE SET NULL,
                    user_question TEXT NOT NULL DEFAULT '',
                    operator_answer TEXT NOT NULL DEFAULT '',
                    source VARCHAR(16) NOT NULL DEFAULT 'learned',
                    quality VARCHAR(16) NOT NULL DEFAULT 'accepted',
                    status VARCHAR(16) NOT NULL DEFAULT 'pending_review',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    reviewed_at TIMESTAMPTZ,
                    reviewed_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_ai_learning_examples_department_id "
                "ON ai_learning_examples (department_id)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_ai_learning_examples_status "
                "ON ai_learning_examples (status)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE ai_learning_examples ADD COLUMN IF NOT EXISTS "
                "source VARCHAR(16) NOT NULL DEFAULT 'learned'"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_ai_learning_examples_source "
                "ON ai_learning_examples (source)"
            )
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Without REDIS_URL: single-process mode (in-memory hub + local background workers).
    # With REDIS_URL: WS/widget fan-out via pub/sub; only the Redis leader runs pollers/mailing/outbox.
    settings = get_settings()
    from app.config import validate_runtime_settings

    validate_runtime_settings(settings)
    mode = "redis multi-worker" if settings.redis_enabled else "single-worker"
    logger.info("Starting %s (%s)", settings.app_name, mode)
    try:
        from app.integrations.telegram_proxy import log_telegram_proxy_status

        await log_telegram_proxy_status()
    except Exception:
        logger.exception("Telegram proxy health check failed")
    await ensure_schema()
    try:
        from app.push import get_vapid_keys

        get_vapid_keys()
        logger.info("Web Push VAPID public key ready")
    except Exception:
        logger.exception("Web Push VAPID init failed — phone shade push disabled until fixed")
    async with SessionLocal() as session:
        await seed_database(session)

    if settings.redis_enabled:
        try:
            from app.redisutil import get_redis

            await get_redis()
        except Exception:
            logger.exception("REDIS_URL set but Redis is unreachable — aborting start")
            raise

    from app.integrations.webchat.visitor_hub import visitor_hub
    from app.integrations.yandex_fleet.worker import worker as fleet_sync_worker
    from app.leader import BackgroundLeader
    from app.mailing.worker import worker as mailing_worker
    from app.realtime.hub import hub
    from app.realtime.webhooks import worker as webhook_outbox_worker
    from app.redisutil import close_redis

    adapters = [get_adapter(t) for t in list_transports()]
    workers_running = {"value": False}

    async def start_background() -> None:
        if workers_running["value"]:
            return
        for adapter in adapters:
            try:
                await adapter.start_worker()
            except Exception:
                logger.exception("Failed to start worker for %s", adapter.transport)
        mailing_worker.start()
        webhook_outbox_worker.start()
        fleet_sync_worker.start()
        try:
            from app.ai.worker import worker as ai_worker

            ai_worker.start()
        except Exception:
            logger.exception("Failed to start AI worker")
        workers_running["value"] = True
        logger.info("Background workers started (leader)")

    async def stop_background() -> None:
        if not workers_running["value"]:
            return
        try:
            from app.realtime.webhooks import close_webhook_client

            await close_webhook_client()
        except Exception:
            logger.exception("Failed to close webhook HTTP client")
        try:
            await webhook_outbox_worker.stop()
        except Exception:
            logger.exception("Failed to stop webhook outbox worker")
        try:
            await mailing_worker.stop()
        except Exception:
            logger.exception("Failed to stop mailing worker")
        try:
            await fleet_sync_worker.stop()
        except Exception:
            logger.exception("Failed to stop fleet sync worker")
        try:
            from app.ai.worker import worker as ai_worker

            await ai_worker.stop()
        except Exception:
            logger.exception("Failed to stop AI worker")
        for adapter in reversed(adapters):
            try:
                await adapter.stop_worker()
            except Exception:
                logger.exception("Failed to stop worker for %s", adapter.transport)
        workers_running["value"] = False
        logger.info("Background workers stopped")

    await hub.start_pubsub()
    await visitor_hub.start_pubsub()

    leader = BackgroundLeader(on_start=start_background, on_stop=stop_background)
    leader.start()
    app.state.bg_leader = leader
    app.state.redis_enabled = settings.redis_enabled
    try:
        yield
    finally:
        try:
            await leader.stop()
        except Exception:
            logger.exception("Failed to stop leader elector")
        try:
            await visitor_hub.stop_pubsub()
        except Exception:
            logger.exception("Failed to stop widget pubsub")
        try:
            await hub.stop_pubsub()
        except Exception:
            logger.exception("Failed to stop chats pubsub")
        if workers_running["value"]:
            try:
                await stop_background()
            except Exception:
                logger.exception("Failed to stop background workers on shutdown")
        try:
            await close_redis()
        except Exception:
            logger.exception("Failed to close Redis")
        await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def widget_cors(request, call_next):
        """Allow any Origin for public widget API (Bearer token, no cookies)."""
        if not request.url.path.startswith("/api/widget"):
            return await call_next(request)
        origin = request.headers.get("origin") or "*"
        if request.method == "OPTIONS":
            from starlette.responses import Response

            return Response(
                status_code=204,
                headers={
                    "Access-Control-Allow-Origin": origin,
                    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                    "Access-Control-Allow-Headers": "Authorization, Content-Type, Origin",
                    "Access-Control-Max-Age": "86400",
                    "Vary": "Origin",
                },
            )
        response = await call_next(request)
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        return response

    app.include_router(api_router)

    @app.get("/health")
    async def health() -> JSONResponse:
        payload: dict = {
            "status": "ok",
            "db": "ok",
            "redis": "disabled",
            "bg_leader": None,
            "mode": "single-worker",
        }
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception as exc:
            logger.exception("Health check DB failed")
            return JSONResponse(
                {
                    "status": "degraded",
                    "db": "error",
                    "redis": payload["redis"],
                    "detail": str(exc)[:200],
                },
                status_code=503,
            )

        if getattr(app.state, "redis_enabled", False):
            payload["mode"] = "redis multi-worker"
            try:
                from app.redisutil import get_redis

                r = await get_redis()
                if r is None:
                    payload["redis"] = "error"
                    payload["status"] = "degraded"
                else:
                    await r.ping()
                    payload["redis"] = "ok"
            except Exception as exc:
                logger.exception("Health check Redis failed")
                payload["redis"] = "error"
                payload["status"] = "degraded"
                payload["redis_detail"] = str(exc)[:200]

        leader = getattr(app.state, "bg_leader", None)
        if leader is not None:
            payload["bg_leader"] = bool(leader.is_leader)

        try:
            from app.integrations.max_personal.runtime import runtime as max_runtime

            payload["max_personal"] = await max_runtime.readiness_snapshot()
        except Exception as exc:
            logger.exception("Health check max_personal failed")
            payload["max_personal"] = {
                "expected": 0,
                "ready": 0,
                "ok": False,
                "error": str(exc)[:200],
            }

        status_code = 200 if payload["status"] == "ok" else 503
        return JSONResponse(payload, status_code=status_code)

    return app


app = create_app()

