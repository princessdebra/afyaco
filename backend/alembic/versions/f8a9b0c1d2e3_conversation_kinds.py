"""wellness conversations: separate threads by kind

Revision ID: f8a9b0c1d2e3
Revises: e7f8a9b0c1d2
Create Date: 2026-11-19 23:59:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f8a9b0c1d2e3'
down_revision: Union[str, Sequence[str], None] = 'e7f8a9b0c1d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Existing conversations are the member's own chat, so they stay "general".
    op.add_column('wellness_conversations', sa.Column('kind', sa.String(20), server_default='general', nullable=False))
    op.create_index('ix_wellness_conversations_kind', 'wellness_conversations', ['kind'])


def downgrade() -> None:
    op.drop_index('ix_wellness_conversations_kind', table_name='wellness_conversations')
    op.drop_column('wellness_conversations', 'kind')
