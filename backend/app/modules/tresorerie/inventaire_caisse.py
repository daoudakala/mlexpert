"""V7 — Inventaire de caisse : décompte physique (billets et pièces par
coupure) comparé au solde théorique (comptable) de la caisse.

Le décompte validé est conservé avec le solde théorique du jour de
l'inventaire et l'écart : écart = physique − théorique ; positif = excédent,
négatif = déficit. V7 : UN SEUL inventaire par caisse et par PÉRIODE (le mois
de la date d'inventaire) ; un inventaire existant se MODIFIE (nouveau décompte,
solde théorique et écart recalculés) mais ne se double pas ni ne se supprime.
Aucune écriture comptable n'est générée (choix validé : l'écart est
seulement enregistré et affiché).

Solde théorique = solde d'ouverture de l'exercice (écritures « À nouveau »)
+ mouvements des écritures VALIDÉES jusqu'à la date de l'inventaire incluse,
sur le compte comptable de la caisse — même règle que la vue « Comptes
bancaires » (le solde initial de la fiche ne compte que pour le tout premier
exercice, tant qu'il n'a pas son à-nouveau).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import CheckConstraint, Date, ForeignKey, Numeric, String, Text, case, func, select
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.exceptions import Conflit, RessourceIntrouvable, ValidationMetier
from app.modules.comptabilite.models import Compte, Ecriture, Journal, LigneEcriture, StatutEcriture, TypeJournal
from app.modules.comptabilite.repository import RepositoryComptes
from app.modules.exercices.models import StatutExercice
from app.modules.exercices.repository import RepositoryExercice
from app.modules.journal_activite.models import TypeAction
from app.modules.journal_activite.service import ServiceJournalActivite
from app.modules.tresorerie.models import CompteBancaire
from app.shared.base import Base
from app.shared.mixins import EntrepriseMixin, HorodatageMixin, IdentifiantMixin
from app.shared.repository import RepositoryEntreprise

# Coupures du franc CFA : billets (10 000 → 500) et pièces (500 → 5).
COUPURES_BILLETS = (10000, 5000, 2000, 1000, 500)
COUPURES_PIECES = (500, 250, 200, 100, 50, 25, 10, 5)
TYPES_INVENTAIRE = ("ponctuel", "periodique", "annuel")


# --- Modèle ---------------------------------------------------------------------


class InventaireCaisse(IdentifiantMixin, HorodatageMixin, EntrepriseMixin, Base):
    __tablename__ = "inventaires_caisse"
    __table_args__ = (CheckConstraint("solde_physique >= 0", name="ck_inventaires_caisse_physique_positif"),)

    exercice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("exercices.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    compte_comptable_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("comptes.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    date_inventaire: Mapped[date] = mapped_column(Date, nullable=False)
    type_inventaire: Mapped[str] = mapped_column(String(20), nullable=False)
    solde_theorique: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    solde_physique: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    ecart: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    # [{"nature": "billet"|"piece", "valeur": 10000, "quantite": 3, "montant": 30000}, ...]
    detail: Mapped[list] = mapped_column(JSONB, nullable=False)
    commentaire: Mapped[str | None] = mapped_column(Text, nullable=True)
    auteur_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)


class RepositoryInventairesCaisse(RepositoryEntreprise[InventaireCaisse]):
    modele = InventaireCaisse

    def lister_pour_compte(self, compte_comptable_id: uuid.UUID | None) -> list[InventaireCaisse]:
        requete = select(InventaireCaisse).where(InventaireCaisse.entreprise_id == self.entreprise_id)
        if compte_comptable_id is not None:
            requete = requete.where(InventaireCaisse.compte_comptable_id == compte_comptable_id)
        requete = requete.order_by(InventaireCaisse.date_inventaire.desc(), InventaireCaisse.cree_le.desc())
        return list(self.db.scalars(requete).all())


# --- Schémas --------------------------------------------------------------------


class CoupureSaisie(BaseModel):
    nature: Literal["billet", "piece"]
    valeur: int = Field(gt=0)
    quantite: int = Field(ge=0, le=10_000_000)

    @model_validator(mode="after")
    def verifier_coupure(self) -> "CoupureSaisie":
        autorisees = COUPURES_BILLETS if self.nature == "billet" else COUPURES_PIECES
        if self.valeur not in autorisees:
            raise ValueError(f"Coupure inconnue : {self.valeur} F n'est pas un(e) {self.nature} en circulation.")
        return self


class InventaireCaisseCreation(BaseModel):
    compte_comptable_id: uuid.UUID
    date_inventaire: date
    type_inventaire: Literal["ponctuel", "periodique", "annuel"] = "ponctuel"
    detail: list[CoupureSaisie] = Field(default_factory=list, max_length=20)
    commentaire: str | None = Field(default=None, max_length=500)


class InventaireCaisseMiseAJour(BaseModel):
    """V7 : modification d'un inventaire existant. Le compte de caisse ne change
    pas ; la date reste dans la même période (mois) que les autres règles."""

    date_inventaire: date | None = None
    type_inventaire: Literal["ponctuel", "periodique", "annuel"] | None = None
    detail: list[CoupureSaisie] | None = Field(default=None, max_length=20)
    commentaire: str | None = Field(default=None, max_length=500)


class InventaireCaisseLecture(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    exercice_id: uuid.UUID
    compte_comptable_id: uuid.UUID
    date_inventaire: date
    type_inventaire: str
    solde_theorique: Decimal
    solde_physique: Decimal
    ecart: Decimal
    detail: list[dict]
    commentaire: str | None
    cree_le: datetime
    modifie_le: datetime | None = None


class SoldeTheoriqueLecture(BaseModel):
    compte_comptable_id: uuid.UUID
    date_inventaire: date
    exercice_id: uuid.UUID
    solde_theorique: Decimal


# --- Service --------------------------------------------------------------------


class ServiceInventaireCaisse:
    def __init__(self, db: Session, entreprise_id: uuid.UUID) -> None:
        self.db = db
        self.entreprise_id = entreprise_id
        self.inventaires = RepositoryInventairesCaisse(db, entreprise_id)
        self.comptes = RepositoryComptes(db, entreprise_id)
        self.exercices = RepositoryExercice(db, entreprise_id)
        self.journal_activite = ServiceJournalActivite(db)

    def _compte_caisse(self, compte_comptable_id: uuid.UUID) -> Compte:
        # Le plan comptable mêle comptes globaux et extensions d'entreprise :
        # on passe par le repository, qui sait voir les deux.
        compte = self.comptes.obtenir(compte_comptable_id)
        if compte is None:
            raise RessourceIntrouvable("Compte de caisse introuvable.")
        if not compte.numero.startswith("57"):
            raise ValidationMetier("L'inventaire de caisse ne s'applique qu'à un compte de caisse (57…).")
        return compte

    def _exercice_de(self, date_inventaire: date):
        for exercice in self.exercices.lister():
            if exercice.date_debut <= date_inventaire <= exercice.date_fin:
                return exercice
        raise ValidationMetier("La date de l'inventaire n'appartient à aucun exercice.")

    def solde_theorique(self, compte_comptable_id: uuid.UUID, date_inventaire: date) -> tuple[uuid.UUID, Decimal]:
        """(exercice, solde comptable de la caisse à la date, ouverture comprise)."""
        self._compte_caisse(compte_comptable_id)
        exercice = self._exercice_de(date_inventaire)
        total, nb_an = self.db.execute(
            select(
                func.coalesce(func.sum(LigneEcriture.debit - LigneEcriture.credit), 0),
                func.coalesce(func.sum(case((Journal.type_journal == TypeJournal.A_NOUVEAUX.value, 1), else_=0)), 0),
            )
            .select_from(LigneEcriture)
            .join(Ecriture, LigneEcriture.ecriture_id == Ecriture.id)
            .join(Journal, Ecriture.journal_id == Journal.id)
            .where(
                Ecriture.entreprise_id == self.entreprise_id,
                Ecriture.exercice_id == exercice.id,
                Ecriture.statut == StatutEcriture.VALIDEE.value,
                Ecriture.date_ecriture <= date_inventaire,
                LigneEcriture.compte_id == compte_comptable_id,
            )
        ).one()
        solde = Decimal(total)
        premier_exercice = not any(e.date_debut < exercice.date_debut for e in self.exercices.lister())
        if premier_exercice and nb_an == 0:
            fiche = self.db.scalars(
                select(CompteBancaire).where(
                    CompteBancaire.entreprise_id == self.entreprise_id,
                    CompteBancaire.compte_comptable_id == compte_comptable_id,
                )
            ).first()
            if fiche is not None:
                solde += Decimal(fiche.solde_initial)
        return exercice.id, solde

    @staticmethod
    def _detail_depuis(saisies: list[CoupureSaisie]) -> tuple[list[dict], Decimal]:
        coupures: dict[tuple[str, int], int] = {}
        for c in saisies:
            coupures[(c.nature, c.valeur)] = coupures.get((c.nature, c.valeur), 0) + c.quantite
        detail = [
            {"nature": nature, "valeur": valeur, "quantite": quantite, "montant": valeur * quantite}
            for (nature, valeur), quantite in sorted(coupures.items(), key=lambda x: (x[0][0], -x[0][1]))
            if quantite > 0
        ]
        return detail, Decimal(sum(d["montant"] for d in detail))

    def _verifier_periode_libre(
        self, compte_comptable_id: uuid.UUID, date_inventaire: date, *, sauf_id: uuid.UUID | None = None
    ) -> None:
        """V7 : un seul inventaire par caisse et par période (mois). Si un
        inventaire existe déjà, on renvoie son identifiant pour que l'écran
        propose de le MODIFIER."""
        for existant in self.inventaires.lister_pour_compte(compte_comptable_id):
            if existant.id == sauf_id:
                continue
            d = existant.date_inventaire
            if (d.year, d.month) == (date_inventaire.year, date_inventaire.month):
                raise Conflit(
                    f"Un inventaire de caisse existe déjà pour {date_inventaire.strftime('%m/%Y')} "
                    f"(inventaire du {d.strftime('%d/%m/%Y')}) : modifiez-le au lieu d'en créer un autre.",
                    details={"inventaire_id": str(existant.id)},
                )

    def obtenir(self, inventaire_id: uuid.UUID) -> InventaireCaisse:
        inventaire = self.inventaires.obtenir(inventaire_id)
        if inventaire is None:
            raise RessourceIntrouvable("Inventaire de caisse introuvable.")
        return inventaire

    def creer(self, donnees: InventaireCaisseCreation, *, auteur_id: uuid.UUID) -> InventaireCaisse:
        exercice_id, theorique = self.solde_theorique(donnees.compte_comptable_id, donnees.date_inventaire)
        exercice = self.exercices.obtenir(exercice_id)
        if exercice.statut != StatutExercice.OUVERT.value:
            raise ValidationMetier("Impossible d'enregistrer un inventaire sur un exercice clôturé.")
        self._verifier_periode_libre(donnees.compte_comptable_id, donnees.date_inventaire)
        detail, physique = self._detail_depuis(donnees.detail)
        inventaire = InventaireCaisse(
            exercice_id=exercice_id,
            compte_comptable_id=donnees.compte_comptable_id,
            date_inventaire=donnees.date_inventaire,
            type_inventaire=donnees.type_inventaire,
            solde_theorique=theorique,
            solde_physique=physique,
            ecart=physique - theorique,
            detail=detail,
            commentaire=donnees.commentaire,
            auteur_id=auteur_id,
        )
        self.inventaires.ajouter(inventaire)
        self.db.flush()
        sens = "excédent" if inventaire.ecart > 0 else ("déficit" if inventaire.ecart < 0 else "aucun écart")
        self.journal_activite.enregistrer(
            module="tresorerie",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="InventaireCaisse",
            objet_id=inventaire.id,
            description=(
                f"Inventaire de caisse {donnees.type_inventaire} du {donnees.date_inventaire.isoformat()} : "
                f"théorique {theorique}, physique {physique} ({sens})."
            ),
        )
        return inventaire

    def modifier(
        self, inventaire_id: uuid.UUID, donnees: InventaireCaisseMiseAJour, *, auteur_id: uuid.UUID
    ) -> InventaireCaisse:
        """V7 : corrige un inventaire existant (nouveau décompte, type, date,
        commentaire). Le solde théorique et l'écart sont recalculés à la date
        retenue. Interdit sur un exercice clôturé ; une seule période (mois)
        par caisse reste garantie."""
        inventaire = self.obtenir(inventaire_id)
        ancien_exercice = self.exercices.obtenir(inventaire.exercice_id)
        if ancien_exercice is None or ancien_exercice.statut != StatutExercice.OUVERT.value:
            raise ValidationMetier("Impossible de modifier un inventaire d'un exercice clôturé.")
        avant = {
            "date": inventaire.date_inventaire.isoformat(),
            "type": inventaire.type_inventaire,
            "physique": str(inventaire.solde_physique),
            "ecart": str(inventaire.ecart),
        }
        nouvelle_date = donnees.date_inventaire or inventaire.date_inventaire
        exercice_id, theorique = self.solde_theorique(inventaire.compte_comptable_id, nouvelle_date)
        exercice = self.exercices.obtenir(exercice_id)
        if exercice.statut != StatutExercice.OUVERT.value:
            raise ValidationMetier("Impossible d'enregistrer un inventaire sur un exercice clôturé.")
        self._verifier_periode_libre(inventaire.compte_comptable_id, nouvelle_date, sauf_id=inventaire.id)

        if donnees.detail is not None:
            inventaire.detail, inventaire.solde_physique = self._detail_depuis(donnees.detail)
        if donnees.type_inventaire is not None:
            inventaire.type_inventaire = donnees.type_inventaire
        if "commentaire" in donnees.model_fields_set:
            inventaire.commentaire = donnees.commentaire
        inventaire.date_inventaire = nouvelle_date
        inventaire.exercice_id = exercice_id
        inventaire.solde_theorique = theorique
        inventaire.ecart = inventaire.solde_physique - theorique
        self.db.flush()
        self.journal_activite.enregistrer(
            module="tresorerie",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="InventaireCaisse",
            objet_id=inventaire.id,
            description=(
                f"Modification de l'inventaire de caisse du {inventaire.date_inventaire.isoformat()} : "
                f"théorique {theorique}, physique {inventaire.solde_physique}."
            ),
            valeurs_avant=avant,
            valeurs_apres={
                "date": inventaire.date_inventaire.isoformat(),
                "type": inventaire.type_inventaire,
                "physique": str(inventaire.solde_physique),
                "ecart": str(inventaire.ecart),
            },
        )
        return inventaire

    def lister(self, compte_comptable_id: uuid.UUID | None = None) -> list[InventaireCaisse]:
        return self.inventaires.lister_pour_compte(compte_comptable_id)