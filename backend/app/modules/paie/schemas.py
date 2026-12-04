"""Schémas Pydantic du module paie.

Mêmes conventions que `immobilisations`/`tresorerie` : les schémas de
création dupliquent une partie des vérifications déjà faites par
`ServicePaie` (montants positifs, cohérence des dates, période fin >
début) pour un 422 immédiat, avant même d'atteindre le service.

`BulletinCreation.lignes` réutilise le même schéma `LigneBulletinSaisie`
que pour une mise à jour (`BulletinMiseAJourLignes`) : dans les deux cas,
c'est une liste de (rubrique, montant) à revalider et retotaliser.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.paie.models import TypeRubriquePaie


# --- Employés ----------------------------------------------------------------


class EmployeCreation(BaseModel):
    matricule: str = Field(min_length=1, max_length=30)
    nom: str = Field(min_length=1, max_length=100)
    prenom: str = Field(min_length=1, max_length=100)
    poste: str | None = Field(default=None, max_length=150)
    date_embauche: date
    salaire_base: Decimal = Field(gt=0)


class EmployeMiseAJour(BaseModel):
    nom: str | None = Field(default=None, min_length=1, max_length=100)
    prenom: str | None = Field(default=None, min_length=1, max_length=100)
    poste: str | None = Field(default=None, max_length=150)
    salaire_base: Decimal | None = Field(default=None, gt=0)


class EmployeDesactivation(BaseModel):
    date_sortie: date


class EmployeLecture(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entreprise_id: uuid.UUID
    matricule: str
    nom: str
    prenom: str
    poste: str | None
    date_embauche: date
    date_sortie: date | None
    salaire_base: Decimal
    statut: str
    cree_le: datetime


# --- Rubriques de paie ---------------------------------------------------------


class RubriquePaieCreation(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    libelle: str = Field(min_length=1, max_length=150)
    type_rubrique: TypeRubriquePaie
    # Optionnel à la création : une rubrique reste utilisable pour saisir
    # des bulletins sans compte affecté — seule la génération d'écriture
    # l'exige (voir `ServicePaie.generer_ecriture_bulletin`).
    compte_comptable_id: uuid.UUID | None = None


class RubriqueCompteComptable(BaseModel):
    compte_comptable_id: uuid.UUID


class RubriquePaieLecture(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entreprise_id: uuid.UUID
    code: str
    libelle: str
    type_rubrique: str
    actif: bool
    compte_comptable_id: uuid.UUID | None


# --- Bulletins de paie ---------------------------------------------------------


class LigneBulletinSaisie(BaseModel):
    rubrique_id: uuid.UUID
    montant: Decimal = Field(ge=0)
    libelle: str | None = Field(default=None, max_length=255)


class BulletinCreation(BaseModel):
    employe_id: uuid.UUID
    exercice_id: uuid.UUID
    periode_debut: date
    periode_fin: date
    lignes: list[LigneBulletinSaisie] = Field(min_length=1)

    @model_validator(mode="after")
    def verifier_periode(self) -> "BulletinCreation":
        if self.periode_fin <= self.periode_debut:
            raise ValueError("La période de fin doit être postérieure à la période de début.")
        return self


class BulletinMiseAJourLignes(BaseModel):
    lignes: list[LigneBulletinSaisie] = Field(min_length=1)


class LigneBulletinLecture(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bulletin_id: uuid.UUID
    rubrique_id: uuid.UUID
    libelle: str | None
    montant: Decimal


class BulletinLecture(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entreprise_id: uuid.UUID
    employe_id: uuid.UUID
    exercice_id: uuid.UUID
    periode_debut: date
    periode_fin: date
    statut: str
    salaire_brut: Decimal
    total_retenues: Decimal
    net_a_payer: Decimal
    ecriture_id: uuid.UUID | None
    cree_le: datetime
    charges_employeur: Decimal = Decimal("0")
    calcul: dict | None = None
    # V6 : bulletin inverse (pointe vers le bulletin corrigé) / bulletin annulé.
    bulletin_origine_id: uuid.UUID | None = None
    est_annule: bool = False


class GenerationEcritureBulletinDemande(BaseModel):
    """Le journal et le compte de net-à-payer sont fournis à l'appel plutôt
    que déduits : voir la note de `ServicePaie.generer_ecriture_bulletin`."""

    journal_id: uuid.UUID
    compte_net_a_payer_id: uuid.UUID


# --- Paramètres de paie et calcul automatique ----------------------------------


class TrancheITS(BaseModel):
    jusqu_a: Decimal | None = Field(default=None, gt=0)  # None = « au-delà »
    taux: Decimal = Field(ge=0, le=100)


class ParametresPaieDonnees(BaseModel):
    cnps_retraite_salarie: Decimal = Field(ge=0, le=100)
    plafond_retraite: Decimal = Field(ge=0)
    cnps_retraite_employeur: Decimal = Field(ge=0, le=100)
    prestations_familiales: Decimal = Field(ge=0, le=100)
    maternite: Decimal = Field(ge=0, le=100)
    accident_travail: Decimal = Field(ge=0, le=100)
    plafond_pf_maternite_at: Decimal = Field(ge=0)
    plafond_exoneration_transport: Decimal = Field(ge=0)
    part_patronale_is: Decimal = Field(ge=0, le=100)
    taxe_apprentissage: Decimal = Field(ge=0, le=100)
    taxe_formation_continue: Decimal = Field(ge=0, le=100)
    bareme_its: list[TrancheITS] = Field(min_length=1)
    reduction_parts: dict[str, Decimal]

    @field_validator("bareme_its")
    @classmethod
    def verifier_bareme(cls, tranches: list[TrancheITS]) -> list[TrancheITS]:
        precedent = Decimal("0")
        for i, t in enumerate(tranches):
            derniere = i == len(tranches) - 1
            if derniere:
                if t.jusqu_a is not None:
                    raise ValueError("La dernière tranche du barème doit être sans plafond (« au-delà »).")
            else:
                if t.jusqu_a is None or t.jusqu_a <= precedent:
                    raise ValueError("Les plafonds des tranches doivent être strictement croissants.")
                precedent = t.jusqu_a
        return tranches

    @field_validator("reduction_parts")
    @classmethod
    def verifier_reductions(cls, valeurs: dict[str, Decimal]) -> dict[str, Decimal]:
        if not valeurs:
            raise ValueError("Au moins un nombre de parts doit être configuré.")
        if any(v < 0 for v in valeurs.values()):
            raise ValueError("Une réduction d'impôt ne peut pas être négative.")
        return valeurs


class PrimeSaisie(BaseModel):
    """V6 : une prime facultative, en F CFA ou en % du salaire de base."""

    code: Literal["prime", "gratification", "anciennete", "salissure", "tenue", "heures_sup", "autres"]
    valeur: Decimal = Field(default=Decimal("0"), ge=0)
    en_pourcent: bool = False
    imposable: bool = True
    # V7, prime d'ancienneté : « % selon ancienneté » (le taux vient des années).
    selon_anciennete: bool = False

    @model_validator(mode="after")
    def verifier_taux(self) -> "PrimeSaisie":
        if self.selon_anciennete and self.code != "anciennete":
            raise ValueError("« % selon ancienneté » ne s'applique qu'à la prime d'ancienneté.")
        if self.en_pourcent and self.valeur > 100:
            raise ValueError("Un pourcentage ne peut pas dépasser 100.")
        return self


class SimulationBulletinDemande(BaseModel):
    # V7 : « net » = net convenu HORS primes ; « brut » = salaire de base saisi.
    mode: Literal["net", "brut"] = "net"
    net_a_payer: Decimal = Field(default=Decimal("0"), ge=0)
    salaire_base_brut: Decimal = Field(default=Decimal("0"), ge=0)
    # Années complètes d'ancienneté (pour la prime d'ancienneté « selon ancienneté »).
    anciennete_annees: int = Field(default=0, ge=0, le=60)
    indemnite_transport: Decimal = Field(default=Decimal("0"), ge=0)
    # Anciens champs (montants en F, imposables), conservés pour compatibilité.
    prime: Decimal = Field(default=Decimal("0"), ge=0)
    gratification: Decimal = Field(default=Decimal("0"), ge=0)
    primes: list[PrimeSaisie] = Field(default_factory=list, max_length=7)
    parts: Decimal = Field(default=Decimal("1"), ge=1, le=5)
    # Facultatif : calcul « à blanc » avec des paramètres en cours d'édition.
    parametres: ParametresPaieDonnees | None = None

    @model_validator(mode="after")
    def verifier_montant_saisi(self) -> "SimulationBulletinDemande":
        if self.mode == "net" and self.net_a_payer <= 0:
            raise ValueError("Saisissez le net convenu.")
        if self.mode == "brut" and self.salaire_base_brut <= 0:
            raise ValueError("Saisissez le salaire de base brut.")
        return self


class BulletinCalculeCreation(SimulationBulletinDemande):
    employe_id: uuid.UUID
    exercice_id: uuid.UUID
    periode_debut: date
    periode_fin: date

    @model_validator(mode="after")
    def verifier_periode(self) -> "BulletinCalculeCreation":
        if self.periode_fin <= self.periode_debut:
            raise ValueError("La période de fin doit être postérieure à la période de début.")
        return self


class LigneCalculLecture(BaseModel):
    designation: str
    base: Decimal | None
    taux_affiche: str | None
    gain: Decimal | None
    retenue: Decimal | None
    charge_employeur: Decimal | None
    type_ligne: str


class PrimeCalculLecture(BaseModel):
    code: str
    libelle: str
    montant: Decimal
    en_pourcent: bool
    valeur: Decimal
    imposable: bool


class CalculBulletinLecture(BaseModel):
    salaire_base: Decimal
    brut_imposable: Decimal
    net_a_payer: Decimal
    net_cible: Decimal
    # V7 : mode, net convenu (hors primes) obtenu, hausse du net due aux primes.
    mode: str = "net"
    net_convenu: Decimal = Decimal("0")
    hausse_primes: Decimal = Decimal("0")
    # V6 : net obtenu − net souhaité (0 si exact) ; l'écran affiche
    # « Écart de X F avec le net demandé » quand il n'est pas nul.
    ecart: Decimal = Decimal("0")
    total_gains: Decimal
    total_retenues: Decimal
    total_charges_employeur: Decimal
    cout_total_employeur: Decimal
    cnps_salarie: Decimal
    its_brut: Decimal = Decimal("0")
    reduction: Decimal = Decimal("0")
    its_net: Decimal
    transport_exonere: Decimal = Decimal("0")
    transport_imposable: Decimal = Decimal("0")
    primes: list[PrimeCalculLecture] = Field(default_factory=list)
    primes_non_imposables: Decimal = Decimal("0")
    lignes: list[LigneCalculLecture]



# --- V6 : logo et récapitulatif annuel -------------------------------------------


class LogoEcriture(BaseModel):
    logo: str  # URL de données (data:image/png|jpeg|webp;base64,...)


class LogoLecture(BaseModel):
    logo: str | None = None  # URL de données (data:image/...;base64,...)


class RecapSalairesLigne(BaseModel):
    employe_id: uuid.UUID
    matricule: str
    nom: str
    poste: str | None = None
    nb_bulletins: int
    salaire_brut: Decimal
    brut_imposable: Decimal
    cnps_salarie: Decimal
    its_net: Decimal
    total_retenues: Decimal
    net_a_payer: Decimal
    charges_employeur: Decimal
    cout_total_employeur: Decimal


class RecapSalairesDetail(BaseModel):
    employe_id: uuid.UUID
    matricule: str
    nom: str
    periode_debut: date
    periode_fin: date
    salaire_brut: Decimal
    brut_imposable: Decimal
    cnps_salarie: Decimal
    its_net: Decimal
    total_retenues: Decimal
    net_a_payer: Decimal
    charges_employeur: Decimal


class RecapSalairesTotaux(BaseModel):
    nb_bulletins: int
    salaire_brut: Decimal
    brut_imposable: Decimal
    cnps_salarie: Decimal
    its_net: Decimal
    total_retenues: Decimal
    net_a_payer: Decimal
    charges_employeur: Decimal
    cout_total_employeur: Decimal


class RecapSalairesLecture(BaseModel):
    exercice_id: uuid.UUID
    lignes: list[RecapSalairesLigne]
    detail: list[RecapSalairesDetail]
    totaux: RecapSalairesTotaux