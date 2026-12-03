"""Modèles du module paie.

Portée volontairement limitée à ce premier passage (voir l'échange qui a
précédé ce fichier) : aucune formule fiscale ou sociale n'est codée en
dur (pas de taux CNPS, pas de barème ITS) — tous les montants d'un
bulletin sont SAISIS par le comptable, le service ne fait que les
totaliser. Les règles de calcul précises pourront s'ajouter plus tard,
une fois confirmées, sans remettre en cause ce schéma.

Mise à jour lors de la passe de consolidation comptable (génération
d'écritures depuis `immobilisations`/`paie`/`stocks`) : la note de tête
de fichier annonçait que l'affectation des comptes se ferait "au niveau
de la génération de l'écriture de paie" — c'est ce que fait maintenant
`RubriquePaie.compte_comptable_id` (nullable : une rubrique existante
sans compte reste utilisable pour saisir des bulletins, seule la
génération d'écriture l'exige). `BulletinPaie.ecriture_id` (nullable,
`SET NULL`) suit le même principe que `LigneAmortissement.ecriture_id`
dans `immobilisations` : `None` tant que le bulletin validé n'a pas
d'écriture postée.

Quatre tables :

- `Employe` : la fiche salarié. Volontairement SANS compte comptable
  rattaché — contrairement à `CompteBancaire`/`Immobilisation`, la paie
  poste en pratique sur des comptes de charges partagés (661 "salaires",
  431 "CNPS"...), pas un compte par employé ; leur affectation se fera au
  niveau de la génération de l'écriture de paie, hors de la portée de ce
  premier passage (voir la note de tête de fichier de `service.py`).
- `RubriquePaie` : le référentiel des éléments constitutifs d'un
  bulletin (salaire de base, prime de transport, retenue CNPS...), propre
  à chaque entreprise (contrairement au plan comptable, pas de
  référentiel partagé — le cahier ne le demande pas). `type_rubrique`
  (`gain`/`retenue`) détermine si son montant s'ajoute au brut ou aux
  retenues ; le signe n'est donc jamais saisi sur la ligne elle-même
  (`LigneBulletin.montant` reste toujours positif).
- `BulletinPaie` : l'en-tête, pour un employé et une période (mois en
  pratique, mais les deux dates bornent une période quelconque, comme
  `Exercice.date_debut`/`date_fin`). Statuts `brouillon`/`valide`, sur le
  même principe d'immuabilité que `Ecriture` : une fois validé, un
  bulletin ne se modifie plus (voir `service.py`).
- `LigneBulletin` : le détail. Pas de `HorodatageMixin` (comme
  `LigneEcriture`) : une ligne vit et meurt avec son bulletin.
"""

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.base import Base
from app.shared.mixins import EntrepriseMixin, HorodatageMixin, IdentifiantMixin


class StatutEmploye(StrEnum):
    ACTIF = "actif"
    INACTIF = "inactif"


class TypeRubriquePaie(StrEnum):
    GAIN = "gain"
    RETENUE = "retenue"


class StatutBulletin(StrEnum):
    BROUILLON = "brouillon"
    VALIDE = "valide"


class Employe(IdentifiantMixin, HorodatageMixin, EntrepriseMixin, Base):
    __tablename__ = "employes"
    __table_args__ = (
        UniqueConstraint("entreprise_id", "matricule"),
        CheckConstraint("salaire_base > 0", name="salaire_base_positif"),
        CheckConstraint(
            "date_sortie IS NULL OR date_sortie >= date_embauche", name="dates_coherentes"
        ),
        CheckConstraint("statut IN ('actif', 'inactif')", name="statut_valide"),
    )

    matricule: Mapped[str] = mapped_column(String(30), nullable=False)
    nom: Mapped[str] = mapped_column(String(100), nullable=False)
    prenom: Mapped[str] = mapped_column(String(100), nullable=False)
    poste: Mapped[str | None] = mapped_column(String(150), nullable=True)
    date_embauche: Mapped[date] = mapped_column(Date, nullable=False)
    date_sortie: Mapped[date | None] = mapped_column(Date, nullable=True)
    salaire_base: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    statut: Mapped[str] = mapped_column(String(20), nullable=False, default=StatutEmploye.ACTIF.value)


class RubriquePaie(IdentifiantMixin, HorodatageMixin, EntrepriseMixin, Base):
    __tablename__ = "rubriques_paie"
    __table_args__ = (
        UniqueConstraint("entreprise_id", "code"),
        CheckConstraint("type_rubrique IN ('gain', 'retenue')", name="type_valide"),
    )

    code: Mapped[str] = mapped_column(String(30), nullable=False)
    libelle: Mapped[str] = mapped_column(String(150), nullable=False)
    type_rubrique: Mapped[str] = mapped_column(String(20), nullable=False)
    actif: Mapped[bool] = mapped_column(nullable=False, default=True)
    # Nullable : voir la note de tête de fichier — seule la génération
    # d'écriture (`ServicePaie.generer_ecriture_bulletin`) l'exige.
    compte_comptable_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("comptes.id", ondelete="RESTRICT"), nullable=True, index=True
    )


class ParametresPaie(IdentifiantMixin, HorodatageMixin, EntrepriseMixin, Base):
    """Taux, plafonds, barème ITS et réductions pour charges de famille,
    propres à l'entreprise (une seule ligne par entreprise). Rien n'est codé
    en dur dans le moteur de calcul : voir `calcul.py`. Les valeurs par
    défaut y sont un simple point de départ, à confirmer avec le comptable."""

    __tablename__ = "parametres_paie"
    __table_args__ = (UniqueConstraint("entreprise_id"),)

    cnps_retraite_salarie: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    plafond_retraite: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    cnps_retraite_employeur: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    prestations_familiales: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    maternite: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    accident_travail: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    plafond_pf_maternite_at: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    plafond_exoneration_transport: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    part_patronale_is: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    taxe_apprentissage: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    taxe_formation_continue: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    # [{"jusqu_a": "75000" | null, "taux": "16"}, ...] dans l'ordre croissant.
    bareme_its: Mapped[list] = mapped_column(JSONB, nullable=False)
    # {"2": "11000", ...} : réduction d'ITS par nombre de parts.
    reduction_parts: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # V6 : logo de l'en-tête du bulletin, en URL de données (data:image/...;base64,...).
    logo: Mapped[str | None] = mapped_column(Text, nullable=True)


class BulletinPaie(IdentifiantMixin, HorodatageMixin, EntrepriseMixin, Base):
    __tablename__ = "bulletins_paie"
    __table_args__ = (
        # V6 : un seul bulletin ACTIF par employé et par période. Un bulletin
        # annulé (corrigé par un bulletin inverse) et le bulletin inverse
        # lui-même n'entrent pas dans l'unicité : on peut donc ressaisir un
        # bulletin corrigé sur la même période.
        Index(
            "uq_bulletins_paie_actif",
            "employe_id",
            "periode_debut",
            "periode_fin",
            unique=True,
            postgresql_where=text("bulletin_origine_id IS NULL AND est_annule = false"),
        ),
        CheckConstraint("periode_fin > periode_debut", name="periode_coherente"),
        CheckConstraint("statut IN ('brouillon', 'valide')", name="statut_valide"),
        CheckConstraint("salaire_brut >= 0", name="salaire_brut_positif"),
        CheckConstraint("total_retenues >= 0", name="total_retenues_positif"),
    )

    employe_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employes.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    exercice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("exercices.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    periode_debut: Mapped[date] = mapped_column(Date, nullable=False)
    periode_fin: Mapped[date] = mapped_column(Date, nullable=False)
    statut: Mapped[str] = mapped_column(
        String(20), nullable=False, default=StatutBulletin.BROUILLON.value
    )
    # Totaux calculés par le service à partir des lignes (voir
    # `ServicePaie._recalculer_totaux`) — jamais saisis directement.
    salaire_brut: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    total_retenues: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    net_a_payer: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    # Charges patronales (information : elles ne figurent pas dans
    # l'écriture de paie générée) et copie FIGÉE du calcul détaillé
    # (paramètres utilisés, lignes) pour les bulletins issus du calcul
    # automatique ; nuls pour les bulletins saisis à la main.
    charges_employeur: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    calcul: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Renseigné une fois le bulletin validé comptabilisé (voir la note de
    # tête de fichier) — jamais à la création du bulletin.
    ecriture_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ecritures.id", ondelete="SET NULL"), nullable=True
    )
    # V6 : un bulletin validé ne se modifie ni ne se supprime ; on le corrige
    # par un BULLETIN INVERSE (mêmes lignes, effet opposé). `bulletin_origine_id`
    # renseigné = ce bulletin EST un inverse ; `est_annule` = ce bulletin a été
    # inversé (il ne compte plus, ni dans l'unicité par période ni dans les états).
    bulletin_origine_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bulletins_paie.id", ondelete="RESTRICT"), nullable=True
    )
    est_annule: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")


class LigneBulletin(IdentifiantMixin, EntrepriseMixin, Base):
    """Pas de `HorodatageMixin` : comme `LigneEcriture`, une ligne vit et
    meurt avec son bulletin."""

    __tablename__ = "lignes_bulletin"
    __table_args__ = (
        CheckConstraint("montant >= 0", name="montant_positif"),
    )

    bulletin_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bulletins_paie.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rubrique_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("rubriques_paie.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    libelle: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Toujours positif : le signe (gain ou retenue) vient de
    # `RubriquePaie.type_rubrique`, jamais stocké ici (voir la note de
    # tête de fichier).
    montant: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)