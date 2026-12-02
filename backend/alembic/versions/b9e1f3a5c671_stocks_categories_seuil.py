"""Stocks : catégories d'articles (comptes saisis une fois) et seuil d'alerte.

- table `categories_article` : nom, compte de stock (classe 3), compte de
  variation (contrepartie des écritures automatiques de mouvement) ;
- `articles.categorie_id` (nullable : articles existants conservés) ;
- `articles.seuil_alerte` (0 = pas d'alerte) pour le statut « Stock bas ».

Revision ID: b9e1f3a5c671
Revises: a8d0e2f4b560
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b9e1f3a5c671"
down_revision = "a8d0e2f4b560"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "categories_article",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("entreprise_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("entreprises.id", ondelete="CASCADE"), nullable=False),
        sa.Column("nom", sa.String(100), nullable=False),
        sa.Column("compte_stock_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("comptes.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("compte_variation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("comptes.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("actif", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("entreprise_id", "nom", name="uq_categories_article_entreprise_id_nom"),
    )
    op.create_index("ix_categories_article_entreprise_id", "categories_article", ["entreprise_id"])
    op.create_index("ix_categories_article_compte_stock_id", "categories_article", ["compte_stock_id"])

    op.add_column("articles", sa.Column("categorie_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_articles_categorie_id", "articles", "categories_article", ["categorie_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_articles_categorie_id", "articles", ["categorie_id"])
    op.add_column(
        "articles", sa.Column("seuil_alerte", sa.Numeric(14, 3), nullable=False, server_default="0")
    )
    op.create_check_constraint("ck_articles_seuil_alerte_positif", "articles", "seuil_alerte >= 0")


def downgrade() -> None:
    op.drop_constraint("ck_articles_seuil_alerte_positif", "articles", type_="check")
    op.drop_column("articles", "seuil_alerte")
    op.drop_index("ix_articles_categorie_id", table_name="articles")
    op.drop_constraint("fk_articles_categorie_id", "articles", type_="foreignkey")
    op.drop_column("articles", "categorie_id")
    op.drop_table("categories_article")