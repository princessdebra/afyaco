"""nutrition foods (verified per-100g lookup table)

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-11-10 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c9d0e1f2a3b4'
down_revision: Union[str, Sequence[str], None] = 'b8c9d0e1f2a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'nutrition_foods',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('search_key', sa.String(160), nullable=False),
        sa.Column('description', sa.String(255), nullable=False),
        sa.Column('source', sa.String(64), nullable=False),
        sa.Column('source_ref', sa.String(64), nullable=True),
        sa.Column('kcal_100g', sa.Float(), nullable=False),
        sa.Column('protein_100g', sa.Float(), nullable=True),
        sa.Column('carbs_100g', sa.Float(), nullable=True),
        sa.Column('fat_100g', sa.Float(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_nutrition_foods_search_key', 'nutrition_foods', ['search_key'], unique=True)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('nutrition_foods')
