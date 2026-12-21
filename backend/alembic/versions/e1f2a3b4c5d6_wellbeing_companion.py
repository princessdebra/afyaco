"""wellbeing companion: profile, goals, check-ins, microsteps, human support, crisis responders

Revision ID: e1f2a3b4c5d6
Revises: c9d0e1f2a3b4
Create Date: 2026-11-19 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'e1f2a3b4c5d6'
down_revision: Union[str, Sequence[str], None] = 'c9d0e1f2a3b4'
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
    op.execute("ALTER TYPE notification_type ADD VALUE IF NOT EXISTS 'WELLNESS_SUPPORT'")
    op.add_column('users', sa.Column('crisis_responder', sa.Boolean(), server_default='false', nullable=False))

    op.create_table(
        'member_wellbeing_profiles', *_base(),
        sa.Column('tenant_id', UUID, sa.ForeignKey('tenants.id'), nullable=False, index=True),
        sa.Column('member_id', UUID, sa.ForeignKey('members.id'), nullable=False, index=True),
        sa.Column('profiling_consent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('preferred_language', sa.String(20), nullable=True),
        sa.Column('communication_preference', sa.String(120), nullable=True),
        sa.Column('preferred_activities', sa.JSON(), nullable=True),
        sa.UniqueConstraint('tenant_id', 'member_id', name='uq_wellbeing_profile_member'),
    )
    op.create_table(
        'wellbeing_goals', *_base(),
        sa.Column('tenant_id', UUID, sa.ForeignKey('tenants.id'), nullable=False, index=True),
        sa.Column('member_id', UUID, sa.ForeignKey('members.id'), nullable=False, index=True),
        sa.Column('area', sa.String(40), nullable=False),
        sa.Column('note', sa.String(255), nullable=True),
        sa.Column('status', sa.String(20), nullable=False, server_default='active'),
    )
    op.create_table(
        'wellbeing_checkins', *_base(),
        sa.Column('tenant_id', UUID, sa.ForeignKey('tenants.id'), nullable=False, index=True),
        sa.Column('member_id', UUID, sa.ForeignKey('members.id'), nullable=False, index=True),
        sa.Column('mood', sa.Integer(), nullable=False),
        sa.Column('energy', sa.Integer(), nullable=False),
        sa.Column('sleep', sa.Integer(), nullable=False),
        sa.Column('note', sa.String(500), nullable=True),
    )
    op.create_table(
        'wellbeing_interventions', *_base(),
        sa.Column('tenant_id', UUID, sa.ForeignKey('tenants.id'), nullable=False, index=True),
        sa.Column('code', sa.String(60), nullable=False),
        sa.Column('category', sa.String(40), nullable=False),
        sa.Column('title', sa.String(160), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('duration_minutes', sa.Integer(), nullable=False, server_default='5'),
        sa.Column('difficulty', sa.String(20), nullable=False, server_default='easy'),
        sa.Column('language', sa.String(10), nullable=False, server_default='en'),
        sa.Column('follow_up_question', sa.String(255), nullable=True),
        sa.Column('safety_notes', sa.JSON(), nullable=True),
        sa.Column('approval_status', sa.String(20), nullable=False, server_default='draft'),
        sa.Column('reviewed_by', sa.String(160), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('tenant_id', 'code', name='uq_wellbeing_intervention_code'),
    )
    op.create_table(
        'member_interventions', *_base(),
        sa.Column('tenant_id', UUID, sa.ForeignKey('tenants.id'), nullable=False, index=True),
        sa.Column('member_id', UUID, sa.ForeignKey('members.id'), nullable=False, index=True),
        sa.Column('intervention_id', UUID, sa.ForeignKey('wellbeing_interventions.id'), nullable=False, index=True),
        sa.Column('status', sa.String(20), nullable=False, server_default='suggested'),
        sa.Column('helpful', sa.Boolean(), nullable=True),
        sa.Column('feedback', sa.String(500), nullable=True),
        sa.Column('responded_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        'human_support_requests', *_base(),
        sa.Column('tenant_id', UUID, sa.ForeignKey('tenants.id'), nullable=False, index=True),
        sa.Column('member_id', UUID, sa.ForeignKey('members.id'), nullable=False, index=True),
        sa.Column('conversation_id', UUID, sa.ForeignKey('wellness_conversations.id'), nullable=True),
        sa.Column('urgency', sa.String(20), nullable=False, server_default='routine'),
        sa.Column('reason', sa.String(500), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='open'),
        sa.Column('due_by', sa.DateTime(timezone=True), nullable=False),
        sa.Column('accepted_by', UUID, sa.ForeignKey('users.id'), nullable=True),
        sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    for t in ('human_support_requests', 'member_interventions', 'wellbeing_interventions',
              'wellbeing_checkins', 'wellbeing_goals', 'member_wellbeing_profiles'):
        op.drop_table(t)
    op.drop_column('users', 'crisis_responder')
    # Postgres cannot drop a single enum value; WELLNESS_SUPPORT stays in notification_type.
