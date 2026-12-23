"""Record top-of-book liquidity separately from five-cent aggregate depth."""
import sqlalchemy as sa
from alembic import op

revision = "8b734dcd1190"
down_revision = "1f675f74dc27"
branch_labels = None
depends_on = None
COLUMNS = ("up_top_usd", "down_top_usd", "up_bid_shares", "down_bid_shares")


def upgrade():
    for name in COLUMNS:
        op.add_column("market_snapshots", sa.Column(name, sa.Numeric(18, 6), nullable=True))


def downgrade():
    for name in reversed(COLUMNS):
        op.drop_column("market_snapshots", name)
