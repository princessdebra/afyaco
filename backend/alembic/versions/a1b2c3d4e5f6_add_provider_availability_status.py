"""add provider availability_status

Revision ID: a1b2c3d4e5f6
Revises: 8c6bd1917fc7
Create Date: 2026-10-29 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = '8c6bd1917fc7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'providers',
        sa.Column('availability_status', sa.String(length=16), nullable=False, server_default='available'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('providers', 'availability_status')
