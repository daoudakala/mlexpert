"""Paie V6 : logo de l'entreprise pour l'en-tête du bulletin.

Ajoute `parametres_paie.logo` (image encodée en URL de données « data:image/…;base64,… »,
nulle tant qu'aucun logo n'est envoyé).

Revision ID: e3f5a7b9d124
Revises: d2e4f6a8c013
"""

import sqlalchemy as sa
from alembic import op

revision = "e3f5a7b9d124"
down_revision = "d2e4f6a8c013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("parametres_paie", sa.Column("logo", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("parametres_paie", "logo")