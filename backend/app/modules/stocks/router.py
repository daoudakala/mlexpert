"""Routes HTTP du module stocks.

Toutes les routes sont entreprise-scopées (`/stocks/entreprises/{entreprise_id}/...`),
protégées par les permissions `article.*`/`mouvement_stock.*`
(`exiger_permission`), sur le modèle de `paie`/`immobilisations`.

Deux routes de création de mouvement distinctes (`/mouvements/entrees` et
`/mouvements/sorties`), reflet des deux schémas de `schemas.py` — le coût
d'une sortie n'est jamais dans le corps de la requête, il est calculé par
le service.
"""

import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import ContexteEntreprise, exiger_permission
from app.core.database import get_db
from app.modules.comptabilite.schemas import EcritureLecture
from app.modules.stocks.schemas import (
    ArticleCreation,
    ArticleLecture,
    ArticleMiseAJour,
    CategorieArticleCreation,
    CategorieArticleLecture,
    ControleCoherenceStock,
    GenerationEcritureMouvementDemande,
    InventaireLigneApercu,
    InventaireLotCreation,
    InventairePhysiqueCreation,
    InventairePhysiqueLecture,
    LigneConsommationLotLecture,
    MouvementEntreeCreation,
    MouvementSortieCreation,
    MouvementStockLecture,
)
from app.modules.stocks.service import MouvementEntreeCreation as MouvementEntreeCreationDonnees
from app.modules.stocks.service import MouvementSortieCreation as MouvementSortieCreationDonnees
from app.modules.stocks.service import ServiceStocks

router = APIRouter(prefix="/stocks", tags=["Stocks"])


# --- Articles ------------------------------------------------------------------


@router.post(
    "/entreprises/{entreprise_id}/articles",
    response_model=ArticleLecture,
    status_code=status.HTTP_201_CREATED,
)
def creer_article(
    entreprise_id: uuid.UUID,
    donnees: ArticleCreation,
    contexte: ContexteEntreprise = Depends(exiger_permission("article.creer")),
    db: Session = Depends(get_db),
) -> ArticleLecture:
    service = ServiceStocks(db, contexte.entreprise_id)
    article = service.creer_article(
        code=donnees.code,
        libelle=donnees.libelle,
        unite=donnees.unite,
        methode_valorisation=donnees.methode_valorisation,
        compte_stock_id=donnees.compte_stock_id,
        categorie_id=donnees.categorie_id,
        seuil_alerte=donnees.seuil_alerte,
        auteur_id=contexte.utilisateur_id,
    )
    db.commit()
    return _lecture_article(service, article)


def _lecture_article(service: ServiceStocks, article) -> ArticleLecture:
    """Lecture d'un article avec statut et catégorie calculés (état courant)."""
    from app.modules.stocks.service import statut_stock

    categorie_nom = None
    if article.categorie_id is not None:
        categorie_nom = next((c.nom for c in service.lister_categories() if c.id == article.categorie_id), None)
    return ArticleLecture.model_validate(article).model_copy(
        update={
            "statut_stock": statut_stock(article.quantite_en_stock, article.seuil_alerte),
            "categorie_nom": categorie_nom,
        }
    )


@router.get("/entreprises/{entreprise_id}/articles", response_model=list[ArticleLecture])
def lister_articles(
    entreprise_id: uuid.UUID,
    actifs_seulement: bool = True,
    exercice_id: uuid.UUID | None = None,
    contexte: ContexteEntreprise = Depends(exiger_permission("article.consulter")),
    db: Session = Depends(get_db),
) -> list[ArticleLecture]:
    """Avec `exercice_id`, quantités et valeurs sont celles de la FIN de cet
    exercice (calculées depuis les mouvements) ; sans, l'état courant."""
    service = ServiceStocks(db, contexte.entreprise_id)
    return [
        ArticleLecture.model_validate(a).model_copy(update=surcharge)
        for a, surcharge in service.articles_a_la_fin_exercice(
            exercice_id, actifs_seulement=actifs_seulement
        )
    ]


# --- Catégories -------------------------------------------------------------------
# Mêmes permissions que les articles (pas de nouvelle permission à semer).


@router.post(
    "/entreprises/{entreprise_id}/categories",
    response_model=CategorieArticleLecture,
    status_code=status.HTTP_201_CREATED,
)
def creer_categorie(
    entreprise_id: uuid.UUID,
    donnees: CategorieArticleCreation,
    contexte: ContexteEntreprise = Depends(exiger_permission("article.creer")),
    db: Session = Depends(get_db),
) -> CategorieArticleLecture:
    service = ServiceStocks(db, contexte.entreprise_id)
    categorie = service.creer_categorie(
        nom=donnees.nom,
        compte_stock_id=donnees.compte_stock_id,
        compte_variation_id=donnees.compte_variation_id,
        auteur_id=contexte.utilisateur_id,
    )
    db.commit()
    return CategorieArticleLecture.model_validate(categorie)


@router.get("/entreprises/{entreprise_id}/categories", response_model=list[CategorieArticleLecture])
def lister_categories(
    entreprise_id: uuid.UUID,
    contexte: ContexteEntreprise = Depends(exiger_permission("article.consulter")),
    db: Session = Depends(get_db),
) -> list[CategorieArticleLecture]:
    service = ServiceStocks(db, contexte.entreprise_id)
    return [CategorieArticleLecture.model_validate(c) for c in service.lister_categories()]


@router.get(
    "/entreprises/{entreprise_id}/controle-coherence", response_model=ControleCoherenceStock
)
def controle_coherence(
    entreprise_id: uuid.UUID,
    exercice_id: uuid.UUID,
    contexte: ContexteEntreprise = Depends(exiger_permission("article.consulter")),
    db: Session = Depends(get_db),
) -> ControleCoherenceStock:
    """Valeur du stock (module) vs solde des comptes de stock (grand livre)."""
    service = ServiceStocks(db, contexte.entreprise_id)
    return ControleCoherenceStock.model_validate(service.controle_coherence(exercice_id))


@router.get("/entreprises/{entreprise_id}/articles/{article_id}", response_model=ArticleLecture)
def lire_article(
    entreprise_id: uuid.UUID,
    article_id: uuid.UUID,
    contexte: ContexteEntreprise = Depends(exiger_permission("article.consulter")),
    db: Session = Depends(get_db),
) -> ArticleLecture:
    service = ServiceStocks(db, contexte.entreprise_id)
    return _lecture_article(service, service.obtenir_article(article_id))


@router.patch("/entreprises/{entreprise_id}/articles/{article_id}", response_model=ArticleLecture)
def modifier_article(
    entreprise_id: uuid.UUID,
    article_id: uuid.UUID,
    donnees: ArticleMiseAJour,
    contexte: ContexteEntreprise = Depends(exiger_permission("article.modifier")),
    db: Session = Depends(get_db),
) -> ArticleLecture:
    service = ServiceStocks(db, contexte.entreprise_id)
    article = service.modifier_article(
        article_id,
        auteur_id=contexte.utilisateur_id,
        libelle=donnees.libelle,
        unite=donnees.unite,
        seuil_alerte=donnees.seuil_alerte,
    )
    db.commit()
    return _lecture_article(service, article)


@router.post(
    "/entreprises/{entreprise_id}/articles/{article_id}/desactiver", response_model=ArticleLecture
)
def desactiver_article(
    entreprise_id: uuid.UUID,
    article_id: uuid.UUID,
    contexte: ContexteEntreprise = Depends(exiger_permission("article.archiver")),
    db: Session = Depends(get_db),
) -> ArticleLecture:
    service = ServiceStocks(db, contexte.entreprise_id)
    article = service.desactiver_article(article_id, auteur_id=contexte.utilisateur_id)
    db.commit()
    return _lecture_article(service, article)


@router.post(
    "/entreprises/{entreprise_id}/articles/{article_id}/reactiver", response_model=ArticleLecture
)
def reactiver_article(
    entreprise_id: uuid.UUID,
    article_id: uuid.UUID,
    contexte: ContexteEntreprise = Depends(exiger_permission("article.archiver")),
    db: Session = Depends(get_db),
) -> ArticleLecture:
    service = ServiceStocks(db, contexte.entreprise_id)
    article = service.reactiver_article(article_id, auteur_id=contexte.utilisateur_id)
    db.commit()
    return _lecture_article(service, article)


# --- Mouvements ------------------------------------------------------------------


@router.post(
    "/entreprises/{entreprise_id}/mouvements/entrees",
    response_model=MouvementStockLecture,
    status_code=status.HTTP_201_CREATED,
)
def creer_mouvement_entree(
    entreprise_id: uuid.UUID,
    donnees: MouvementEntreeCreation,
    contexte: ContexteEntreprise = Depends(exiger_permission("mouvement_stock.creer")),
    db: Session = Depends(get_db),
) -> MouvementStockLecture:
    service = ServiceStocks(db, contexte.entreprise_id)
    mouvement = service.creer_mouvement_entree(
        MouvementEntreeCreationDonnees(
            article_id=donnees.article_id,
            date_mouvement=donnees.date_mouvement,
            quantite=donnees.quantite,
            cout_unitaire=donnees.cout_unitaire,
            reference=donnees.reference,
            libelle=donnees.libelle,
            tiers_id=donnees.tiers_id,
            exercice_id=donnees.exercice_id,
        ),
        auteur_id=contexte.utilisateur_id,
    )
    db.commit()
    return MouvementStockLecture.model_validate(mouvement)


@router.post(
    "/entreprises/{entreprise_id}/mouvements/sorties",
    response_model=MouvementStockLecture,
    status_code=status.HTTP_201_CREATED,
)
def creer_mouvement_sortie(
    entreprise_id: uuid.UUID,
    donnees: MouvementSortieCreation,
    contexte: ContexteEntreprise = Depends(exiger_permission("mouvement_stock.creer")),
    db: Session = Depends(get_db),
) -> MouvementStockLecture:
    service = ServiceStocks(db, contexte.entreprise_id)
    mouvement = service.creer_mouvement_sortie(
        MouvementSortieCreationDonnees(
            article_id=donnees.article_id,
            date_mouvement=donnees.date_mouvement,
            quantite=donnees.quantite,
            reference=donnees.reference,
            libelle=donnees.libelle,
            tiers_id=donnees.tiers_id,
            exercice_id=donnees.exercice_id,
        ),
        auteur_id=contexte.utilisateur_id,
    )
    db.commit()
    return MouvementStockLecture.model_validate(mouvement)


@router.get("/entreprises/{entreprise_id}/mouvements", response_model=list[MouvementStockLecture])
def lister_mouvements(
    entreprise_id: uuid.UUID,
    article_id: uuid.UUID | None = None,
    type_mouvement: str | None = None,
    limite: int = 200,
    contexte: ContexteEntreprise = Depends(exiger_permission("mouvement_stock.consulter")),
    db: Session = Depends(get_db),
) -> list[MouvementStockLecture]:
    service = ServiceStocks(db, contexte.entreprise_id)
    return [
        MouvementStockLecture.model_validate(m)
        for m in service.lister_mouvements(article_id=article_id, type_mouvement=type_mouvement, limite=limite)
    ]


@router.get(
    "/entreprises/{entreprise_id}/mouvements/{mouvement_id}", response_model=MouvementStockLecture
)
def lire_mouvement(
    entreprise_id: uuid.UUID,
    mouvement_id: uuid.UUID,
    contexte: ContexteEntreprise = Depends(exiger_permission("mouvement_stock.consulter")),
    db: Session = Depends(get_db),
) -> MouvementStockLecture:
    service = ServiceStocks(db, contexte.entreprise_id)
    return MouvementStockLecture.model_validate(service.obtenir_mouvement(mouvement_id))


@router.get(
    "/entreprises/{entreprise_id}/mouvements/{mouvement_id}/lignes-consommation",
    response_model=list[LigneConsommationLotLecture],
)
def lister_lignes_consommation(
    entreprise_id: uuid.UUID,
    mouvement_id: uuid.UUID,
    contexte: ContexteEntreprise = Depends(exiger_permission("mouvement_stock.consulter")),
    db: Session = Depends(get_db),
) -> list[LigneConsommationLotLecture]:
    service = ServiceStocks(db, contexte.entreprise_id)
    return [
        LigneConsommationLotLecture.model_validate(l)
        for l in service.lister_lignes_consommation(mouvement_id)
    ]


@router.post(
    "/entreprises/{entreprise_id}/mouvements/{mouvement_id}/generer-ecriture",
    response_model=EcritureLecture,
    status_code=status.HTTP_201_CREATED,
)
def generer_ecriture_mouvement(
    entreprise_id: uuid.UUID,
    mouvement_id: uuid.UUID,
    donnees: GenerationEcritureMouvementDemande,
    contexte: ContexteEntreprise = Depends(exiger_permission("mouvement_stock.creer")),
    db: Session = Depends(get_db),
) -> EcritureLecture:
    service = ServiceStocks(db, contexte.entreprise_id)
    ecriture = service.generer_ecriture_mouvement(
        mouvement_id,
        journal_id=donnees.journal_id,
        compte_contrepartie_id=donnees.compte_contrepartie_id,
        auteur_id=contexte.utilisateur_id,
    )
    db.commit()
    return EcritureLecture.model_validate(ecriture)



# --- Inventaires physiques -------------------------------------------------------


def _lectures_inventaires(service: ServiceStocks, inventaires: list) -> list[InventairePhysiqueLecture]:
    valeurs = service.valeurs_ecart(inventaires)
    lectures = []
    for inv in inventaires:
        lecture = InventairePhysiqueLecture.model_validate(inv)
        lecture.valeur_ecart = valeurs.get(inv.id, Decimal("0"))
        lectures.append(lecture)
    return lectures


# Déclarées AVANT « /inventaires-physiques/{inventaire_id} » : sinon « apercu »
# et « lot » seraient lus comme un identifiant.
@router.get(
    "/entreprises/{entreprise_id}/inventaires-physiques/apercu",
    response_model=list[InventaireLigneApercu],
)
def apercu_inventaire(
    entreprise_id: uuid.UUID,
    exercice_id: uuid.UUID,
    date_inventaire: date,
    contexte: ContexteEntreprise = Depends(exiger_permission("inventaire_physique.consulter")),
    db: Session = Depends(get_db),
) -> list[InventaireLigneApercu]:
    """Stock théorique de chaque article à la date : base de la saisie des quantités comptées."""
    service = ServiceStocks(db, contexte.entreprise_id)
    return [InventaireLigneApercu.model_validate(l) for l in service.apercu_inventaire(exercice_id, date_inventaire)]


@router.post(
    "/entreprises/{entreprise_id}/inventaires-physiques/lot",
    response_model=list[InventairePhysiqueLecture],
    status_code=status.HTTP_201_CREATED,
)
def creer_inventaire_lot(
    entreprise_id: uuid.UUID,
    donnees: InventaireLotCreation,
    contexte: ContexteEntreprise = Depends(exiger_permission("inventaire_physique.creer")),
    db: Session = Depends(get_db),
) -> list[InventairePhysiqueLecture]:
    """Valide l'inventaire : écarts constatés, mouvements d'ajustement et écritures
    de régularisation validées, en une seule transaction (tout ou rien)."""
    service = ServiceStocks(db, contexte.entreprise_id)
    inventaires = service.creer_inventaire_lot(
        exercice_id=donnees.exercice_id,
        date_inventaire=donnees.date_inventaire,
        lignes=[(l.article_id, l.quantite_physique) for l in donnees.lignes],
        auteur_id=contexte.utilisateur_id,
    )
    resultat = _lectures_inventaires(service, inventaires)
    db.commit()
    return resultat


@router.post(
    "/entreprises/{entreprise_id}/inventaires-physiques",
    response_model=InventairePhysiqueLecture,
    status_code=status.HTTP_201_CREATED,
)
def creer_inventaire_physique(
    entreprise_id: uuid.UUID,
    donnees: InventairePhysiqueCreation,
    contexte: ContexteEntreprise = Depends(exiger_permission("inventaire_physique.creer")),
    db: Session = Depends(get_db),
) -> InventairePhysiqueLecture:
    service = ServiceStocks(db, contexte.entreprise_id)
    inventaire = service.creer_inventaire_physique(
        article_id=donnees.article_id,
        exercice_id=donnees.exercice_id,
        date_inventaire=donnees.date_inventaire,
        quantite_physique=donnees.quantite_physique,
        journal_id=donnees.journal_id,
        compte_contrepartie_id=donnees.compte_contrepartie_id,
        auteur_id=contexte.utilisateur_id,
    )
    resultat = _lectures_inventaires(service, [inventaire])[0]
    db.commit()
    return resultat


@router.get(
    "/entreprises/{entreprise_id}/inventaires-physiques",
    response_model=list[InventairePhysiqueLecture],
)
def lister_inventaires_physiques(
    entreprise_id: uuid.UUID,
    article_id: uuid.UUID | None = None,
    exercice_id: uuid.UUID | None = None,
    contexte: ContexteEntreprise = Depends(exiger_permission("inventaire_physique.consulter")),
    db: Session = Depends(get_db),
) -> list[InventairePhysiqueLecture]:
    service = ServiceStocks(db, contexte.entreprise_id)
    return _lectures_inventaires(
        service, service.lister_inventaires_physiques(article_id=article_id, exercice_id=exercice_id)
    )


@router.get(
    "/entreprises/{entreprise_id}/inventaires-physiques/{inventaire_id}",
    response_model=InventairePhysiqueLecture,
)
def lire_inventaire_physique(
    entreprise_id: uuid.UUID,
    inventaire_id: uuid.UUID,
    contexte: ContexteEntreprise = Depends(exiger_permission("inventaire_physique.consulter")),
    db: Session = Depends(get_db),
) -> InventairePhysiqueLecture:
    service = ServiceStocks(db, contexte.entreprise_id)
    return _lectures_inventaires(service, [service.obtenir_inventaire_physique(inventaire_id)])[0]