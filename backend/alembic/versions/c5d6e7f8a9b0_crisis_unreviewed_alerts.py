"""crisis flags: unreviewed-alert counter

Revision ID: c5d6e7f8a9b0
Revises: b4c5d6e7f8a9
Create Date: 2026-11-19 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c5d6e7f8a9b0'
down_revision: Union[str, Sequence[str], None] = 'b4c5d6e7f8a9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('crisis_flags', sa.Column('unreviewed_alerts', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('crisis_flags', 'unreviewed_alerts')
