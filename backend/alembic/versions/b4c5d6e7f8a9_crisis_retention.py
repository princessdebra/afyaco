"""crisis transcript retention: purge marker and legal hold

Revision ID: b4c5d6e7f8a9
Revises: a3b4c5d6e7f8
Create Date: 2026-11-19 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b4c5d6e7f8a9'
down_revision: Union[str, Sequence[str], None] = 'a3b4c5d6e7f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('crisis_flags', sa.Column('transcript_purged_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('crisis_flags', sa.Column('legal_hold', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('crisis_flags', sa.Column('legal_hold_reason', sa.String(300), nullable=True))


def downgrade() -> None:
    op.drop_column('crisis_flags', 'legal_hold_reason')
    op.drop_column('crisis_flags', 'legal_hold')
    op.drop_column('crisis_flags', 'transcript_purged_at')
