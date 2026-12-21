"""behaviour-change features: microstep reflection, challenge pause/resume, intentions, weekly reflection

Revision ID: e7f8a9b0c1d2
Revises: d6e7f8a9b0c1
Create Date: 2026-11-19 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'e7f8a9b0c1d2'
down_revision: Union[str, Sequence[str], None] = 'd6e7f8a9b0c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.add_column('member_interventions', sa.Column('feedback_rating', sa.String(20), nullable=True))
    op.add_column('member_challenges', sa.Column('paused_at', sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        'microstep_intentions',
        sa.Column('id', UUID, primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('tenant_id', UUID, sa.ForeignKey('tenants.id'), nullable=False, index=True),
        sa.Column('member_id', UUID, sa.ForeignKey('members.id'), nullable=False, index=True),
        sa.Column('intervention_id', UUID, sa.ForeignKey('wellbeing_interventions.id'), nullable=False, index=True),
        sa.Column('frequency', sa.String(120), nullable=False),
        sa.Column('preferred_time', sa.String(80), nullable=True),
        sa.Column('status', sa.String(20), nullable=False, server_default='active'),
        sa.UniqueConstraint('tenant_id', 'member_id', 'intervention_id', name='uq_intention_member_step'),
    )

    op.create_table(
        'weekly_reflections',
        sa.Column('id', UUID, primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('tenant_id', UUID, sa.ForeignKey('tenants.id'), nullable=False, index=True),
        sa.Column('member_id', UUID, sa.ForeignKey('members.id'), nullable=False, index=True),
        sa.Column('week_start', sa.String(10), nullable=False),
        sa.Column('went_well', sa.String(600), nullable=True),
        sa.Column('found_difficult', sa.String(600), nullable=True),
        sa.Column('focus_next', sa.String(600), nullable=True),
        sa.Column('skipped', sa.Boolean(), nullable=False, server_default='false'),
        sa.UniqueConstraint('tenant_id', 'member_id', 'week_start', name='uq_reflection_member_week'),
    )


def downgrade() -> None:
    op.drop_table('weekly_reflections')
    op.drop_table('microstep_intentions')
    op.drop_column('member_challenges', 'paused_at')
    op.drop_column('member_interventions', 'feedback_rating')
