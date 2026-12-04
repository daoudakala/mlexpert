<script setup lang="ts">
/**
 * Stocks : vue d'ensemble (cartes), articles (quantité, valeur et statut
 * calculés par le logiciel, jamais saisis) et derniers mouvements.
 * Tout est présenté pour l'exercice sélectionné : le stock de fin d'un
 * exercice est automatiquement le stock d'ouverture du suivant.
 */
import { computed, reactive, ref } from "vue";
import { useRouter } from "vue-router";

import { messageErreur } from "@/core/api/erreurs";
import { useAuth } from "@/core/auth/useAuth";
import { useExerciceActif } from "@/core/exercice/useExerciceActif";
import BaseDataTable, { type ColonneTable } from "@/core/ui/BaseDataTable.vue";
import BoutonAction from "@/core/ui/BoutonAction.vue";
import ConfirmDialog from "@/core/ui/ConfirmDialog.vue";
import { formaterMontant } from "@/core/ui/formatage";
import { useComptesEntreprise } from "@/modules/comptabilite/api";
import {
  useCategoriesArticle,
  useControleCoherenceStock,
  useCreerCategorie,
  useDerniersMouvements,
  useListeArticles,
  useMutationsArticles,
} from "./api";
import type { Article, MethodeValorisation, StatutStock } from "./types";

const router = useRouter();
const { contexteActif, aPermission } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);
const { exerciceId } = useExerciceActif();

const actifsSeulement = ref(true);
const recherche = ref("");

const { data: articles, isPending } = useListeArticles(entrepriseId, actifsSeulement, exerciceId);
const { data: toutesLesLignes } = useListeArticles(entrepriseId, ref(false), exerciceId);
const { data: categories } = useCategoriesArticle(entrepriseId);
const { data: controle } = useControleCoherenceStock(entrepriseId, exerciceId);
const { data: derniers } = useDerniersMouvements(entrepriseId);
const { data: comptes } = useComptesEntreprise(entrepriseId);
const { creer, modifier, desactiver, reactiver } = useMutationsArticles(entrepriseId);
const creerCategorie = useCreerCategorie(entrepriseId);

const comptesStock = computed(() => (comptes.value ?? []).filter((c) => c.classe === 3));
const comptesVariation = computed(() =>
  (comptes.value ?? []).filter((c) => c.classe === 6 || c.classe === 7),
);
const categoriesActives = computed(() => (categories.value ?? []).filter((c) => c.actif));

// --- Cartes ---------------------------------------------------------------
const actifs = computed(() => (toutesLesLignes.value ?? []).filter((a) => a.actif));
const valeurTotale = computed(() => actifs.value.reduce((s, a) => s + Number(a.valeur_stock), 0));
const nombreStockBas = computed(() => actifs.value.filter((a) => a.statut_stock === "stock_bas").length);
const nombreRupture = computed(() => actifs.value.filter((a) => a.statut_stock === "rupture").length);

// --- Tableau --------------------------------------------------------------
const lignes = computed(() => {
  const q = recherche.value.trim().toLowerCase();
  const liste = articles.value ?? [];
  if (!q) return liste;
  return liste.filter((a) =>
    [a.code, a.libelle, a.categorie_nom ?? ""].some((v) => v.toLowerCase().includes(q)),
  );
});

const colonnes: ColonneTable<Article>[] = [
  { cle: "code", libelle: "Code" },
  { cle: "libelle", libelle: "Libellé" },
  { cle: "unite", libelle: "Unité" },
  { cle: "methode_valorisation", libelle: "Méthode" },
  { cle: "quantite_en_stock", libelle: "Quantité en stock" },
  { cle: "valeur_stock", libelle: "Valeur du stock" },
  { cle: "statut_stock", libelle: "Statut" },
];

const libellesMethode: Record<string, string> = { cmup: "CMUP", fifo: "FIFO" };
const libellesStatut: Record<StatutStock, string> = {
  en_stock: "En stock",
  stock_bas: "Stock bas",
  rupture: "Rupture",
};
const classesStatut: Record<StatutStock, string> = {
  en_stock: "bg-success/10 text-success",
  stock_bas: "bg-warning-bg text-warning",
  rupture: "bg-danger/10 text-danger",
};

function formaterQuantite(valeur: string | number): string {
  return Number(valeur).toLocaleString("fr-FR", { maximumFractionDigits: 3 });
}

const erreurAction = ref<string | null>(null);

function ouvrir(ligne: Article): void {
  router.push({ name: "stocks.article", params: { id: ligne.id } });
}

// --- Nouvel article -------------------------------------------------------
const articleOuvert = ref(false);
const formulaire = reactive({
  code: "",
  libelle: "",
  unite: "",
  methode_valorisation: "cmup" as MethodeValorisation,
  categorie_id: "",
  compte_stock_id: "",
  seuil_alerte: "0",
});
const erreurArticle = ref<string | null>(null);

const categorieChoisie = computed(() =>
  categoriesActives.value.find((c) => c.id === formulaire.categorie_id),
);
function libelleCompte(id: string | null | undefined): string {
  const c = (comptes.value ?? []).find((x) => x.id === id);
  return c ? `${c.numero} — ${c.libelle}` : "";
}

async function soumettreArticle(): Promise<void> {
  erreurArticle.value = null;
  try {
    await creer.mutateAsync({
      code: formulaire.code,
      libelle: formulaire.libelle,
      unite: formulaire.unite,
      methode_valorisation: formulaire.methode_valorisation,
      categorie_id: formulaire.categorie_id || null,
      compte_stock_id: formulaire.categorie_id ? null : formulaire.compte_stock_id || null,
      seuil_alerte: formulaire.seuil_alerte || "0",
    });
    articleOuvert.value = false;
    Object.assign(formulaire, {
      code: "",
      libelle: "",
      unite: "",
      methode_valorisation: "cmup",
      categorie_id: "",
      compte_stock_id: "",
      seuil_alerte: "0",
    });
  } catch (e) {
    erreurArticle.value = messageErreur(e);
  }
}

// --- Nouvelle catégorie ---------------------------------------------------
const categorieOuverte = ref(false);
const formCategorie = reactive({ nom: "", compte_stock_id: "", compte_variation_id: "" });
const erreurCategorie = ref<string | null>(null);

async function soumettreCategorie(): Promise<void> {
  erreurCategorie.value = null;
  try {
    const cree = await creerCategorie.mutateAsync({ ...formCategorie });
    categorieOuverte.value = false;
    Object.assign(formCategorie, { nom: "", compte_stock_id: "", compte_variation_id: "" });
    formulaire.categorie_id = cree.id; // la catégorie vient d'être créée pour cet article
  } catch (e) {
    erreurCategorie.value = messageErreur(e);
  }
}

// --- Modifier -------------------------------------------------------------
const articleModifie = ref<Article | null>(null);
const formModif = reactive({ libelle: "", unite: "", seuil_alerte: "0" });
const erreurModif = ref<string | null>(null);

function ouvrirModification(a: Article): void {
  articleModifie.value = a;
  formModif.libelle = a.libelle;
  formModif.unite = a.unite;
  formModif.seuil_alerte = String(Number(a.seuil_alerte));
  erreurModif.value = null;
}

async function soumettreModification(): Promise<void> {
  if (!articleModifie.value) return;
  erreurModif.value = null;
  try {
    await modifier.mutateAsync({
      id: articleModifie.value.id,
      donnees: { libelle: formModif.libelle, unite: formModif.unite, seuil_alerte: formModif.seuil_alerte || "0" },
    });
    articleModifie.value = null;
  } catch (e) {
    erreurModif.value = messageErreur(e);
  }
}

// --- Désactiver / réactiver ----------------------------------------------
// Deux refs distincts : ConfirmDialog émet update:ouvert=false AVANT confirmer.
const articleADesactiver = ref<Article | null>(null);
const confirmationOuverte = ref(false);
function demanderDesactivation(a: Article): void {
  articleADesactiver.value = a;
  confirmationOuverte.value = true;
}
async function confirmerDesactivation(): Promise<void> {
  if (!articleADesactiver.value) return;
  erreurAction.value = null;
  try {
    await desactiver.mutateAsync(articleADesactiver.value.id);
  } catch (e) {
    erreurAction.value = messageErreur(e);
  }
  articleADesactiver.value = null;
}
async function reactiverArticle(a: Article): Promise<void> {
  erreurAction.value = null;
  try {
    await reactiver.mutateAsync(a.id);
  } catch (e) {
    erreurAction.value = messageErreur(e);
  }
}

// --- Derniers mouvements ----------------------------------------------------
const articlesParId = computed(() => {
  const m = new Map<string, Article>();
  for (const a of toutesLesLignes.value ?? []) m.set(a.id, a);
  return m;
});
function dateCourte(iso: string): string {
  const [a, m, j] = iso.split("-");
  return `${j}/${m}/${a}`;
}
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <p class="text-xs font-medium uppercase tracking-wide text-text-muted">Stocks</p>
        <h1 class="text-xl font-semibold text-text">Articles en stock</h1>
        <p class="mt-0.5 text-xs text-text-muted">
          Quantités, valeurs et statuts sont calculés à partir des mouvements — jamais saisis.
        </p>
      </div>
      <div class="flex gap-2">
        <router-link
          v-if="aPermission('inventaire_physique.creer')"
          :to="{ name: 'stocks.inventaire' }"
          class="rounded-md border border-border px-3 py-1.5 text-sm font-medium text-text hover:bg-surface-muted"
        >
          Inventaire physique
        </router-link>
        <button
          v-if="aPermission('article.creer')"
          type="button"
          class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover"
          @click="articleOuvert = !articleOuvert"
        >
          Nouvel article
        </button>
      </div>
    </div>

    <!-- Alerte de cohérence stock / comptabilité -->
    <div
      v-if="controle && !controle.coherent"
      class="rounded-lg border border-warning border-l-4 bg-warning-bg p-4 text-sm"
    >
      <p class="font-medium text-text">
        Le stock ne correspond pas à la comptabilité sur cet exercice.
      </p>
      <p class="mt-1 text-text-muted">
        Valeur du stock : {{ formaterMontant(controle.valeur_module) }} — solde des comptes de stock
        (grand livre) : {{ formaterMontant(controle.solde_comptable) }}.
        <span v-if="controle.mouvements_non_comptabilises > 0">
          {{ controle.mouvements_non_comptabilises }} mouvement(s) sans écriture comptable.
        </span>
      </p>
      <ul class="mt-2 space-y-0.5 text-xs text-text-muted">
        <li v-for="e in controle.ecarts" :key="e.compte_id" class="tabular-nums">
          {{ e.numero_compte }} {{ e.intitule_compte }} : stock {{ formaterMontant(e.valeur_module) }} /
          comptabilité {{ formaterMontant(e.solde_comptable) }} (écart {{ formaterMontant(e.ecart) }})
        </li>
      </ul>
    </div>
    <p v-else-if="controle" class="text-xs text-success">
      ✓ La valeur du stock est égale au solde des comptes de stock du grand livre.
    </p>

    <div class="grid gap-3 sm:grid-cols-3">
      <div class="rounded-lg border border-border bg-surface p-4">
        <p class="text-xs text-text-muted">Valeur du stock</p>
        <p class="mt-1 text-2xl font-semibold tabular-nums text-text">
          {{ formaterMontant(valeurTotale) || "0" }}
        </p>
      </div>
      <div class="rounded-lg border border-border bg-surface p-4">
        <p class="text-xs text-text-muted">Articles actifs</p>
        <p class="mt-1 text-2xl font-semibold tabular-nums text-text">{{ actifs.length }}</p>
      </div>
      <div class="rounded-lg border border-border bg-surface p-4">
        <p class="text-xs text-text-muted">Stock bas</p>
        <p
          class="mt-1 text-2xl font-semibold tabular-nums"
          :class="nombreStockBas + nombreRupture > 0 ? 'text-warning' : 'text-text'"
        >
          {{ nombreStockBas }}
        </p>
        <p v-if="nombreRupture > 0" class="text-xs text-danger">{{ nombreRupture }} en rupture</p>
      </div>
    </div>

    <!-- Nouvel article -->
    <form
      v-if="articleOuvert"
      class="space-y-4 rounded-lg border border-border bg-surface p-6"
      @submit.prevent="soumettreArticle"
    >
      <div class="grid grid-cols-3 gap-4">
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Référence</label>
          <input v-model="formulaire.code" required maxlength="30" class="w-full rounded-md border border-border px-3 py-2 text-text" />
        </div>
        <div class="col-span-2">
          <label class="mb-1 block text-sm font-medium text-text">Nom</label>
          <input v-model="formulaire.libelle" required class="w-full rounded-md border border-border px-3 py-2 text-text" />
        </div>
      </div>
      <div class="grid grid-cols-3 gap-4">
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Catégorie</label>
          <select v-model="formulaire.categorie_id" class="w-full rounded-md border border-border px-3 py-2 text-text">
            <option value="">— Sans catégorie —</option>
            <option v-for="c in categoriesActives" :key="c.id" :value="c.id">{{ c.nom }}</option>
          </select>
          <button type="button" class="mt-1 text-xs text-primary hover:underline" @click="categorieOuverte = true">
            + Nouvelle catégorie
          </button>
        </div>
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Unité</label>
          <input v-model="formulaire.unite" required placeholder="ex: kg, unité, carton" class="w-full rounded-md border border-border px-3 py-2 text-text" />
        </div>
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Seuil d'alerte</label>
          <input v-model="formulaire.seuil_alerte" type="number" min="0" step="any" class="w-full rounded-md border border-border px-3 py-2 text-text" />
        </div>
      </div>
      <div class="grid grid-cols-3 gap-4">
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Méthode de valorisation</label>
          <select v-model="formulaire.methode_valorisation" class="w-full rounded-md border border-border px-3 py-2 text-text">
            <option value="cmup">CMUP (coût moyen pondéré)</option>
            <option value="fifo">FIFO (premier entré, premier sorti)</option>
          </select>
        </div>
        <div class="col-span-2">
          <label class="mb-1 block text-sm font-medium text-text">Compte de stock</label>
          <p v-if="categorieChoisie" class="rounded-md bg-surface-muted px-3 py-2 text-sm text-text">
            {{ libelleCompte(categorieChoisie.compte_stock_id) }}
            <span class="text-xs text-text-muted"> (repris de la catégorie)</span>
          </p>
          <select v-else v-model="formulaire.compte_stock_id" required class="w-full rounded-md border border-border px-3 py-2 text-text">
            <option value="" disabled>Choisir un compte de classe 3</option>
            <option v-for="c in comptesStock" :key="c.id" :value="c.id">{{ c.numero }} — {{ c.libelle }}</option>
          </select>
        </div>
      </div>
      <p class="text-xs text-text-muted">
        La quantité n'est jamais saisie : elle résulte des entrées et sorties. Les écritures comptables
        sont générées automatiquement à chaque mouvement si l'article a une catégorie.
      </p>
      <p v-if="erreurArticle" class="text-sm text-danger">{{ erreurArticle }}</p>
      <div class="flex justify-end gap-2">
        <button type="button" class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted" @click="articleOuvert = false">
          Annuler
        </button>
        <button type="submit" :disabled="creer.isPending.value" class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60">
          Créer
        </button>
      </div>
    </form>

    <div class="flex flex-wrap items-center gap-4">
      <label class="flex items-center gap-2 text-sm text-text-muted">
        <input v-model="actifsSeulement" type="checkbox" />
        Actifs seulement
      </label>
      <input
        v-model="recherche"
        placeholder="Rechercher (référence, nom, catégorie)…"
        class="w-72 rounded-md border border-border bg-surface px-3 py-1.5 text-sm text-text focus:outline-none focus:ring-2 focus:ring-primary/40"
      />
    </div>

    <p v-if="erreurAction" class="text-sm text-danger">{{ erreurAction }}</p>

    <BaseDataTable
      :colonnes="colonnes"
      :lignes="lignes"
      :chargement="isPending"
      message-vide="Aucun article pour le moment."
      @ligne-cliquee="ouvrir"
    >
      <template #cell-libelle="{ ligne }">
        <span class="font-medium text-text">{{ ligne.libelle }}</span>
        <span v-if="ligne.categorie_nom" class="block text-xs text-text-muted">{{ ligne.categorie_nom }}</span>
      </template>
      <template #cell-methode_valorisation="{ valeur }">{{ libellesMethode[valeur as string] }}</template>
      <template #cell-quantite_en_stock="{ valeur }">
        <span class="tabular-nums">{{ formaterQuantite(valeur as string) }}</span>
      </template>
      <template #cell-valeur_stock="{ valeur }">
        <span class="tabular-nums">{{ formaterMontant(valeur as string) }}</span>
      </template>
      <template #cell-statut_stock="{ ligne }">
        <div class="flex flex-wrap items-center gap-2" @click.stop>
          <span
            v-if="ligne.actif"
            class="rounded-full px-2 py-0.5 text-xs font-medium"
            :class="classesStatut[ligne.statut_stock]"
          >
            {{ libellesStatut[ligne.statut_stock] }}
          </span>
          <span v-else class="rounded-full bg-surface-muted px-2 py-0.5 text-xs font-medium text-text-muted">
            Désactivé
          </span>
          <BoutonAction v-if="aPermission('article.modifier')" icone="modifier" @click="ouvrirModification(ligne)">
            Modifier
          </BoutonAction>
          <BoutonAction
            v-if="ligne.actif && aPermission('article.archiver')"
            variante="danger"
            icone="desactiver"
            @click="demanderDesactivation(ligne)"
          >
            Désactiver
          </BoutonAction>
          <BoutonAction
            v-else-if="!ligne.actif && aPermission('article.archiver')"
            variante="primaire"
            icone="reactiver"
            @click="reactiverArticle(ligne)"
          >
            Réactiver
          </BoutonAction>
        </div>
      </template>
    </BaseDataTable>

    <!-- Derniers mouvements -->
    <section class="space-y-2">
      <h2 class="text-sm font-semibold text-text">Derniers mouvements</h2>
      <div class="overflow-hidden rounded-lg border border-border bg-surface">
        <table class="w-full text-sm">
          <thead class="bg-surface-muted text-left text-xs uppercase tracking-wide text-text-muted">
            <tr>
              <th class="px-3 py-2">Date</th>
              <th class="px-3 py-2">Article</th>
              <th class="px-3 py-2">Type</th>
              <th class="px-3 py-2 text-right">Quantité</th>
              <th class="px-3 py-2 text-right">Valeur</th>
              <th class="px-3 py-2">Écriture</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in derniers ?? []" :key="m.id" class="border-t border-border">
              <td class="px-3 py-2 tabular-nums text-text-muted">{{ dateCourte(m.date_mouvement) }}</td>
              <td class="px-3 py-2 text-text">
                {{ articlesParId.get(m.article_id)?.libelle ?? "—" }}
              </td>
              <td class="px-3 py-2">
                <span :class="m.type_mouvement === 'entree' ? 'text-success' : 'text-danger'">
                  {{ m.type_mouvement === "entree" ? "Entrée" : "Sortie" }}
                </span>
              </td>
              <td class="px-3 py-2 text-right tabular-nums">{{ formaterQuantite(m.quantite) }}</td>
              <td class="px-3 py-2 text-right tabular-nums">{{ formaterMontant(m.cout_total) }}</td>
              <td class="px-3 py-2 text-xs" :class="m.ecriture_id ? 'text-success' : 'text-warning'">
                {{ m.ecriture_id ? "Comptabilisé" : "Non comptabilisé" }}
              </td>
            </tr>
            <tr v-if="!derniers?.length">
              <td colspan="6" class="px-3 py-4 text-center text-text-muted">Aucun mouvement pour le moment.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Modale : nouvelle catégorie -->
    <div v-if="categorieOuverte" class="fixed inset-0 z-40 flex items-center justify-center bg-black/40 p-4">
      <form class="w-full max-w-lg space-y-4 rounded-lg bg-surface p-6 shadow-xl" @submit.prevent="soumettreCategorie">
        <h2 class="text-base font-semibold text-text">Nouvelle catégorie d'articles</h2>
        <p class="text-xs text-text-muted">
          Les comptes sont saisis une seule fois : tous les articles de la catégorie les reprennent.
        </p>
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Nom</label>
          <input v-model="formCategorie.nom" required maxlength="100" class="w-full rounded-md border border-border px-3 py-2 text-text" />
        </div>
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Compte de stock (classe 3)</label>
          <select v-model="formCategorie.compte_stock_id" required class="w-full rounded-md border border-border px-3 py-2 text-text">
            <option value="" disabled>Choisir un compte</option>
            <option v-for="c in comptesStock" :key="c.id" :value="c.id">{{ c.numero }} — {{ c.libelle }}</option>
          </select>
        </div>
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Compte de variation de stock (ex. 603x)</label>
          <select v-model="formCategorie.compte_variation_id" required class="w-full rounded-md border border-border px-3 py-2 text-text">
            <option value="" disabled>Choisir un compte de classe 6 ou 7</option>
            <option v-for="c in comptesVariation" :key="c.id" :value="c.id">{{ c.numero }} — {{ c.libelle }}</option>
          </select>
        </div>
        <p v-if="erreurCategorie" class="text-sm text-danger">{{ erreurCategorie }}</p>
        <div class="flex justify-end gap-2">
          <button type="button" class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted" @click="categorieOuverte = false">
            Annuler
          </button>
          <button type="submit" :disabled="creerCategorie.isPending.value" class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60">
            Créer la catégorie
          </button>
        </div>
      </form>
    </div>

    <!-- Modale : modifier -->
    <div v-if="articleModifie" class="fixed inset-0 z-40 flex items-center justify-center bg-black/40 p-4">
      <form class="w-full max-w-md space-y-4 rounded-lg bg-surface p-6 shadow-xl" @submit.prevent="soumettreModification">
        <h2 class="text-base font-semibold text-text">Modifier {{ articleModifie.code }}</h2>
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Nom</label>
          <input v-model="formModif.libelle" required class="w-full rounded-md border border-border px-3 py-2 text-text" />
        </div>
        <div class="grid grid-cols-2 gap-4">
          <div>
            <label class="mb-1 block text-sm font-medium text-text">Unité</label>
            <input v-model="formModif.unite" required class="w-full rounded-md border border-border px-3 py-2 text-text" />
          </div>
          <div>
            <label class="mb-1 block text-sm font-medium text-text">Seuil d'alerte</label>
            <input v-model="formModif.seuil_alerte" type="number" min="0" step="any" class="w-full rounded-md border border-border px-3 py-2 text-text" />
          </div>
        </div>
        <p v-if="erreurModif" class="text-sm text-danger">{{ erreurModif }}</p>
        <div class="flex justify-end gap-2">
          <button type="button" class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted" @click="articleModifie = null">
            Annuler
          </button>
          <button type="submit" :disabled="modifier.isPending.value" class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60">
            Enregistrer
          </button>
        </div>
      </form>
    </div>

    <ConfirmDialog
      v-model:ouvert="confirmationOuverte"
      titre="Désactiver cet article ?"
      :message="`L'article ${articleADesactiver?.code} n'apparaîtra plus dans les listes actives.`"
      libelle-confirmer="Désactiver"
      dangereux
      @confirmer="confirmerDesactivation"
    />
  </div>
</template>