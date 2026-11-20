"""Join the published develop and upstream migration heads without schema changes."""

revision = "0058_merge_develop_main"
down_revision = ("0053_merge_develop_main", "0057_coordination_workers")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
