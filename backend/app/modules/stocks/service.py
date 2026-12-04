"""Règles métier du module stocks.

Voir la note de tête de fichier de `models.py` pour les décisions actées
(CMUP/FIFO au choix par article, stock jamais négatif, pas de génération
d'écriture, mouvements append-only).

Calcul du coût selon la méthode de l'article :

- CMUP : `creer_mouvement_entree` recalcule `Article.cout_unitaire_moyen`
  par la formule usuelle (ancienne valeur de stock + valeur de l'entrée)
  / (ancienne quantité + quantité entrée). `creer_mouvement_sortie`
  applique ce coût moyen COURANT tel quel — une sortie ne fait jamais
  varier le coût moyen, seulement la quantité et la valeur de stock.
- FIFO : `creer_mouvement_entree` crée un `LotEntreeStock` avec son propre
  coût, sans toucher à un quelconque coût moyen. `creer_mouvement_sortie`
  consomme les lots disponibles du plus ancien au plus récent
  (`RepositoryLotsEntreeStock.lister_lots_disponibles`), jusqu'à
  satisfaire la quantité demandée ; le coût unitaire retenu pour le
  mouvement de sortie est la moyenne pondérée des lots effectivement
  consommés (peut mélanger plusieurs coûts d'entrée différents).

Dans les deux cas, si la quantité demandée en sortie dépasse
`Article.quantite_en_stock`, la sortie est rejetée avant toute
modification — jamais de stock négatif (voir la note de tête de fichier
de `models.py`).
"""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import RessourceIntrouvable, ValidationMetier
from app.modules.comptabilite.models import Ecriture, Journal, LigneEcriture, StatutEcriture, TypeJournal
from app.modules.comptabilite.repository import RepositoryComptes
from app.modules.comptabilite.service import LigneSaisie, ServiceComptabilite
from app.modules.exercices.models import StatutExercice
from app.modules.exercices.repository import RepositoryExercice
from app.modules.journal_activite.models import TypeAction
from app.modules.journal_activite.service import ServiceJournalActivite
from app.modules.stocks.models import (
    Article,
    CategorieArticle,
    InventairePhysique,
    LigneConsommationLot,
    LotEntreeStock,
    MethodeValorisation,
    MouvementStock,
    TypeMouvement,
)
from app.modules.stocks.repository import (
    RepositoryArticles,
    RepositoryCategoriesArticle,
    RepositoryInventairesPhysiques,
    RepositoryLignesConsommationLot,
    RepositoryLotsEntreeStock,
    RepositoryMouvementsStock,
)
from app.modules.tiers.repository import RepositoryTiers

CLASSE_COMPTE_STOCK = 3
CLASSES_COMPTE_VARIATION = (6, 7)
CODE_JOURNAL_STOCK_PREFERE = "OD"
ZERO = Decimal("0")


def statut_stock(quantite: Decimal, seuil_alerte: Decimal) -> str:
    """Statut AUTOMATIQUE (jamais saisi) : « rupture » s'il ne reste rien,
    « stock_bas » dès que la quantité atteint le seuil d'alerte (seuil 0 =
    pas d'alerte), « en_stock » sinon."""
    if quantite <= 0:
        return "rupture"
    if seuil_alerte > 0 and quantite <= seuil_alerte:
        return "stock_bas"
    return "en_stock"
QUANTIZE_QUANTITE = Decimal("0.001")
QUANTIZE_COUT_UNITAIRE = Decimal("0.0001")
QUANTIZE_MONTANT = Decimal("0.01")


@dataclass
class MouvementEntreeCreation:
    article_id: uuid.UUID
    date_mouvement: date
    quantite: Decimal
    cout_unitaire: Decimal
    reference: str | None = None
    libelle: str | None = None
    tiers_id: uuid.UUID | None = None
    # V7 : exercice actif choisi à l'écran ; la date doit y rester.
    exercice_id: uuid.UUID | None = None


@dataclass
class MouvementSortieCreation:
    article_id: uuid.UUID
    date_mouvement: date
    quantite: Decimal
    reference: str | None = None
    libelle: str | None = None
    tiers_id: uuid.UUID | None = None
    exercice_id: uuid.UUID | None = None


class ServiceStocks:
    def __init__(self, db: Session, entreprise_id: uuid.UUID) -> None:
        self.db = db
        self.entreprise_id = entreprise_id
        self.articles = RepositoryArticles(db, entreprise_id)
        self.categories = RepositoryCategoriesArticle(db, entreprise_id)
        self.mouvements = RepositoryMouvementsStock(db, entreprise_id)
        self.lots = RepositoryLotsEntreeStock(db, entreprise_id)
        self.lignes_consommation = RepositoryLignesConsommationLot(db, entreprise_id)
        self.comptes = RepositoryComptes(db, entreprise_id)
        self.tiers = RepositoryTiers(db, entreprise_id)
        self.exercices = RepositoryExercice(db, entreprise_id)
        self.inventaires = RepositoryInventairesPhysiques(db, entreprise_id)
        self.journal_activite = ServiceJournalActivite(db)

    # --- Articles ----------------------------------------------------------

    # --- Catégories --------------------------------------------------------

    def creer_categorie(
        self,
        *,
        nom: str,
        compte_stock_id: uuid.UUID,
        compte_variation_id: uuid.UUID,
        auteur_id: uuid.UUID,
    ) -> CategorieArticle:
        if self.categories.obtenir_par_nom(nom) is not None:
            raise ValidationMetier(f"La catégorie '{nom}' existe déjà.")
        compte_stock = self.comptes.obtenir(compte_stock_id)
        compte_variation = self.comptes.obtenir(compte_variation_id)
        if compte_stock is None or compte_variation is None:
            raise RessourceIntrouvable("Compte comptable introuvable.")
        if compte_stock.classe != CLASSE_COMPTE_STOCK:
            raise ValidationMetier(
                f"Le compte {compte_stock.numero} n'est pas un compte de stock (classe 3 attendue)."
            )
        if compte_variation.classe not in CLASSES_COMPTE_VARIATION:
            raise ValidationMetier(
                f"Le compte de variation {compte_variation.numero} doit être un compte de charge "
                "ou de produit (classe 6 ou 7, par exemple 603x « variation des stocks »)."
            )
        categorie = CategorieArticle(
            nom=nom,
            compte_stock_id=compte_stock_id,
            compte_variation_id=compte_variation_id,
            actif=True,
        )
        self.categories.ajouter(categorie)
        self.journal_activite.enregistrer(
            module="stocks",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="CategorieArticle",
            objet_id=categorie.id,
            description=f"Création de la catégorie d'articles '{nom}'.",
        )
        return categorie

    def lister_categories(self) -> list[CategorieArticle]:
        return self.categories.lister()

    # --- Articles ----------------------------------------------------------

    def creer_article(
        self,
        *,
        code: str,
        libelle: str,
        unite: str,
        methode_valorisation: MethodeValorisation,
        auteur_id: uuid.UUID,
        compte_stock_id: uuid.UUID | None = None,
        categorie_id: uuid.UUID | None = None,
        seuil_alerte: Decimal = ZERO,
    ) -> Article:
        if self.articles.obtenir_par_code(code) is not None:
            raise ValidationMetier(f"Le code article '{code}' est déjà utilisé.")

        if categorie_id is not None:
            categorie = self.categories.obtenir(categorie_id)
            if categorie is None:
                raise RessourceIntrouvable("Catégorie d'articles introuvable.")
            if not categorie.actif:
                raise ValidationMetier("Cette catégorie est désactivée.")
            # Le compte de stock vient de la catégorie : il n'est pas ressaisi.
            compte_stock_id = categorie.compte_stock_id
        elif compte_stock_id is None:
            raise ValidationMetier("Choisissez une catégorie (ou, à défaut, un compte de stock).")

        compte = self.comptes.obtenir(compte_stock_id)
        if compte is None:
            raise RessourceIntrouvable("Compte comptable introuvable.")
        if compte.classe != CLASSE_COMPTE_STOCK:
            raise ValidationMetier(
                f"Le compte {compte.numero} n'est pas un compte de stock "
                f"(classe {CLASSE_COMPTE_STOCK} attendue, classe {compte.classe} fournie)."
            )

        article = Article(
            code=code,
            libelle=libelle,
            unite=unite,
            methode_valorisation=methode_valorisation.value,
            compte_stock_id=compte_stock_id,
            categorie_id=categorie_id,
            seuil_alerte=seuil_alerte,
            actif=True,
            quantite_en_stock=Decimal("0"),
            cout_unitaire_moyen=Decimal("0"),
            valeur_stock=Decimal("0"),
        )
        self.articles.ajouter(article)
        self.journal_activite.enregistrer(
            module="stocks",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Article",
            objet_id=article.id,
            description=f"Création de l'article '{code}' ({libelle}).",
            valeurs_apres={"code": code, "methode_valorisation": methode_valorisation.value},
        )
        return article

    def modifier_article(
        self,
        article_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        libelle: str | None = None,
        unite: str | None = None,
        seuil_alerte: Decimal | None = None,
    ) -> Article:
        """Mise à jour volontairement limitée aux champs descriptifs : la
        méthode de valorisation et le compte de stock ne se changent pas
        ici — les modifier en cours de vie invaliderait l'historique des
        mouvements déjà enregistrés (voir la note de tête de fichier)."""
        article = self._obtenir_article_ou_lever(article_id)

        if libelle is not None:
            article.libelle = libelle
        if unite is not None:
            article.unite = unite
        if seuil_alerte is not None:
            article.seuil_alerte = seuil_alerte
        self.db.flush()

        self.journal_activite.enregistrer(
            module="stocks",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Article",
            objet_id=article.id,
            description=f"Modification de l'article '{article.code}'.",
        )
        return article

    def desactiver_article(self, article_id: uuid.UUID, *, auteur_id: uuid.UUID) -> Article:
        article = self._obtenir_article_ou_lever(article_id)
        if not article.actif:
            raise ValidationMetier("Cet article est déjà désactivé.")

        article.actif = False
        self.db.flush()

        self.journal_activite.enregistrer(
            module="stocks",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Article",
            objet_id=article.id,
            description=f"Désactivation de l'article '{article.code}'.",
            valeurs_avant={"actif": True},
            valeurs_apres={"actif": False},
        )
        return article

    def reactiver_article(self, article_id: uuid.UUID, *, auteur_id: uuid.UUID) -> Article:
        article = self._obtenir_article_ou_lever(article_id)
        if article.actif:
            raise ValidationMetier("Cet article est déjà actif.")

        article.actif = True
        self.db.flush()

        self.journal_activite.enregistrer(
            module="stocks",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Article",
            objet_id=article.id,
            description=f"Réactivation de l'article '{article.code}'.",
            valeurs_avant={"actif": False},
            valeurs_apres={"actif": True},
        )
        return article

    def obtenir_article(self, article_id: uuid.UUID) -> Article:
        return self._obtenir_article_ou_lever(article_id)

    def lister_articles(self, *, actifs_seulement: bool = True) -> list[Article]:
        return self.articles.lister(actifs_seulement=actifs_seulement)

    # --- Mouvements ----------------------------------------------------------

    def creer_mouvement_entree(
        self,
        donnees: MouvementEntreeCreation,
        *,
        auteur_id: uuid.UUID,
        comptabiliser: bool = True,
        cout_total_force: Decimal | None = None,
    ) -> MouvementStock:
        """`cout_total_force` : utilisé seulement par l'extourne d'une sortie, pour
        que la valeur remise en stock soit EXACTEMENT celle que l'écriture
        d'extourne a remise au grand livre (sans écart d'arrondi)."""
        self._verifier_date_operation(donnees.date_mouvement, donnees.exercice_id)
        article = self._obtenir_article_ou_lever(donnees.article_id)
        if not article.actif:
            raise ValidationMetier("Impossible d'enregistrer un mouvement sur un article désactivé.")
        if donnees.quantite <= 0:
            raise ValidationMetier("La quantité doit être strictement positive.")
        if donnees.cout_unitaire < 0:
            raise ValidationMetier("Le coût unitaire ne peut pas être négatif.")
        if donnees.tiers_id is not None and self.tiers.obtenir(donnees.tiers_id) is None:
            raise RessourceIntrouvable("Tiers introuvable.")

        quantite = donnees.quantite.quantize(QUANTIZE_QUANTITE, rounding=ROUND_HALF_UP)
        cout_unitaire = donnees.cout_unitaire.quantize(QUANTIZE_COUT_UNITAIRE, rounding=ROUND_HALF_UP)
        cout_total = (quantite * cout_unitaire).quantize(QUANTIZE_MONTANT, rounding=ROUND_HALF_UP)
        if cout_total_force is not None:
            cout_total = cout_total_force.quantize(QUANTIZE_MONTANT, rounding=ROUND_HALF_UP)

        mouvement = MouvementStock(
            article_id=article.id,
            type_mouvement=TypeMouvement.ENTREE.value,
            date_mouvement=donnees.date_mouvement,
            quantite=quantite,
            cout_unitaire=cout_unitaire,
            cout_total=cout_total,
            reference=donnees.reference,
            libelle=donnees.libelle,
            tiers_id=donnees.tiers_id,
        )
        self.mouvements.ajouter(mouvement)
        self.db.flush()

        if article.methode_valorisation == MethodeValorisation.FIFO.value:
            self.lots.ajouter(
                LotEntreeStock(
                    article_id=article.id,
                    mouvement_entree_id=mouvement.id,
                    date_entree=donnees.date_mouvement,
                    quantite_initiale=quantite,
                    quantite_restante=quantite,
                    cout_unitaire=cout_unitaire,
                )
            )
        else:
            # CMUP : nouvelle moyenne = (ancienne valeur + valeur entrée) / (ancienne quantité + quantité entrée).
            nouvelle_quantite = article.quantite_en_stock + quantite
            nouvelle_valeur = article.valeur_stock + cout_total
            article.cout_unitaire_moyen = (nouvelle_valeur / nouvelle_quantite).quantize(
                QUANTIZE_COUT_UNITAIRE, rounding=ROUND_HALF_UP
            )

        article.quantite_en_stock += quantite
        article.valeur_stock += cout_total
        self.db.flush()

        self.journal_activite.enregistrer(
            module="stocks",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="MouvementStock",
            objet_id=mouvement.id,
            description=f"Entrée de {quantite} {article.unite} sur '{article.code}'.",
            valeurs_apres={"quantite": str(quantite), "cout_total": str(cout_total)},
        )
        if comptabiliser:
            self._comptabiliser_automatiquement(mouvement, article, auteur_id=auteur_id)
        return mouvement

    def creer_mouvement_sortie(
        self, donnees: MouvementSortieCreation, *, auteur_id: uuid.UUID, comptabiliser: bool = True
    ) -> MouvementStock:
        self._verifier_date_operation(donnees.date_mouvement, donnees.exercice_id)
        article = self._obtenir_article_ou_lever(donnees.article_id)
        if not article.actif:
            raise ValidationMetier("Impossible d'enregistrer un mouvement sur un article désactivé.")
        if donnees.quantite <= 0:
            raise ValidationMetier("La quantité doit être strictement positive.")
        if donnees.tiers_id is not None and self.tiers.obtenir(donnees.tiers_id) is None:
            raise RessourceIntrouvable("Tiers introuvable.")

        quantite = donnees.quantite.quantize(QUANTIZE_QUANTITE, rounding=ROUND_HALF_UP)
        # Refus net d'une sortie supérieure au stock : au jour du mouvement
        # (une sortie antidatée ne doit pas passer sous zéro) et en stock actuel.
        disponible_a_la_date = self.mouvements.totaux_par_article(donnees.date_mouvement).get(
            article.id, (ZERO, ZERO)
        )[0]
        disponible = min(article.quantite_en_stock, disponible_a_la_date)
        if quantite > disponible:
            raise ValidationMetier(
                f"Sortie impossible : il reste {disponible:f} {article.unite} de "
                f"'{article.libelle}' en stock, et vous essayez d'en sortir {quantite:f}. "
                "Réduisez la quantité ou enregistrez d'abord une entrée."
            )

        mouvement = MouvementStock(
            article_id=article.id,
            type_mouvement=TypeMouvement.SORTIE.value,
            date_mouvement=donnees.date_mouvement,
            quantite=quantite,
            cout_unitaire=Decimal("0"),  # renseigné ci-dessous selon la méthode
            cout_total=Decimal("0"),
            reference=donnees.reference,
            libelle=donnees.libelle,
            tiers_id=donnees.tiers_id,
        )
        self.mouvements.ajouter(mouvement)
        self.db.flush()

        if article.methode_valorisation == MethodeValorisation.FIFO.value:
            cout_total = self._consommer_fifo(article, mouvement, quantite)
        else:
            cout_total = (quantite * article.cout_unitaire_moyen).quantize(
                QUANTIZE_MONTANT, rounding=ROUND_HALF_UP
            )

        cout_unitaire = (
            (cout_total / quantite).quantize(QUANTIZE_COUT_UNITAIRE, rounding=ROUND_HALF_UP)
            if quantite > 0
            else Decimal("0")
        )
        mouvement.cout_unitaire = cout_unitaire
        mouvement.cout_total = cout_total

        article.quantite_en_stock -= quantite
        article.valeur_stock -= cout_total
        self.db.flush()

        self.journal_activite.enregistrer(
            module="stocks",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="MouvementStock",
            objet_id=mouvement.id,
            description=f"Sortie de {quantite} {article.unite} sur '{article.code}'.",
            valeurs_apres={"quantite": str(quantite), "cout_total": str(cout_total)},
        )
        if comptabiliser:
            self._comptabiliser_automatiquement(mouvement, article, auteur_id=auteur_id)
        return mouvement

    def obtenir_mouvement(self, mouvement_id: uuid.UUID) -> MouvementStock:
        mouvement = self.mouvements.obtenir(mouvement_id)
        if mouvement is None:
            raise RessourceIntrouvable("Mouvement de stock introuvable.")
        return mouvement

    def lister_mouvements(
        self,
        *,
        article_id: uuid.UUID | None = None,
        type_mouvement: str | None = None,
        limite: int = 200,
    ) -> list[MouvementStock]:
        return self.mouvements.lister(article_id=article_id, type_mouvement=type_mouvement, limite=limite)

    def lister_lignes_consommation(self, mouvement_id: uuid.UUID) -> list[LigneConsommationLot]:
        return self.lignes_consommation.lister_pour_mouvement(mouvement_id)

    def generer_ecriture_mouvement(
        self,
        mouvement_id: uuid.UUID,
        *,
        journal_id: uuid.UUID,
        compte_contrepartie_id: uuid.UUID,
        auteur_id: uuid.UUID,
    ) -> Ecriture:
        """Comptabilise un mouvement de stock : une entrée débite le
        compte de stock de l'article et crédite `compte_contrepartie_id`
        (typiquement un compte d'achat ou de fournisseur) ; une sortie
        fait l'inverse (typiquement un compte de vente ou de client, ou de
        variation de stock). `compte_contrepartie_id` n'est pas stocké sur
        le mouvement — il dépend du contexte (achat, vente, régularisation...)
        et est fourni à l'appel, voir la note de tête de fichier de
        `models.py`.

        `MouvementStock` n'a pas d'`exercice_id` propre (à la différence
        de `LigneAmortissement`/`BulletinPaie`) : l'exercice se retrouve
        par la date du mouvement (`RepositoryExercice.obtenir_pour_date`)."""
        mouvement = self.obtenir_mouvement(mouvement_id)
        if mouvement.ecriture_id is not None:
            raise ValidationMetier("Ce mouvement a déjà une écriture générée.")

        article = self._obtenir_article_ou_lever(mouvement.article_id)
        if self.comptes.obtenir(compte_contrepartie_id) is None:
            raise RessourceIntrouvable("Compte comptable introuvable.")

        exercice = self.exercices.obtenir_pour_date(mouvement.date_mouvement)
        if exercice is None:
            raise ValidationMetier(
                f"Aucun exercice ne couvre la date du mouvement ({mouvement.date_mouvement})."
            )

        if mouvement.type_mouvement == TypeMouvement.ENTREE.value:
            lignes_saisies = [
                LigneSaisie(compte_id=article.compte_stock_id, debit=mouvement.cout_total),
                LigneSaisie(compte_id=compte_contrepartie_id, credit=mouvement.cout_total),
            ]
            libelle_type = "Entrée"
        else:
            lignes_saisies = [
                LigneSaisie(compte_id=compte_contrepartie_id, debit=mouvement.cout_total),
                LigneSaisie(compte_id=article.compte_stock_id, credit=mouvement.cout_total),
            ]
            libelle_type = "Sortie"

        service_comptabilite = ServiceComptabilite(self.db, self.entreprise_id)
        ecriture = service_comptabilite.creer_ecriture(
            auteur_id=auteur_id,
            journal_id=journal_id,
            exercice_id=exercice.id,
            date_ecriture=mouvement.date_mouvement,
            libelle=f"{libelle_type} de stock - {article.code} ({article.libelle})",
            lignes=lignes_saisies,
        )

        mouvement.ecriture_id = ecriture.id
        self.db.flush()

        self.journal_activite.enregistrer(
            module="stocks",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="MouvementStock",
            objet_id=mouvement.id,
            description=f"Génération de l'écriture pour le mouvement sur '{article.code}'.",
            valeurs_apres={"ecriture_id": str(ecriture.id)},
        )
        return ecriture

    # --- Inventaires physiques ------------------------------------------------

    def _etat_a_la_date(self, article: Article, date_limite: date) -> tuple[Decimal, Decimal]:
        """(quantité, valeur) de l'article à la date, d'après les mouvements."""
        return self.mouvements.totaux_par_article(date_limite).get(article.id, (ZERO, ZERO))

    def apercu_inventaire(self, exercice_id: uuid.UUID, date_inventaire: date) -> list[dict]:
        """Base de la saisie de l'inventaire : pour chaque article actif, le stock
        THÉORIQUE à la date (quantité, coût unitaire moyen, valeur). La saisie
        des quantités comptées et le calcul des écarts se font à l'écran ; le
        résultat définitif vient de `creer_inventaire_lot`."""
        self._verifier_date_operation(date_inventaire, exercice_id)
        totaux = self.mouvements.totaux_par_article(date_inventaire)
        lignes = []
        for a in self.articles.lister(actifs_seulement=True):
            quantite, valeur = totaux.get(a.id, (ZERO, ZERO))
            cout = (valeur / quantite).quantize(QUANTIZE_COUT_UNITAIRE, rounding=ROUND_HALF_UP) if quantite > 0 else ZERO
            lignes.append(
                {
                    "article_id": a.id,
                    "code": a.code,
                    "libelle": a.libelle,
                    "unite": a.unite,
                    "quantite_theorique": quantite,
                    "cout_unitaire": cout,
                    "valeur_theorique": valeur,
                }
            )
        return sorted(lignes, key=lambda x: x["code"])

    def creer_inventaire_physique(
        self,
        *,
        article_id: uuid.UUID,
        exercice_id: uuid.UUID,
        date_inventaire: date,
        quantite_physique: Decimal,
        journal_id: uuid.UUID | None,
        compte_contrepartie_id: uuid.UUID | None,
        auteur_id: uuid.UUID,
    ) -> InventairePhysique:
        """Constate l'écart entre le stock théorique à la date (tenu par les
        mouvements) et le comptage physique, et le régularise.

        Écart nul : rien à faire. Sinon :
        - surplus (écart > 0) → mouvement d'ENTRÉE au coût moyen du stock à la
          date (pour ne pas fausser la valorisation) ;
        - manquant (écart < 0) → mouvement de SORTIE, valorisé selon la méthode
          de l'article, comme une sortie normale.
        L'écriture de régularisation est générée et VALIDÉE dans la foulée.
        Sans journal ni compte fournis, on prend le journal d'OD et le compte
        de variation de la catégorie de l'article, comme pour tout mouvement."""
        article = self._obtenir_article_ou_lever(article_id)
        exercice = self.exercices.obtenir(exercice_id)
        if exercice is None:
            raise RessourceIntrouvable("Exercice introuvable.")
        if exercice.statut != StatutExercice.OUVERT.value:
            raise ValidationMetier("Impossible d'enregistrer un inventaire sur un exercice clôturé.")
        self._verifier_date_operation(date_inventaire, exercice_id)

        quantite_physique = quantite_physique.quantize(QUANTIZE_QUANTITE, rounding=ROUND_HALF_UP)
        quantite_theorique, valeur_theorique = self._etat_a_la_date(article, date_inventaire)
        ecart = (quantite_physique - quantite_theorique).quantize(QUANTIZE_QUANTITE, rounding=ROUND_HALF_UP)

        inventaire = InventairePhysique(
            article_id=article.id,
            exercice_id=exercice_id,
            date_inventaire=date_inventaire,
            quantite_theorique=quantite_theorique,
            quantite_physique=quantite_physique,
            ecart=ecart,
        )
        self.inventaires.ajouter(inventaire)
        self.db.flush()

        mouvement: MouvementStock | None = None
        if ecart != 0:
            if journal_id is None or compte_contrepartie_id is None:
                journal_defaut = self._journal_stock()
                categorie = self.categories.obtenir(article.categorie_id) if article.categorie_id else None
                if journal_defaut is None or categorie is None or categorie.compte_variation_id is None:
                    raise ValidationMetier(
                        f"Écart sur '{article.code}' : impossible de régulariser sans compte. Rattachez "
                        "l'article à une catégorie avec compte de variation (et créez un journal d'OD), "
                        "ou précisez le journal et le compte de contrepartie."
                    )
                journal_id = journal_id or journal_defaut.id
                compte_contrepartie_id = compte_contrepartie_id or categorie.compte_variation_id
            if ecart > 0:
                cout_unitaire_ajustement = (
                    (valeur_theorique / quantite_theorique).quantize(QUANTIZE_COUT_UNITAIRE, rounding=ROUND_HALF_UP)
                    if quantite_theorique > 0
                    else (article.cout_unitaire_moyen or ZERO)
                )
                mouvement = self.creer_mouvement_entree(
                    MouvementEntreeCreation(
                        article_id=article.id,
                        date_mouvement=date_inventaire,
                        quantite=ecart,
                        cout_unitaire=cout_unitaire_ajustement,
                        libelle=f"Ajustement d'inventaire (surplus) - {article.code}",
                        exercice_id=exercice_id,
                    ),
                    auteur_id=auteur_id,
                    comptabiliser=False,
                )
            else:
                mouvement = self.creer_mouvement_sortie(
                    MouvementSortieCreation(
                        article_id=article.id,
                        date_mouvement=date_inventaire,
                        quantite=abs(ecart),
                        libelle=f"Ajustement d'inventaire (manquant) - {article.code}",
                        exercice_id=exercice_id,
                    ),
                    auteur_id=auteur_id,
                    comptabiliser=False,
                )
            if mouvement.cout_total > 0:
                ecriture = self.generer_ecriture_mouvement(
                    mouvement.id,
                    journal_id=journal_id,
                    compte_contrepartie_id=compte_contrepartie_id,
                    auteur_id=auteur_id,
                )
                # L'écriture de régularisation est validée tout de suite : le stock
                # ne doit jamais bouger sans que la comptabilité suive.
                ServiceComptabilite(self.db, self.entreprise_id).valider_ecriture(ecriture.id, auteur_id=auteur_id)
            inventaire.mouvement_ajustement_id = mouvement.id
            self.db.flush()

        self.journal_activite.enregistrer(
            module="stocks",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="InventairePhysique",
            objet_id=inventaire.id,
            description=(
                f"Inventaire physique de '{article.code}' : théorique {quantite_theorique}, "
                f"physique {quantite_physique}, écart {ecart}."
            ),
            valeurs_apres={"ecart": str(ecart)},
        )
        return inventaire

    def creer_inventaire_lot(
        self,
        *,
        exercice_id: uuid.UUID,
        date_inventaire: date,
        lignes: list[tuple[uuid.UUID, Decimal]],
        auteur_id: uuid.UUID,
    ) -> list[InventairePhysique]:
        """Valide d'un coup les quantités comptées de plusieurs articles. Tout
        ou rien : si une ligne est refusée, l'appelant ne valide pas la
        transaction (aucun mouvement ni écriture ne subsiste)."""
        if not lignes:
            raise ValidationMetier("Saisissez au moins une quantité comptée.")
        if len({a for a, _ in lignes}) != len(lignes):
            raise ValidationMetier("Un même article ne peut être compté qu'une fois dans un inventaire.")
        return [
            self.creer_inventaire_physique(
                article_id=article_id,
                exercice_id=exercice_id,
                date_inventaire=date_inventaire,
                quantite_physique=quantite,
                journal_id=None,
                compte_contrepartie_id=None,
                auteur_id=auteur_id,
            )
            for article_id, quantite in lignes
        ]

    def valeurs_ecart(self, inventaires: list[InventairePhysique]) -> dict[uuid.UUID, Decimal]:
        """Écart EN VALEUR de chaque inventaire : + valeur du surplus, − valeur du
        manquant (celle du mouvement d'ajustement, donc de l'écriture)."""
        ids = [i.mouvement_ajustement_id for i in inventaires if i.mouvement_ajustement_id]
        if not ids:
            return {}
        mouvements = {m.id: m for m in self.db.scalars(select(MouvementStock).where(MouvementStock.id.in_(ids))).all()}
        resultat: dict[uuid.UUID, Decimal] = {}
        for inv in inventaires:
            m = mouvements.get(inv.mouvement_ajustement_id) if inv.mouvement_ajustement_id else None
            if m is not None:
                resultat[inv.id] = m.cout_total if m.type_mouvement == TypeMouvement.ENTREE.value else -m.cout_total
        return resultat

    def obtenir_inventaire_physique(self, inventaire_id: uuid.UUID) -> InventairePhysique:
        inventaire = self.inventaires.obtenir(inventaire_id)
        if inventaire is None:
            raise RessourceIntrouvable("Inventaire physique introuvable.")
        return inventaire

    def lister_inventaires_physiques(
        self, *, article_id: uuid.UUID | None = None, exercice_id: uuid.UUID | None = None
    ) -> list[InventairePhysique]:
        return self.inventaires.lister(article_id=article_id, exercice_id=exercice_id)
    # --- Aides internes ------------------------------------------------------

    # --- Contrôles de date (V7) -------------------------------------------------

    def _verifier_date_operation(self, date_operation: date, exercice_id: uuid.UUID | None) -> None:
        """La date d'une opération de stock doit rester dans l'exercice actif
        (celui choisi à l'écran) ; à défaut d'exercice transmis, dans un exercice
        existant. Évite d'enregistrer une opération sur un mauvais exercice."""
        if exercice_id is not None:
            exercice = self._exercice_ou_lever(exercice_id)
            if not exercice.date_debut <= date_operation <= exercice.date_fin:
                raise ValidationMetier(
                    f"La date {date_operation.strftime('%d/%m/%Y')} est hors de l'exercice actif "
                    f"({exercice.date_debut.strftime('%d/%m/%Y')} → {exercice.date_fin.strftime('%d/%m/%Y')}). "
                    "Choisissez une date comprise dans cet exercice."
                )
        elif self.exercices.obtenir_pour_date(date_operation) is None:
            raise ValidationMetier(
                f"Aucun exercice ne couvre la date {date_operation.strftime('%d/%m/%Y')}."
            )

    # --- Extourne d'une écriture de stock (V7) -------------------------------------

    def repercuter_extourne(self, extourne: Ecriture, *, auteur_id: uuid.UUID) -> None:
        """Appelé quand une écriture d'EXTOURNE est validée : si l'écriture
        extournée est celle d'un mouvement de stock, on passe le mouvement
        inverse (entrée pour une sortie extournée, sortie pour une entrée
        extournée), valorisé EXACTEMENT comme l'écriture, et lié à l'écriture
        d'extourne. Ainsi quantités et valeurs suivent la comptabilité. Sans
        mouvement lié, ne fait rien. Refuse (donc bloque la validation) si le
        stock ne permet pas l'annulation."""
        if extourne.ecriture_extournee_id is None:
            return
        deja = self.db.scalars(
            select(MouvementStock.id).where(
                MouvementStock.entreprise_id == self.entreprise_id, MouvementStock.ecriture_id == extourne.id
            )
        ).first()
        if deja is not None:
            return
        origines = self.db.scalars(
            select(MouvementStock).where(
                MouvementStock.entreprise_id == self.entreprise_id,
                MouvementStock.ecriture_id == extourne.ecriture_extournee_id,
            )
        ).all()
        for origine in origines:
            self._contre_passer_mouvement(origine, extourne, auteur_id=auteur_id)

    def _contre_passer_mouvement(self, origine: MouvementStock, extourne: Ecriture, *, auteur_id: uuid.UUID) -> None:
        article = self._obtenir_article_ou_lever(origine.article_id)
        libelle = f"Extourne - {'sortie' if origine.type_mouvement == TypeMouvement.SORTIE.value else 'entrée'} de stock {article.code}"
        if origine.type_mouvement == TypeMouvement.SORTIE.value:
            inverse = self.creer_mouvement_entree(
                MouvementEntreeCreation(
                    article_id=article.id,
                    date_mouvement=extourne.date_ecriture,
                    quantite=origine.quantite,
                    cout_unitaire=origine.cout_unitaire,
                    libelle=libelle,
                ),
                auteur_id=auteur_id,
                comptabiliser=False,
                cout_total_force=origine.cout_total,
            )
        else:
            inverse = self._retirer_entree(origine, article, extourne, libelle, auteur_id=auteur_id)
        inverse.ecriture_id = extourne.id
        self.db.flush()

    def _retirer_entree(
        self, origine: MouvementStock, article: Article, extourne: Ecriture, libelle: str, *, auteur_id: uuid.UUID
    ) -> MouvementStock:
        """Annule une entrée : sortie de la même quantité et de la même valeur."""
        quantite, cout_total = origine.quantite, origine.cout_total
        disponible_a_la_date = self.mouvements.totaux_par_article(extourne.date_ecriture).get(article.id, (ZERO, ZERO))[0]
        if quantite > min(article.quantite_en_stock, disponible_a_la_date):
            raise ValidationMetier(
                f"Extourne impossible : l'entrée de {quantite:f} {article.unite} de '{article.libelle}' ne peut plus "
                "être annulée, une partie de ces unités a déjà été sortie."
            )
        if cout_total > article.valeur_stock:
            raise ValidationMetier(
                f"Extourne impossible : la valeur du stock de '{article.libelle}' est inférieure à celle de l'entrée."
            )
        lot = None
        if article.methode_valorisation == MethodeValorisation.FIFO.value:
            lot = self.db.scalars(
                select(LotEntreeStock).where(LotEntreeStock.mouvement_entree_id == origine.id)
            ).first()
            if lot is None or lot.quantite_restante < quantite:
                raise ValidationMetier(
                    f"Extourne impossible : le lot de cette entrée sur '{article.libelle}' a déjà été consommé en tout ou partie."
                )
        inverse = MouvementStock(
            article_id=article.id,
            type_mouvement=TypeMouvement.SORTIE.value,
            date_mouvement=extourne.date_ecriture,
            quantite=quantite,
            cout_unitaire=origine.cout_unitaire,
            cout_total=cout_total,
            libelle=libelle,
        )
        self.mouvements.ajouter(inverse)
        self.db.flush()
        if lot is not None:
            lot.quantite_restante -= quantite
            self.lignes_consommation.ajouter(
                LigneConsommationLot(
                    mouvement_sortie_id=inverse.id,
                    lot_id=lot.id,
                    quantite_consommee=quantite,
                    cout_unitaire=lot.cout_unitaire,
                )
            )
        article.quantite_en_stock -= quantite
        article.valeur_stock -= cout_total
        if article.methode_valorisation != MethodeValorisation.FIFO.value:
            article.cout_unitaire_moyen = (
                (article.valeur_stock / article.quantite_en_stock).quantize(QUANTIZE_COUT_UNITAIRE, rounding=ROUND_HALF_UP)
                if article.quantite_en_stock > 0
                else ZERO
            )
        self.db.flush()
        self.journal_activite.enregistrer(
            module="stocks",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="MouvementStock",
            objet_id=inverse.id,
            description=f"{libelle} : {quantite} {article.unite}.",
            valeurs_apres={"quantite": str(quantite), "cout_total": str(cout_total)},
        )
        return inverse

    # --- Comptabilisation automatique ------------------------------------------

    def _journal_stock(self) -> Journal | None:
        """Journal d'opérations diverses qui reçoit les écritures de stock
        (code « OD » de préférence, sinon le premier journal OD actif)."""
        journaux = [
            j
            for j in ServiceComptabilite(self.db, self.entreprise_id).lister_journaux(actifs_seulement=True)
            if j.type_journal == TypeJournal.OPERATIONS_DIVERSES.value
        ]
        if not journaux:
            return None
        for j in journaux:
            if j.code == CODE_JOURNAL_STOCK_PREFERE:
                return j
        return sorted(journaux, key=lambda j: j.code)[0]

    def _comptabiliser_automatiquement(
        self, mouvement: MouvementStock, article: Article, *, auteur_id: uuid.UUID
    ) -> Ecriture | None:
        """Crée ET valide l'écriture du mouvement, dans le journal d'OD, sur
        les comptes de la catégorie : entrée = débit stock / crédit
        variation de stock ; sortie = débit variation / crédit stock.

        Pas d'écriture (le mouvement reste enregistré, `ecriture_id` nul, et
        le contrôle de cohérence le signale) si l'article n'a pas de
        catégorie avec compte de variation, si aucun journal d'OD n'existe
        ou si le mouvement vaut 0. En revanche, si l'écriture est possible
        mais refusée (exercice clôturé ou inexistant à cette date...), l'erreur
        remonte et le mouvement est annulé : jamais de stock sans comptabilité
        par accident."""
        if mouvement.cout_total <= 0 or article.categorie_id is None:
            return None
        categorie = self.categories.obtenir(article.categorie_id)
        if categorie is None or categorie.compte_variation_id is None:
            return None
        journal = self._journal_stock()
        if journal is None:
            return None

        if mouvement.type_mouvement == TypeMouvement.ENTREE.value:
            lignes = [
                LigneSaisie(compte_id=article.compte_stock_id, debit=mouvement.cout_total),
                LigneSaisie(compte_id=categorie.compte_variation_id, credit=mouvement.cout_total),
            ]
            libelle_type = "Entrée"
        else:
            lignes = [
                LigneSaisie(compte_id=categorie.compte_variation_id, debit=mouvement.cout_total),
                LigneSaisie(compte_id=article.compte_stock_id, credit=mouvement.cout_total),
            ]
            libelle_type = "Sortie"

        ecriture = ServiceComptabilite(self.db, self.entreprise_id).creer_ecriture_validee(
            auteur_id=auteur_id,
            journal_id=journal.id,
            date_ecriture=mouvement.date_mouvement,
            libelle=f"{libelle_type} de stock - {article.code} ({article.libelle})",
            lignes=lignes,
            reference_piece=mouvement.reference,
        )
        mouvement.ecriture_id = ecriture.id
        self.db.flush()
        return ecriture

    # --- Stock par exercice et cohérence -----------------------------------------

    def _exercice_ou_lever(self, exercice_id: uuid.UUID):
        exercice = self.exercices.obtenir(exercice_id)
        if exercice is None:
            raise RessourceIntrouvable("Exercice introuvable.")
        return exercice

    def articles_a_la_fin_exercice(
        self, exercice_id: uuid.UUID | None, *, actifs_seulement: bool = True
    ) -> list[tuple[Article, dict]]:
        """Chaque article avec ses valeurs d'AFFICHAGE (jamais écrites en
        base) : quantité, valeur et coût moyen à la fin de l'exercice
        demandé, `statut_stock` et `categorie_nom`. Sans exercice : l'état
        courant. Le stock de fin d'un exercice est, par construction, le
        stock d'ouverture du suivant : les totaux sont cumulatifs depuis le
        premier mouvement, donc le report est automatique, article par
        article, quantités et valeurs comprises."""
        articles = self.articles.lister(actifs_seulement=actifs_seulement)
        categories = {c.id: c.nom for c in self.categories.lister()}
        totaux = None
        if exercice_id is not None:
            totaux = self.mouvements.totaux_par_article(self._exercice_ou_lever(exercice_id).date_fin)
        resultat = []
        for a in articles:
            quantite, valeur, cout = a.quantite_en_stock, a.valeur_stock, a.cout_unitaire_moyen
            if totaux is not None:
                quantite, valeur = totaux.get(a.id, (ZERO, ZERO))
                cout = (valeur / quantite).quantize(QUANTIZE_COUT_UNITAIRE, rounding=ROUND_HALF_UP) if quantite > 0 else ZERO
            resultat.append(
                (
                    a,
                    {
                        "quantite_en_stock": quantite,
                        "valeur_stock": valeur,
                        "cout_unitaire_moyen": cout,
                        "statut_stock": statut_stock(quantite, a.seuil_alerte),
                        "categorie_nom": categories.get(a.categorie_id) if a.categorie_id else None,
                    },
                )
            )
        return resultat

    def controle_coherence(self, exercice_id: uuid.UUID) -> dict:
        """Compare, pour chaque compte de stock utilisé, la valeur du stock
        du module (à la fin de l'exercice) au solde du grand livre
        (lignes d'écritures VALIDÉES de l'exercice, à-nouveaux compris).
        Tout écart est remonté : le logiciel doit le signaler."""
        exercice = self._exercice_ou_lever(exercice_id)
        totaux = self.mouvements.totaux_par_article(exercice.date_fin)
        articles = self.articles.lister(actifs_seulement=False)
        valeur_par_compte: dict[uuid.UUID, Decimal] = {}
        for a in articles:
            valeur_par_compte[a.compte_stock_id] = valeur_par_compte.get(a.compte_stock_id, ZERO) + totaux.get(
                a.id, (ZERO, ZERO)
            )[1]

        ecarts = []
        total_module = total_compta = ZERO
        for compte_id, valeur in valeur_par_compte.items():
            compte = self.comptes.obtenir(compte_id)
            requete = (
                select(LigneEcriture.debit, LigneEcriture.credit)
                .join(Ecriture, Ecriture.id == LigneEcriture.ecriture_id)
                .where(
                    Ecriture.entreprise_id == self.entreprise_id,
                    Ecriture.exercice_id == exercice_id,
                    Ecriture.statut == StatutEcriture.VALIDEE.value,
                    LigneEcriture.compte_id == compte_id,
                )
            )
            solde = sum((d - c for d, c in self.db.execute(requete).all()), ZERO)
            valeur = valeur.quantize(QUANTIZE_MONTANT, rounding=ROUND_HALF_UP)
            solde = Decimal(solde).quantize(QUANTIZE_MONTANT, rounding=ROUND_HALF_UP)
            total_module += valeur
            total_compta += solde
            if valeur != solde:
                ecarts.append(
                    {
                        "compte_id": compte_id,
                        "numero_compte": compte.numero,
                        "intitule_compte": compte.libelle,
                        "valeur_module": valeur,
                        "solde_comptable": solde,
                        "ecart": valeur - solde,
                    }
                )

        non_compta = self.db.execute(
            select(MouvementStock.id).where(
                MouvementStock.entreprise_id == self.entreprise_id,
                MouvementStock.ecriture_id.is_(None),
                MouvementStock.date_mouvement >= exercice.date_debut,
                MouvementStock.date_mouvement <= exercice.date_fin,
            )
        ).all()
        return {
            "exercice_id": exercice_id,
            "coherent": not ecarts,
            "valeur_module": total_module,
            "solde_comptable": total_compta,
            "mouvements_non_comptabilises": len(non_compta),
            "ecarts": ecarts,
        }

    def derniers_mouvements(self, limite: int = 10) -> list[MouvementStock]:
        return self.mouvements.lister(limite=limite)

    def _consommer_fifo(
        self, article: Article, mouvement_sortie: MouvementStock, quantite: Decimal
    ) -> Decimal:
        """Consomme les lots disponibles du plus ancien au plus récent
        jusqu'à satisfaire `quantite`, trace chaque prélèvement dans
        `LigneConsommationLot`, et retourne le coût total de la sortie.

        Le contrôle `quantite <= article.quantite_en_stock` (fait par
        l'appelant) garantit que les lots disponibles suffisent : l'état
        dénormalisé de l'article est maintenu en cohérence avec la somme
        des reliquats de lots à chaque mouvement, donc si la quantité
        globale est suffisante, les lots le sont aussi."""
        lots_disponibles = self.lots.lister_lots_disponibles(article.id)
        restant_a_consommer = quantite
        cout_total = Decimal("0")

        for lot in lots_disponibles:
            if restant_a_consommer <= 0:
                break
            quantite_prise = min(lot.quantite_restante, restant_a_consommer)
            lot.quantite_restante -= quantite_prise
            cout_ligne = (quantite_prise * lot.cout_unitaire).quantize(
                QUANTIZE_MONTANT, rounding=ROUND_HALF_UP
            )
            cout_total += cout_ligne
            self.lignes_consommation.ajouter(
                LigneConsommationLot(
                    mouvement_sortie_id=mouvement_sortie.id,
                    lot_id=lot.id,
                    quantite_consommee=quantite_prise,
                    cout_unitaire=lot.cout_unitaire,
                )
            )
            restant_a_consommer -= quantite_prise

        if restant_a_consommer > 0:
            # Ne devrait jamais arriver si `quantite_en_stock` est resté
            # cohérent avec la somme des lots (voir la docstring) — filet
            # de sécurité plutôt qu'un cas attendu.
            raise ValidationMetier(
                f"Lots FIFO insuffisants pour satisfaire la sortie demandée sur '{article.code}'."
            )

        self.db.flush()
        return cout_total.quantize(QUANTIZE_MONTANT, rounding=ROUND_HALF_UP)

    def _obtenir_article_ou_lever(self, article_id: uuid.UUID) -> Article:
        article = self.articles.obtenir(article_id)
        if article is None:
            raise RessourceIntrouvable("Article introuvable.")
        return article