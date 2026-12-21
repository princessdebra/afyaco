"""replace demo icd11_codes table with real WHO MMS schema

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-10-29 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, Sequence[str], None] = 'c3d4e5f6a7b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # The old table held 35 hand-recalled demo codes, not real data — safe
    # to drop outright. Diagnosis.icd_code/icd_title are plain denormalized
    # strings with no FK to this table, so nothing cascades.
    op.drop_table('icd11_codes')

    op.create_table(
        'icd11_codes',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('code', sa.String(length=16), nullable=False),
        sa.Column('release', sa.String(length=16), nullable=False),
        sa.Column('title', sa.String(length=500), nullable=False),
        sa.Column('definition', sa.Text(), nullable=True),
        sa.Column('chapter', sa.String(length=255), nullable=False),
        sa.Column('class_kind', sa.String(length=32), nullable=False),
        sa.Column('entity_uri', sa.String(length=500), nullable=False, unique=True),
        sa.Column('parent_uri', sa.String(length=500), nullable=True),
        sa.UniqueConstraint('code', 'release', name='uq_icd11_code_release'),
    )
    op.create_index('ix_icd11_codes_code', 'icd11_codes', ['code'])
    op.create_index('ix_icd11_codes_release', 'icd11_codes', ['release'])
    op.create_index('ix_icd11_codes_entity_uri', 'icd11_codes', ['entity_uri'], unique=True)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('icd11_codes')
    op.create_table(
        'icd11_codes',
        sa.Column('code', sa.String(length=16), primary_key=True),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('chapter', sa.String(length=128), nullable=False),
    )
