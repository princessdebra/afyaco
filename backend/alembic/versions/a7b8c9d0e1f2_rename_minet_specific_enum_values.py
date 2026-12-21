"""rename insurer-specific enum values to tenant-neutral names

MINET_OPS and MINET_ASSISTED baked one specific insurer client's name into
enums shared by every insurer tenant on this platform (Jubilee, Old Mutual,
Minet, etc.) — this renames them to generic equivalents. ALTER TYPE ...
RENAME VALUE only changes the label; every existing row keeps its meaning
with no data migration needed.

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-11-09 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a7b8c9d0e1f2'
down_revision: Union[str, Sequence[str], None] = 'f6a7b8c9d0e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("ALTER TYPE user_role RENAME VALUE 'MINET_OPS' TO 'INSURER_OPS'")
    op.execute("ALTER TYPE integration_level RENAME VALUE 'MINET_ASSISTED' TO 'INSURER_ASSISTED'")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("ALTER TYPE user_role RENAME VALUE 'INSURER_OPS' TO 'MINET_OPS'")
    op.execute("ALTER TYPE integration_level RENAME VALUE 'INSURER_ASSISTED' TO 'MINET_ASSISTED'")
