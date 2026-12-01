"""Plan comptable : fusion des comptes d'entreprise en doublon du référentiel.

Cas traité : un compte propre à une entreprise (entreprise_id non nul) porte
le même numéro qu'un compte du référentiel global (entreprise_id nul) —
typiquement un plan importé à la main AVANT la migration « plan comptable par
défaut », qui a ensuite inséré les mêmes numéros dans le global.

Pour chaque doublon :
  1. les drapeaux lettrable / collectif sont repris sur le compte global
     (« ou » logique : rien de ce qu'avait paramétré l'entreprise ne se perd) ;
  2. TOUTES les références vers le compte d'entreprise (lignes d'écriture,
     tiers, immobilisations, journaux, comptes enfants…, détectées dans le
     catalogue PostgreSQL) sont repointées vers le compte global ;
  3. le compte d'entreprise en doublon est supprimé.

Les comptes d'entreprise qui n'existent pas dans le global ne sont pas
touchés. Opération non réversible (le downgrade ne fait rien) ; sans effet
sur une base qui n'a pas de doublon.

Revision ID: d5a7b9c1e237
Revises: c4f6a8b0d126
"""

import sqlalchemy as sa
from alembic import op

revision = "d5a7b9c1e237"
down_revision = "c4f6a8b0d126"
branch_labels = None
depends_on = None

FUSION_DOUBLONS = """
DO $$
DECLARE
    fk RECORD;
    nb integer;
BEGIN
    CREATE TEMP TABLE _map_comptes_doublons ON COMMIT DROP AS
        SELECT e.id AS ancien_id, g.id AS global_id
        FROM comptes e
        JOIN comptes g ON g.numero = e.numero AND g.entreprise_id IS NULL
        WHERE e.entreprise_id IS NOT NULL;

    SELECT count(*) INTO nb FROM _map_comptes_doublons;
    IF nb = 0 THEN
        RETURN;
    END IF;

    UPDATE comptes g
    SET lettrable = g.lettrable OR f.lettrable OR f.est_collectif,
        est_collectif = g.est_collectif OR f.est_collectif
    FROM (
        SELECT m.global_id,
               bool_or(c.lettrable) AS lettrable,
               bool_or(c.est_collectif) AS est_collectif
        FROM _map_comptes_doublons m
        JOIN comptes c ON c.id = m.ancien_id
        GROUP BY m.global_id
    ) f
    WHERE g.id = f.global_id;

    FOR fk IN
        SELECT c.conrelid::regclass::text AS tbl, a.attname AS col
        FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
        WHERE c.contype = 'f'
          AND c.confrelid = 'comptes'::regclass
          AND array_length(c.conkey, 1) = 1
    LOOP
        EXECUTE format(
            'UPDATE %s t SET %I = m.global_id FROM _map_comptes_doublons m WHERE t.%I = m.ancien_id',
            fk.tbl, fk.col, fk.col
        );
    END LOOP;

    DELETE FROM comptes WHERE id IN (SELECT ancien_id FROM _map_comptes_doublons);
    RAISE NOTICE 'Plan comptable : % compte(s) en doublon fusionné(s) dans le référentiel.', nb;
END
$$;
"""


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(sa.text(FUSION_DOUBLONS))


def downgrade() -> None:
    # Fusion irréversible : les doublons supprimés ne sont pas recréés.
    pass