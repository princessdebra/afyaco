"""wellbeing challenges and points ledger

Revision ID: a3b4c5d6e7f8
Revises: f2a3b4c5d6e7
Create Date: 2026-11-19 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'a3b4c5d6e7f8'
down_revision: Union[str, Sequence[str], None] = 'f2a3b4c5d6e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)


def _base():
    return [
        sa.Column('id', UUID, primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def _tenant():
    return sa.Column('tenant_id', UUID, sa.ForeignKey('tenants.id'), nullable=False, index=True)


def upgrade() -> None:
    op.create_table(
        'wellbeing_challenges', *_base(), _tenant(),
        sa.Column('code', sa.String(60), nullable=False),
        sa.Column('title', sa.String(160), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('area', sa.String(40), nullable=False),
        sa.Column('tracking', sa.String(20), nullable=False),
        sa.Column('duration_days', sa.Integer(), nullable=False),
        sa.Column('target_days', sa.Integer(), nullable=False),
        sa.Column('safety_notes', sa.JSON(), nullable=True),
        sa.Column('approval_status', sa.String(20), nullable=False, server_default='draft'),
        sa.Column('reviewed_by', sa.String(160), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('tenant_id', 'code', name='uq_wellbeing_challenge_code'),
    )
    op.create_table(
        'member_challenges', *_base(), _tenant(),
        sa.Column('member_id', UUID, sa.ForeignKey('members.id'), nullable=False, index=True),
        sa.Column('challenge_id', UUID, sa.ForeignKey('wellbeing_challenges.id'), nullable=False, index=True),
        sa.Column('status', sa.String(20), nullable=False, server_default='active'),
        sa.Column('start_date', sa.DateTime(timezone=True), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        'member_challenge_logs', *_base(), _tenant(),
        sa.Column('member_challenge_id', UUID, sa.ForeignKey('member_challenges.id'), nullable=False, index=True),
        sa.Column('day', sa.String(10), nullable=False),
        sa.Column('source', sa.String(20), nullable=False),
        sa.UniqueConstraint('member_challenge_id', 'day', name='uq_challenge_log_day'),
    )
    op.create_table(
        'points_ledger', *_base(), _tenant(),
        sa.Column('member_id', UUID, sa.ForeignKey('members.id'), nullable=False, index=True),
        sa.Column('points', sa.Integer(), nullable=False),
        sa.Column('reason', sa.String(40), nullable=False),
        sa.Column('dedupe_key', sa.String(160), nullable=False),
        sa.UniqueConstraint('dedupe_key', name='uq_points_dedupe'),
    )


def downgrade() -> None:
    for t in ('points_ledger', 'member_challenge_logs', 'member_challenges', 'wellbeing_challenges'):
        op.drop_table(t)
