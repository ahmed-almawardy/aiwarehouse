"""Publish per-recipient notifications and owner-scoped conversation changes.

The realtime WebSocket resolves these compact events into actual authorized
snapshots/messages; clients do not poll REST endpoints after an event.
"""
from alembic import op
import sqlalchemy as sa

revision = "20261122_0009"
down_revision = "20261122_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text(r"""
        CREATE OR REPLACE FUNCTION aiwarehouse_publish_recipient_notification_event()
        RETURNS TRIGGER AS $$
        BEGIN
            PERFORM pg_notify(
                'aiwarehouse_dashboard_events',
                json_build_object(
                    'entity', 'admin_notifications',
                    'operation', TG_OP,
                    'audience', 'recipient',
                    'recipient_user_id', NEW.recipient_user_id,
                    'notification_id', NEW.id,
                    'committed_at', transaction_timestamp()
                )::text
            );
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """))
    # asyncpg executes prepared statements and rejects multiple SQL commands
    # in one statement. Keep each DDL operation in its own op.execute call.
    op.execute(sa.text(
        "DROP TRIGGER IF EXISTS trg_aiwarehouse_realtime_notification_insert ON admin_notifications"
    ))
    op.execute(sa.text("""
        CREATE TRIGGER trg_aiwarehouse_realtime_notification_insert
        AFTER INSERT ON admin_notifications
        FOR EACH ROW EXECUTE FUNCTION aiwarehouse_publish_recipient_notification_event()
    """))

    op.execute(sa.text(r"""
        CREATE OR REPLACE FUNCTION aiwarehouse_publish_conversation_event()
        RETURNS TRIGGER AS $$
        DECLARE
            conversation_key UUID;
            owner_key UUID;
            message_key UUID;
        BEGIN
            IF TG_TABLE_NAME = 'chat_messages' THEN
                conversation_key := CASE WHEN TG_OP = 'DELETE' THEN OLD.conversation_id ELSE NEW.conversation_id END;
                message_key := CASE WHEN TG_OP = 'DELETE' THEN OLD.id ELSE NEW.id END;
                SELECT owner_user_id INTO owner_key FROM conversations WHERE id = conversation_key;
            ELSE
                conversation_key := CASE WHEN TG_OP = 'DELETE' THEN OLD.id ELSE NEW.id END;
                owner_key := CASE WHEN TG_OP = 'DELETE' THEN OLD.owner_user_id ELSE NEW.owner_user_id END;
                message_key := NULL;
            END IF;

            IF owner_key IS NOT NULL THEN
                PERFORM pg_notify(
                    'aiwarehouse_dashboard_events',
                    json_build_object(
                        'entity', 'conversation',
                        'operation', TG_OP,
                        'audience', 'owner',
                        'owner_user_id', owner_key,
                        'conversation_id', conversation_key,
                        'message_id', message_key,
                        'committed_at', transaction_timestamp()
                    )::text
                );
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
    """))
    op.execute(sa.text(
        "DROP TRIGGER IF EXISTS trg_aiwarehouse_realtime_chat_message ON chat_messages"
    ))
    op.execute(sa.text("""
        CREATE TRIGGER trg_aiwarehouse_realtime_chat_message
        AFTER INSERT OR UPDATE OR DELETE ON chat_messages
        FOR EACH ROW EXECUTE FUNCTION aiwarehouse_publish_conversation_event()
    """))
    op.execute(sa.text(
        "DROP TRIGGER IF EXISTS trg_aiwarehouse_realtime_conversation ON conversations"
    ))
    op.execute(sa.text("""
        CREATE TRIGGER trg_aiwarehouse_realtime_conversation
        AFTER INSERT OR UPDATE OR DELETE ON conversations
        FOR EACH ROW EXECUTE FUNCTION aiwarehouse_publish_conversation_event()
    """))


def downgrade() -> None:
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_realtime_chat_message ON chat_messages"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_realtime_conversation ON conversations"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS aiwarehouse_publish_conversation_event()"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_realtime_notification_insert ON admin_notifications"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS aiwarehouse_publish_recipient_notification_event()"))
