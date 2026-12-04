"""Règles métier du module tiers.

Construit avec `(db, entreprise_id)`, comme `ServiceExercices` et
`ServiceComptabilite`. Dépend de `RepositoryComptes` (module `comptabilite`)
pour vérifier qu'un compte collectif référencé existe bien, est éligible
(`est_collectif`) et actif — cette vérification traverse les modules mais
reste dans le bon sens (`tiers` dépend de `comptabilite`, jamais l'inverse).

V6 : client XOR fournisseur ; le code du tiers commence par la racine de son
compte de regroupement (411 / 401).

`creer_tiers` ne bloque JAMAIS sur un NIF déjà vu : un même NIF peut
légitimement correspondre à plusieurs établissements d'une même société.
Il avertit (`Conflit`, avec le détail des tiers existants) et laisse
l'appelant confirmer explicitement (`confirmer_malgre_doublon=True`) pour
créer quand même — ce n'est pas une règle d'intégrité, c'est une aide à la
saisie.
"""

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import Conflit, RessourceIntrouvable, ValidationMetier
from app.modules.comptabilite.repository import RepositoryComptes
from app.modules.journal_activite.models import TypeAction
from app.modules.journal_activite.service import ServiceJournalActivite
from app.modules.tiers.models import Tiers
from app.modules.tiers.repository import RepositoryTiers


class ServiceTiers:
    def __init__(self, db: Session, entreprise_id: uuid.UUID) -> None:
        self.db = db
        self.entreprise_id = entreprise_id
        self.tiers = RepositoryTiers(db, entreprise_id)
        self.comptes = RepositoryComptes(db, entreprise_id)
        self.journal_activite = ServiceJournalActivite(db)

    def creer_tiers(
        self,
        *,
        auteur_id: uuid.UUID,
        code: str | None,
        raison_sociale: str,
        nif: str | None = None,
        rccm: str | None = None,
        adresse: str | None = None,
        email: str | None = None,
        telephone: str | None = None,
        delai_paiement_jours: int | None = None,
        plafond_credit: Decimal | None = None,
        compte_collectif_client_id: uuid.UUID | None = None,
        compte_collectif_fournisseur_id: uuid.UUID | None = None,
        confirmer_malgre_doublon: bool = False,
    ) -> Tiers:
        self._verifier_client_xor_fournisseur(compte_collectif_client_id, compte_collectif_fournisseur_id)

        if compte_collectif_client_id is not None:
            compte = self._valider_compte_collectif(compte_collectif_client_id, "client")
        else:
            compte = self._valider_compte_collectif(compte_collectif_fournisseur_id, "fournisseur")

        # V7 : code vide = numérotation automatique (racine à 3 chiffres + prochain
        # numéro séquentiel). Un code saisi (numéro ou abréviation) reste accepté.
        code = (code or "").strip()
        if not code:
            code = self._prochain_code(compte)

        if self.tiers.obtenir_par_code(code) is not None:
            raise Conflit(f"Le tiers {code} existe déjà pour cette entreprise.")
        self._verifier_racine_code(code, compte)

        if nif and not confirmer_malgre_doublon:
            doublons = self.tiers.rechercher_par_nif(nif)
            if doublons:
                raise Conflit(
                    "Un ou plusieurs tiers existants partagent ce NIF. "
                    "Confirmez (`confirmer_malgre_doublon`) pour créer quand même.",
                    details={
                        "tiers_existants": [
                            {"id": str(t.id), "code": t.code, "raison_sociale": t.raison_sociale}
                            for t in doublons
                        ]
                    },
                )

        nouveau_tiers = Tiers(
            code=code,
            raison_sociale=raison_sociale,
            nif=nif,
            rccm=rccm,
            adresse=adresse,
            email=email,
            telephone=telephone,
            delai_paiement_jours=delai_paiement_jours,
            plafond_credit=plafond_credit,
            compte_collectif_client_id=compte_collectif_client_id,
            compte_collectif_fournisseur_id=compte_collectif_fournisseur_id,
        )
        self.tiers.ajouter(nouveau_tiers)
        self.journal_activite.enregistrer(
            module="tiers",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Tiers",
            objet_id=nouveau_tiers.id,
            description=f"Création du tiers {code} — {raison_sociale}.",
            valeurs_apres={"code": code, "raison_sociale": raison_sociale},
        )
        return nouveau_tiers

    def modifier_tiers(
        self,
        tiers_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        raison_sociale: str | None = None,
        nif: str | None = None,
        rccm: str | None = None,
        adresse: str | None = None,
        email: str | None = None,
        telephone: str | None = None,
        delai_paiement_jours: int | None = None,
        plafond_credit: Decimal | None = None,
    ) -> Tiers:
        """Ne touche jamais `code` (identifiant stable une fois attribué) ni
        les comptes collectifs (voir `modifier_comptes_collectifs`, qui
        porte sa propre validation)."""
        tiers = self._obtenir_ou_lever(tiers_id)
        if raison_sociale is not None:
            tiers.raison_sociale = raison_sociale
        if nif is not None:
            tiers.nif = nif
        if rccm is not None:
            tiers.rccm = rccm
        if adresse is not None:
            tiers.adresse = adresse
        if email is not None:
            tiers.email = email
        if telephone is not None:
            tiers.telephone = telephone
        if delai_paiement_jours is not None:
            tiers.delai_paiement_jours = delai_paiement_jours
        if plafond_credit is not None:
            tiers.plafond_credit = plafond_credit
        self.db.flush()
        self.journal_activite.enregistrer(
            module="tiers",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Tiers",
            objet_id=tiers.id,
            description=f"Modification du tiers {tiers.code}.",
        )
        return tiers

    def modifier_comptes_collectifs(
        self,
        tiers_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        compte_collectif_client_id: uuid.UUID | None,
        compte_collectif_fournisseur_id: uuid.UUID | None,
    ) -> Tiers:
        """Les deux valeurs sont remplacées ensemble (pas de mise à jour
        partielle) : `None` retire explicitement le rôle correspondant, ce
        qui évite l'ambiguïté d'un appel qui "oublierait" un paramètre."""
        self._verifier_client_xor_fournisseur(compte_collectif_client_id, compte_collectif_fournisseur_id)

        tiers = self._obtenir_ou_lever(tiers_id)
        if compte_collectif_client_id is not None:
            compte = self._valider_compte_collectif(compte_collectif_client_id, "client")
        else:
            compte = self._valider_compte_collectif(compte_collectif_fournisseur_id, "fournisseur")
        self._verifier_racine_code(tiers.code, compte)

        tiers.compte_collectif_client_id = compte_collectif_client_id
        tiers.compte_collectif_fournisseur_id = compte_collectif_fournisseur_id
        self.db.flush()
        self.journal_activite.enregistrer(
            module="tiers",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Tiers",
            objet_id=tiers.id,
            description=f"Modification des comptes collectifs du tiers {tiers.code}.",
        )
        return tiers

    def desactiver_tiers(self, tiers_id: uuid.UUID, *, auteur_id: uuid.UUID) -> None:
        tiers = self._obtenir_ou_lever(tiers_id)
        if not tiers.actif:
            raise ValidationMetier("Ce tiers est déjà désactivé.")
        tiers.actif = False
        self.db.flush()
        self.journal_activite.enregistrer(
            module="tiers",
            type_action=TypeAction.ARCHIVER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Tiers",
            objet_id=tiers.id,
            description=f"Désactivation du tiers {tiers.code}.",
            valeurs_avant={"actif": True},
            valeurs_apres={"actif": False},
        )

    def reactiver_tiers(self, tiers_id: uuid.UUID, *, auteur_id: uuid.UUID) -> None:
        tiers = self._obtenir_ou_lever(tiers_id)
        if tiers.actif:
            raise ValidationMetier("Ce tiers est déjà actif.")
        tiers.actif = True
        self.db.flush()
        self.journal_activite.enregistrer(
            module="tiers",
            type_action=TypeAction.ANNULER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Tiers",
            objet_id=tiers.id,
            description=f"Réactivation du tiers {tiers.code}.",
            valeurs_avant={"actif": False},
            valeurs_apres={"actif": True},
        )

    def obtenir_tiers(self, tiers_id: uuid.UUID) -> Tiers:
        return self._obtenir_ou_lever(tiers_id)

    def lister_tiers(
        self,
        *,
        actifs_seulement: bool = True,
        client_seulement: bool = False,
        fournisseur_seulement: bool = False,
    ) -> list[Tiers]:
        return self.tiers.lister(
            actifs_seulement=actifs_seulement,
            client_seulement=client_seulement,
            fournisseur_seulement=fournisseur_seulement,
        )

    # --- Aides internes ---------------------------------------------------

    def _obtenir_ou_lever(self, tiers_id: uuid.UUID) -> Tiers:
        tiers = self.tiers.obtenir(tiers_id)
        if tiers is None:
            raise RessourceIntrouvable("Tiers introuvable.")
        return tiers

    @staticmethod
    def _verifier_client_xor_fournisseur(
        client_id: uuid.UUID | None, fournisseur_id: uuid.UUID | None
    ) -> None:
        """V6 : un tiers est client OU fournisseur, jamais les deux."""
        if client_id is None and fournisseur_id is None:
            raise ValidationMetier("Un tiers doit être client ou fournisseur.")
        if client_id is not None and fournisseur_id is not None:
            raise ValidationMetier(
                "Un tiers est client OU fournisseur, pas les deux : crée deux fiches si besoin."
            )

    def proposer_prochain_code(self, compte_id: uuid.UUID, role: str) -> str:
        """Aperçu (lecture seule) du code qui serait attribué automatiquement :
        ne modifie rien, contrairement à `_valider_compte_collectif`."""
        compte = self.comptes.obtenir(compte_id)
        if compte is None:
            raise RessourceIntrouvable("Compte collectif introuvable.")
        prefixe = "41" if role == "client" else "40"
        if not compte.numero.startswith(prefixe):
            raise ValidationMetier(
                f"Le compte {compte.numero} ne peut pas servir de compte de regroupement {prefixe}x."
            )
        return self._prochain_code(compte)

    def _prochain_code(self, compte) -> str:
        """V7 : prochain code libre sous la racine à 3 chiffres du compte de
        regroupement (411001, 411002…). Seuls les codes dont le suffixe est un
        numéro comptent : les abréviations (411ITC) et les anciens codes à
        4 chiffres de racine n'influencent pas la séquence."""
        racine = compte.numero[:3]
        codes = self.db.scalars(
            select(Tiers.code).where(
                Tiers.entreprise_id == self.entreprise_id,
                Tiers.code.like(f"{racine}%"),
            )
        ).all()
        plus_grand = 0
        for c in codes:
            suffixe = c[len(racine):]
            if suffixe.isdigit() and len(suffixe) <= 6:
                plus_grand = max(plus_grand, int(suffixe))
        return f"{racine}{plus_grand + 1:03d}"

    @staticmethod
    def _verifier_racine_code(code: str, compte) -> None:
        """V7 : la racine du code du tiers comporte 3 chiffres (client 411,
        fournisseur 401) et correspond aux 3 premiers chiffres du compte de
        regroupement, même si ce compte a 6 chiffres (« 411100 » → « 411 »).
        Le code se compose de cette racine suivie du numéro séquentiel du tiers
        (ex. 411001) ou d'une abréviation alphanumérique (ex. 411ITC), comme
        dans les données existantes."""
        racine = compte.numero[:3]
        if not code.startswith(racine):
            raise ValidationMetier(
                f"Le code du tiers « {code} » doit commencer par la racine à 3 chiffres de son "
                f"compte de regroupement ({racine}, compte {compte.numero}) — ex. {racine}001."
            )
        suffixe = code[len(racine):]
        if not suffixe or not suffixe.isalnum():
            raise ValidationMetier(
                f"Le code du tiers « {code} » doit être composé de la racine {racine} suivie "
                f"d'un numéro séquentiel ou d'une abréviation du tiers (lettres et chiffres, "
                f"sans espace) — ex. {racine}001 ou {racine}ITC."
            )

    def _valider_compte_collectif(self, compte_id: uuid.UUID, role: str):
        """Le compte de regroupement d'un tiers est un compte général de la
        classe 4 : 41x pour un client (ex. 411), 40x pour un fournisseur
        (ex. 401). Un compte de cette famille qui n'est pas encore marqué
        « collectif » (cas d'un plan comptable importé sans ce drapeau) le
        devient ici — un collectif est par nature lettrable, voir la
        contrainte de `comptabilite/models.py`."""
        compte = self.comptes.obtenir(compte_id)
        if compte is None:
            raise RessourceIntrouvable("Compte collectif introuvable.")
        prefixe, nature = ("41", "client (41x, ex. 411)") if role == "client" else ("40", "fournisseur (40x, ex. 401)")
        if not compte.numero.startswith(prefixe):
            raise ValidationMetier(
                f"Le compte {compte.numero} ne peut pas servir de compte {nature} : "
                f"choisissez un compte de regroupement {prefixe}x."
            )
        if not compte.actif:
            raise ValidationMetier(f"Le compte {compte.numero} est désactivé.")
        if not compte.est_collectif:
            compte.est_collectif = True
            compte.lettrable = True
            self.db.flush()
        return compte