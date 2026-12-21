"""wellness chatbot: conversations, messages, docs, crisis flags

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-11-09 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f6a7b8c9d0e1'
down_revision: Union[str, Sequence[str], None] = 'e5f6a7b8c9d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Not auto-detected by autogenerate — enum value additions never are.
    op.execute("ALTER TYPE notification_type ADD VALUE IF NOT EXISTS 'WELLNESS_CRISIS'")

    op.add_column('users', sa.Column('wellness_consent_at', sa.DateTime(timezone=True), nullable=True))

    # create_type=False: the type is created explicitly below; without this,
    # op.create_table()'s own enum handling tries to CREATE TYPE again for
    # any column using it and fails with "already exists".
    wellness_conversation_status = postgresql.ENUM(
        'ACTIVE', 'CRISIS_FLAGGED', 'CLOSED', name='wellness_conversation_status', create_type=False
    )
    wellness_conversation_status.create(op.get_bind())
    wellness_message_role = postgresql.ENUM(
        'MEMBER', 'ASSISTANT', 'SYSTEM', name='wellness_message_role', create_type=False
    )
    wellness_message_role.create(op.get_bind())
    wellness_doc_category = postgresql.ENUM(
        'PLATFORM_HELP', 'WELLNESS_GENERAL', name='wellness_doc_category', create_type=False
    )
    wellness_doc_category.create(op.get_bind())

    op.create_table(
        'wellness_conversations',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id'), nullable=False),
        sa.Column('member_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('status', wellness_conversation_status, nullable=False),
        sa.Column('consent_captured_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('title', sa.String(length=255), nullable=True),
    )
    op.create_index('ix_wellness_conversations_tenant_id', 'wellness_conversations', ['tenant_id'])
    op.create_index('ix_wellness_conversations_member_id', 'wellness_conversations', ['member_id'])

    op.create_table(
        'wellness_messages',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id'), nullable=False),
        sa.Column(
            'conversation_id', postgresql.UUID(as_uuid=True),
            sa.ForeignKey('wellness_conversations.id'), nullable=False,
        ),
        sa.Column('role', wellness_message_role, nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('tool_calls', sa.JSON(), nullable=True),
    )
    op.create_index('ix_wellness_messages_tenant_id', 'wellness_messages', ['tenant_id'])
    op.create_index('ix_wellness_messages_conversation_id', 'wellness_messages', ['conversation_id'])

    op.create_table(
        'wellness_docs',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id'), nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('category', wellness_doc_category, nullable=False),
        sa.Column('embedding', sa.JSON(), nullable=True),
    )
    op.create_index('ix_wellness_docs_tenant_id', 'wellness_docs', ['tenant_id'])

    op.create_table(
        'crisis_flags',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id'), nullable=False),
        sa.Column(
            'conversation_id', postgresql.UUID(as_uuid=True),
            sa.ForeignKey('wellness_conversations.id'), nullable=False,
        ),
        sa.Column('member_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('flagged_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('acknowledged_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('acknowledged_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_crisis_flags_tenant_id', 'crisis_flags', ['tenant_id'])
    op.create_index('ix_crisis_flags_conversation_id', 'crisis_flags', ['conversation_id'])
    op.create_index('ix_crisis_flags_member_id', 'crisis_flags', ['member_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('crisis_flags')
    op.drop_table('wellness_docs')
    op.drop_table('wellness_messages')
    op.drop_table('wellness_conversations')
    op.execute("DROP TYPE wellness_doc_category")
    op.execute("DROP TYPE wellness_message_role")
    op.execute("DROP TYPE wellness_conversation_status")
    op.drop_column('users', 'wellness_consent_at')
    # Postgres has no DROP VALUE for enums; not worth rebuilding the type
    # for a downgrade path that's unlikely to run.
