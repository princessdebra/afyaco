"""wellbeing engagement: reminders consent, journeys, durable job queue, support escalation

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-11-19 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'f2a3b4c5d6e7'
down_revision: Union[str, Sequence[str], None] = 'e1f2a3b4c5d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)


def _base():
    return [
        sa.Column('id', UUID, primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.execute("ALTER TYPE notification_type ADD VALUE IF NOT EXISTS 'WELLNESS_REMINDER'")
    op.add_column('member_wellbeing_profiles', sa.Column('reminders_consent_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('member_wellbeing_profiles', sa.Column('reminder_hour', sa.Integer(), server_default='8', nullable=False))
    op.add_column('human_support_requests', sa.Column('escalated_at', sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        'wellbeing_journeys', *_base(),
        sa.Column('tenant_id', UUID, sa.ForeignKey('tenants.id'), nullable=False, index=True),
        sa.Column('member_id', UUID, sa.ForeignKey('members.id'), nullable=False, index=True),
        sa.Column('code', sa.String(40), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='active'),
        sa.Column('start_date', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        'engagement_jobs', *_base(),
        sa.Column('tenant_id', UUID, sa.ForeignKey('tenants.id'), nullable=False, index=True),
        sa.Column('member_id', UUID, sa.ForeignKey('members.id'), nullable=True, index=True),
        sa.Column('kind', sa.String(40), nullable=False),
        sa.Column('run_at', sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column('status', sa.String(20), nullable=False, server_default='pending', index=True),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('payload', sa.JSON(), nullable=True),
        sa.Column('dedupe_key', sa.String(160), nullable=False),
        sa.Column('executed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_error', sa.String(300), nullable=True),
        sa.UniqueConstraint('dedupe_key', name='uq_engagement_job_dedupe'),
    )


def downgrade() -> None:
    op.drop_table('engagement_jobs')
    op.drop_table('wellbeing_journeys')
    op.drop_column('human_support_requests', 'escalated_at')
    op.drop_column('member_wellbeing_profiles', 'reminder_hour')
    op.drop_column('member_wellbeing_profiles', 'reminders_consent_at')
    # Postgres cannot drop a single enum value; WELLNESS_REMINDER stays in notification_type.
