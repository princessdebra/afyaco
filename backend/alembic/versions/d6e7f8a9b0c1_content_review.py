"""content review workflow: review areas, versions, challenge day plans

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0
Create Date: 2026-11-19 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'd6e7f8a9b0c1'
down_revision: Union[str, Sequence[str], None] = 'c5d6e7f8a9b0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.add_column('users', sa.Column('content_review_areas', sa.JSON(), nullable=True))

    op.add_column('wellbeing_interventions', sa.Column('duration_label', sa.String(40), nullable=True))
    for table in ('wellbeing_interventions', 'wellbeing_challenges'):
        op.add_column(table, sa.Column('required_reviews', sa.JSON(), nullable=True))
        op.add_column(table, sa.Column('version', sa.Integer(), server_default='1', nullable=False))
        op.add_column(table, sa.Column('next_review_date', sa.DateTime(timezone=True), nullable=True))

    op.add_column('wellbeing_challenges', sa.Column('intro', sa.Text(), nullable=True))
    op.add_column('wellbeing_challenges', sa.Column('daily_plan', sa.JSON(), nullable=True))
    op.add_column('wellbeing_challenges', sa.Column('difficulty', sa.String(20), nullable=True))
    op.add_column('wellbeing_challenges', sa.Column('badge', sa.String(80), nullable=True))
    op.add_column('wellbeing_challenges', sa.Column('review_note', sa.Text(), nullable=True))

    op.create_table(
        'content_reviews',
        sa.Column('id', UUID, primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('tenant_id', UUID, sa.ForeignKey('tenants.id'), nullable=False, index=True),
        sa.Column('item_type', sa.String(20), nullable=False, index=True),
        sa.Column('item_id', UUID, nullable=False, index=True),
        sa.Column('item_version', sa.Integer(), nullable=False),
        sa.Column('area', sa.String(20), nullable=False),
        sa.Column('decision', sa.String(20), nullable=False),
        sa.Column('comments', sa.Text(), nullable=True),
        sa.Column('reviewer_user_id', UUID, sa.ForeignKey('users.id'), nullable=False),
        sa.Column('reviewer_name', sa.String(160), nullable=False),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('next_review_date', sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table('content_reviews')
    for col in ('review_note', 'badge', 'difficulty', 'daily_plan', 'intro'):
        op.drop_column('wellbeing_challenges', col)
    for table in ('wellbeing_interventions', 'wellbeing_challenges'):
        for col in ('next_review_date', 'version', 'required_reviews'):
            op.drop_column(table, col)
    op.drop_column('wellbeing_interventions', 'duration_label')
    op.drop_column('users', 'content_review_areas')
