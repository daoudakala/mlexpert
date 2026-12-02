"""Un seul journal d'à-nouveaux par entreprise : « À nouveau (AN) ».

Avant : le journal par défaut s'appelait « Report à nouveau (RAN) » et la
génération des à-nouveaux créait EN PLUS un journal « AN » quand elle ne le
trouvait pas par son code — d'où deux journaux de même rôle.

Pour chaque entreprise ayant au moins un journal de type `a_nouveaux` :
  1. on garde un journal cible (celui de code « AN » s'il existe, sinon le
     premier) ;
  2. toutes les écritures (et toute autre table qui pointe vers un journal) des
     autres journaux d'à-nouveaux sont rattachées à la cible ;
  3. les autres journaux sont supprimés ;
  4. la cible devient « AN » / « À nouveau ».
Les numéros d'écriture déjà attribués (ex. RAN-2027-00001) ne sont pas modifiés.

Non réversible : sauvegarder la base avant.

Revision ID: f7c9d1e3a459
Revises: e6b8c0d2f348
"""

from alembic import op

revision = "f7c9d1e3a459"
down_revision = "e6b8c0d2f348"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        DECLARE
            ent uuid;
            cible uuid;
            autre uuid;
            fk record;
        BEGIN
            FOR ent IN
                SELECT DISTINCT entreprise_id FROM journaux WHERE type_journal = 'a_nouveaux'
            LOOP
                SELECT id INTO cible
                FROM journaux
                WHERE entreprise_id = ent AND type_journal = 'a_nouveaux'
                ORDER BY (code = 'AN') DESC, code
                LIMIT 1;

                FOR autre IN
                    SELECT id FROM journaux
                    WHERE entreprise_id = ent AND type_journal = 'a_nouveaux' AND id <> cible
                LOOP
                    -- Toute table (écritures, modèles, récurrentes…) qui référence un journal.
                    FOR fk IN
                        SELECT c.conrelid::regclass::text AS tbl, a.attname AS col
                        FROM pg_constraint c
                        JOIN pg_attribute a
                          ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
                        WHERE c.contype = 'f' AND c.confrelid = 'journaux'::regclass
                    LOOP
                        EXECUTE format('UPDATE %s SET %I = $1 WHERE %I = $2', fk.tbl, fk.col, fk.col)
                            USING cible, autre;
                    END LOOP;
                    DELETE FROM journaux WHERE id = autre;
                END LOOP;

                -- La cible devient « AN » (sauf si un autre journal, d'un autre type,
                -- porte déjà ce code : on ne casse alors pas l'unicité).
                IF NOT EXISTS (
                    SELECT 1 FROM journaux
                    WHERE entreprise_id = ent AND code = 'AN' AND id <> cible
                ) THEN
                    UPDATE journaux SET code = 'AN', libelle = 'À nouveau' WHERE id = cible;
                END IF;
            END LOOP;
        END $$;
        """
    )


def downgrade() -> None:
    # Fusion de données : non réversible.
    pass