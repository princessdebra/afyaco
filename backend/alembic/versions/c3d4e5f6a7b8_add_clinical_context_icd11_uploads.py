"""add member allergies/conditions, icd11 codes, diagnoses, uploaded files

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-10-29 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, Sequence[str], None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # SQLAlchemy's Enum column type stores the Python enum MEMBER NAME
    # (uppercase) by default — matches this codebase's established convention.
    allergy_severity = postgresql.ENUM('MILD', 'MODERATE', 'SEVERE', name='allergy_severity', create_type=False)
    allergy_severity.create(op.get_bind(), checkfirst=True)
    condition_status = postgresql.ENUM('ACTIVE', 'RESOLVED', name='condition_status', create_type=False)
    condition_status.create(op.get_bind(), checkfirst=True)
    diagnosis_status = postgresql.ENUM('CONFIRMED', 'PROVISIONAL', 'DIFFERENTIAL', 'RULED_OUT', name='diagnosis_status', create_type=False)
    diagnosis_status.create(op.get_bind(), checkfirst=True)

    op.create_table(
        'member_allergies',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id'), nullable=False),
        sa.Column('member_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('substance', sa.String(length=255), nullable=False),
        sa.Column('reaction', sa.String(length=255), nullable=True),
        sa.Column('severity', allergy_severity, nullable=False),
        sa.Column('confirmed', sa.Boolean(), nullable=False),
    )
    op.create_index('ix_member_allergies_tenant_id', 'member_allergies', ['tenant_id'])
    op.create_index('ix_member_allergies_member_id', 'member_allergies', ['member_id'])

    op.create_table(
        'member_conditions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id'), nullable=False),
        sa.Column('member_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('status', condition_status, nullable=False),
    )
    op.create_index('ix_member_conditions_tenant_id', 'member_conditions', ['tenant_id'])
    op.create_index('ix_member_conditions_member_id', 'member_conditions', ['member_id'])

    op.create_table(
        'icd11_codes',
        sa.Column('code', sa.String(length=16), primary_key=True),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('chapter', sa.String(length=128), nullable=False),
    )

    op.create_table(
        'diagnoses',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id'), nullable=False),
        sa.Column('consultation_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('consultations.id'), nullable=False),
        sa.Column('member_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('icd_code', sa.String(length=16), nullable=False),
        sa.Column('icd_title', sa.String(length=255), nullable=False),
        sa.Column('status', diagnosis_status, nullable=False),
        sa.Column('is_primary', sa.Boolean(), nullable=False),
        sa.Column('clinical_rationale', sa.Text(), nullable=True),
        sa.Column('diagnosed_by_user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
    )
    op.create_index('ix_diagnoses_tenant_id', 'diagnoses', ['tenant_id'])
    op.create_index('ix_diagnoses_consultation_id', 'diagnoses', ['consultation_id'])
    op.create_index('ix_diagnoses_member_id', 'diagnoses', ['member_id'])

    op.create_table(
        'uploaded_files',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id'), nullable=False),
        sa.Column('owner_user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('content_type', sa.String(length=128), nullable=False),
        sa.Column('byte_size', sa.Integer(), nullable=False),
        sa.Column('disk_path', sa.String(length=512), nullable=False),
        sa.Column('original_filename', sa.String(length=255), nullable=True),
    )
    op.create_index('ix_uploaded_files_tenant_id', 'uploaded_files', ['tenant_id'])
    op.create_index('ix_uploaded_files_owner_user_id', 'uploaded_files', ['owner_user_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_uploaded_files_owner_user_id', table_name='uploaded_files')
    op.drop_index('ix_uploaded_files_tenant_id', table_name='uploaded_files')
    op.drop_table('uploaded_files')

    op.drop_index('ix_diagnoses_member_id', table_name='diagnoses')
    op.drop_index('ix_diagnoses_consultation_id', table_name='diagnoses')
    op.drop_index('ix_diagnoses_tenant_id', table_name='diagnoses')
    op.drop_table('diagnoses')

    op.drop_table('icd11_codes')

    op.drop_index('ix_member_conditions_member_id', table_name='member_conditions')
    op.drop_index('ix_member_conditions_tenant_id', table_name='member_conditions')
    op.drop_table('member_conditions')

    op.drop_index('ix_member_allergies_member_id', table_name='member_allergies')
    op.drop_index('ix_member_allergies_tenant_id', table_name='member_allergies')
    op.drop_table('member_allergies')

    postgresql.ENUM(name='diagnosis_status').drop(op.get_bind())
    postgresql.ENUM(name='condition_status').drop(op.get_bind())
    postgresql.ENUM(name='allergy_severity').drop(op.get_bind())
