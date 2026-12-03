"""Add local supermarkets, brochures, brochure_offers, and offer_matches tables

Revision ID: 0002_supermarket_deals
Revises: 0001_initial_schema
Create Date: 2026-12-03 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_supermarket_deals"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "local_supermarkets",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("osm_id", sa.String(length=64), nullable=True),
        sa.Column("chain", sa.String(length=64), nullable=False),
        sa.Column("chain_label", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("address", sa.String(length=255), nullable=True),
        sa.Column("postal_code", sa.String(length=16), nullable=True),
        sa.Column("city", sa.String(length=128), nullable=True),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        sa.Column("distance_km", sa.Float(), nullable=False),
        sa.Column("drive_minutes", sa.Float(), nullable=False),
        sa.Column("distance_source", sa.String(length=32), nullable=False),
        sa.Column("estimated_shop_minutes", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("osm_id"),
    )
    op.create_index("ix_local_supermarkets_osm_id", "local_supermarkets", ["osm_id"], unique=True)
    op.create_index("ix_local_supermarkets_chain", "local_supermarkets", ["chain"], unique=False)

    op.create_table(
        "brochures",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("external_id", sa.String(length=128), nullable=False),
        sa.Column("chain", sa.String(length=64), nullable=False),
        sa.Column("chain_label", sa.String(length=128), nullable=False),
        sa.Column("supermarket_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("source_provider", sa.String(length=32), nullable=False),
        sa.Column("viewer_url", sa.String(length=512), nullable=True),
        sa.Column("cover_image_url", sa.String(length=512), nullable=True),
        sa.Column("offer_count", sa.Integer(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["supermarket_id"], ["local_supermarkets.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("external_id"),
    )
    op.create_index("ix_brochures_external_id", "brochures", ["external_id"], unique=True)
    op.create_index("ix_brochures_chain", "brochures", ["chain"], unique=False)

    op.create_table(
        "brochure_offers",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("brochure_id", sa.Integer(), nullable=False),
        sa.Column("external_id", sa.String(length=128), nullable=False),
        sa.Column("chain", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("brand", sa.String(length=128), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(length=128), nullable=True),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column("regular_price_cents", sa.Integer(), nullable=True),
        sa.Column("unit_price_text", sa.String(length=128), nullable=True),
        sa.Column("normalized_unit", sa.String(length=16), nullable=True),
        sa.Column("normalized_price_cents_per_unit", sa.Integer(), nullable=True),
        sa.Column("pack_weight_g", sa.Float(), nullable=True),
        sa.Column("requires_app", sa.Boolean(), nullable=False),
        sa.Column("app_condition", sa.String(length=128), nullable=True),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("image_url", sa.String(length=512), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["brochure_id"], ["brochures.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_brochure_offers_brochure_id", "brochure_offers", ["brochure_id"], unique=False)
    op.create_index("ix_brochure_offers_external_id", "brochure_offers", ["external_id"], unique=False)
    op.create_index("ix_brochure_offers_chain", "brochure_offers", ["chain"], unique=False)

    op.create_table(
        "offer_matches",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("offer_id", sa.Integer(), nullable=False),
        sa.Column("picnic_id", sa.String(length=64), nullable=False),
        sa.Column("match_type", sa.String(length=32), nullable=False),
        sa.Column("match_source", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("picnic_ref_price_cents", sa.Integer(), nullable=False),
        sa.Column("picnic_unit_price_cents", sa.Integer(), nullable=True),
        sa.Column("estimated_savings_cents", sa.Integer(), nullable=False),
        sa.Column("savings_pct", sa.Float(), nullable=False),
        sa.Column("habit_weight", sa.Float(), nullable=False),
        sa.Column("in_live_cart", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("dismissed", sa.Boolean(), nullable=False),
        sa.Column("matched_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["offer_id"], ["brochure_offers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["picnic_id"], ["products.picnic_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_offer_matches_offer_id", "offer_matches", ["offer_id"], unique=False)
    op.create_index("ix_offer_matches_picnic_id", "offer_matches", ["picnic_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_offer_matches_picnic_id", table_name="offer_matches")
    op.drop_index("ix_offer_matches_offer_id", table_name="offer_matches")
    op.drop_table("offer_matches")

    op.drop_index("ix_brochure_offers_chain", table_name="brochure_offers")
    op.drop_index("ix_brochure_offers_external_id", table_name="brochure_offers")
    op.drop_index("ix_brochure_offers_brochure_id", table_name="brochure_offers")
    op.drop_table("brochure_offers")

    op.drop_index("ix_brochures_chain", table_name="brochures")
    op.drop_index("ix_brochures_external_id", table_name="brochures")
    op.drop_table("brochures")

    op.drop_index("ix_local_supermarkets_chain", table_name="local_supermarkets")
    op.drop_index("ix_local_supermarkets_osm_id", table_name="local_supermarkets")
    op.drop_table("local_supermarkets")
