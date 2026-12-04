/**
 * Types alignés à la main sur app/modules/stocks/schemas.py.
 */

export type MethodeValorisation = "cmup" | "fifo";

export type TypeMouvement = "entree" | "sortie";

export interface Article {
  id: string;
  entreprise_id: string;
  code: string;
  libelle: string;
  unite: string;
  methode_valorisation: MethodeValorisation;
  compte_stock_id: string;
  actif: boolean;
  quantite_en_stock: string; // Decimal sérialisé en chaîne par Pydantic
  cout_unitaire_moyen: string;
  valeur_stock: string;
  cree_le: string;
  categorie_id: string | null;
  seuil_alerte: string;
  // Calculés par le backend (jamais saisis).
  categorie_nom: string | null;
  statut_stock: StatutStock;
}

export type StatutStock = "en_stock" | "stock_bas" | "rupture";

export interface CategorieArticle {
  id: string;
  entreprise_id: string;
  nom: string;
  compte_stock_id: string;
  compte_variation_id: string | null;
  actif: boolean;
}

export interface CategorieArticleCreation {
  nom: string;
  compte_stock_id: string;
  compte_variation_id: string;
}

export interface EcartCoherenceStock {
  compte_id: string;
  numero_compte: string;
  intitule_compte: string;
  valeur_module: string;
  solde_comptable: string;
  ecart: string;
}

export interface ControleCoherenceStock {
  exercice_id: string;
  coherent: boolean;
  valeur_module: string;
  solde_comptable: string;
  mouvements_non_comptabilises: number;
  ecarts: EcartCoherenceStock[];
}

export interface ArticleCreation {
  code: string;
  libelle: string;
  unite: string;
  methode_valorisation: MethodeValorisation;
  categorie_id?: string | null;
  compte_stock_id?: string | null;
  seuil_alerte?: string;
}

export interface ArticleMiseAJour {
  libelle?: string | null;
  unite?: string | null;
  seuil_alerte?: string | null;
}

export interface MouvementEntreeCreation {
  // V7 : exercice actif ; ajouté automatiquement par l'API (la date doit y rester).
  exercice_id?: string | null;
  article_id: string;
  date_mouvement: string;
  quantite: string;
  cout_unitaire: string;
  reference?: string | null;
  libelle?: string | null;
  tiers_id?: string | null;
}

export interface MouvementSortieCreation {
  exercice_id?: string | null;
  article_id: string;
  date_mouvement: string;
  quantite: string;
  reference?: string | null;
  libelle?: string | null;
  tiers_id?: string | null;
}

export interface MouvementStock {
  id: string;
  entreprise_id: string;
  article_id: string;
  type_mouvement: TypeMouvement;
  date_mouvement: string;
  quantite: string;
  cout_unitaire: string;
  cout_total: string;
  reference: string | null;
  libelle: string | null;
  tiers_id: string | null;
  ecriture_id: string | null;
  cree_le: string;
}

export interface LigneConsommationLot {
  id: string;
  mouvement_sortie_id: string;
  lot_id: string;
  quantite_consommee: string;
  cout_unitaire: string;
}

export interface GenerationEcritureMouvementDemande {
  journal_id: string;
  compte_contrepartie_id: string;
}

export interface InventairePhysiqueCreation {
  article_id: string;
  exercice_id: string;
  date_inventaire: string;
  quantite_physique: string;
  journal_id?: string | null;
  compte_contrepartie_id?: string | null;
}

export interface InventairePhysique {
  id: string;
  entreprise_id: string;
  article_id: string;
  exercice_id: string;
  date_inventaire: string;
  quantite_theorique: string;
  quantite_physique: string;
  ecart: string;
  // V7 : écart en valeur (+ surplus, − manquant).
  valeur_ecart?: string;
  mouvement_ajustement_id: string | null;
  cree_le: string;
}

// --- V7 : inventaire physique en lot ----------------------------------------------

export interface InventaireLigneApercu {
  article_id: string;
  code: string;
  libelle: string;
  unite: string;
  quantite_theorique: string;
  cout_unitaire: string;
  valeur_theorique: string;
}

export interface InventaireLotCreation {
  exercice_id: string;
  date_inventaire: string;
  lignes: { article_id: string; quantite_physique: string }[];
}