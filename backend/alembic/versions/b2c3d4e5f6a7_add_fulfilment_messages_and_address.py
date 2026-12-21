"""add fulfilment_messages table and delivery_address

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-10-29 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('fulfilment_orders', sa.Column('delivery_address', sa.String(length=500), nullable=True))

    # SQLAlchemy's Enum column type stores the Python enum MEMBER NAME by
    # default (not .value) — matches this codebase's existing convention
    # (see chat_sender_role: 'MEMBER', 'CLINICIAN', not lowercase).
    fulfilment_sender_role = postgresql.ENUM('MEMBER', 'PROVIDER_STAFF', name='fulfilment_sender_role', create_type=False)
    fulfilment_sender_role.create(op.get_bind(), checkfirst=True)

    op.create_table(
        'fulfilment_messages',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id'), nullable=False),
        sa.Column('fulfilment_order_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('fulfilment_orders.id'), nullable=False),
        sa.Column('sender_user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('sender_role', fulfilment_sender_role, nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_fulfilment_messages_tenant_id', 'fulfilment_messages', ['tenant_id'])
    op.create_index('ix_fulfilment_messages_fulfilment_order_id', 'fulfilment_messages', ['fulfilment_order_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_fulfilment_messages_fulfilment_order_id', table_name='fulfilment_messages')
    op.drop_index('ix_fulfilment_messages_tenant_id', table_name='fulfilment_messages')
    op.drop_table('fulfilment_messages')
    postgresql.ENUM(name='fulfilment_sender_role').drop(op.get_bind())
    op.drop_column('fulfilment_orders', 'delivery_address')
