<script setup lang="ts">
/**
 * Plan comptable de l'entreprise (consultation) : référentiel par défaut
 * + comptes ajoutés par l'entreprise. Point III du cahier V2 : plus de
 * création de sous-compte, plus de désactivation, plus de colonne
 * « Origine » ni de marqueur « Lettrable ».
 *
 * Alimentation : compte par compte (formulaire "Nouveau compte", sans
 * compte parent) ou en masse par import CSV/Excel (numéro, libellé) — le
 * parent éventuel reste déduit du numéro côté backend.
 *
 * Le plan comptable d'un cabinet peut compter plusieurs centaines de
 * comptes une fois le référentiel importé : le tableau est donc paginé
 * (page suivante/précédente, comme `JournalActivitePage.vue` — pas de
 * numérotation de pages, le backend ne renvoie pas de total) et filtrable
 * par recherche texte sur le numéro OU le libellé, et par classe SYSCOHADA
 * (1 à 9).
 */
import { computed, reactive, ref, watch } from "vue";

import { useAuth } from "@/core/auth/useAuth";
import { messageErreur } from "@/core/api/erreurs";
import BaseDataTable, { type ColonneTable } from "@/core/ui/BaseDataTable.vue";
import ConfirmDialog from "@/core/ui/ConfirmDialog.vue";
import StatutBadge from "@/core/ui/StatutBadge.vue";
import { exporterPlanComptable, useComptesEntreprise, useMutationsComptes, type FiltresComptes } from "./api";
import type { Compte, CompteImportResultat } from "./types";

const { contexteActif, aPermission } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);

// Liste affichée dans le tableau : paginée + recherche texte (numéro ou
// libellé) + classe, requête distincte de la liste affichée.
const TAILLE_PAGE = 50;
const filtres = reactive<FiltresComptes>({ recherche: "", classe: null, limite: TAILLE_PAGE, decalage: 0 });
const rechercheSaisie = ref("");
const { data: comptes, isLoading } = useComptesEntreprise(entrepriseId, computed(() => filtres));
const { creer, modifier, supprimer, reafficher, importer } = useMutationsComptes(entrepriseId);

// V7 : afficher aussi les comptes masqués / désactivés (pour pouvoir les réafficher).
const afficherMasques = ref(false);
watch(afficherMasques, (v) => {
  filtres.actifs_seulement = v ? false : undefined;
  filtres.decalage = 0;
});

// Recherche interactive (au fil de la saisie), avec un petit délai pour ne
// pas déclencher une requête à chaque frappe — seulement une fois que la
// personne a marqué une pause de 300 ms. `watch` plutôt qu'un gestionnaire
// @input : se redéclenche aussi si `rechercheSaisie` est vidé autrement
// (ex. un bouton "Effacer" ajouté plus tard).
let delaiRecherche: ReturnType<typeof setTimeout> | undefined;
watch(rechercheSaisie, (valeur) => {
  clearTimeout(delaiRecherche);
  delaiRecherche = setTimeout(() => {
    filtres.recherche = valeur.trim();
    filtres.decalage = 0;
  }, 300);
});

// Le filtre par classe s'applique immédiatement (un <select>, pas de
// saisie à tempériser).
function filtrerParClasse(e: Event): void {
  const valeur = (e.target as HTMLSelectElement).value;
  filtres.classe = valeur ? Number(valeur) : null;
  filtres.decalage = 0;
}

function pagePrecedente(): void {
  filtres.decalage = Math.max(0, (filtres.decalage ?? 0) - TAILLE_PAGE);
}

function pageSuivante(): void {
  if ((comptes.value ?? []).length < TAILLE_PAGE) return;
  filtres.decalage = (filtres.decalage ?? 0) + TAILLE_PAGE;
}

const colonnes: ColonneTable<Compte>[] = [
  { cle: "numero", libelle: "Numéro" },
  { cle: "libelle", libelle: "Libellé" },
  { cle: "classe", libelle: "Classe" },
  { cle: "est_collectif", libelle: "Collectif" },
  { cle: "actif", libelle: "Statut" },
];

const formulaireOuvert = ref(false);
const formulaire = reactive({
  numero: "",
  libelle: "",
  classe: 4,
  est_collectif: false,
});
const erreur = ref<string | null>(null);

async function soumettre(): Promise<void> {
  erreur.value = null;
  try {
    await creer.mutateAsync({ ...formulaire, lettrable: formulaire.est_collectif, compte_parent_id: null });
    formulaireOuvert.value = false;
    formulaire.numero = "";
    formulaire.libelle = "";
    formulaire.classe = 4;
    formulaire.est_collectif = false;
  } catch (e) {
    erreur.value = messageErreur(e);
  }
}

// --- V6 : modification / suppression d'un compte SANS écriture -----------

// V7 : les boutons restent visibles pour tout compte de l'entreprise ; si le compte
// porte des écritures, le clic affiche le message de refus (le backend le refuse aussi).
// Tous les comptes (propres à l'entreprise OU du plan global) se modifient et se
// suppriment, sauf s'ils portent des écritures. Pour un compte du plan global :
// « modifier » = libellé propre à l'entreprise, « supprimer » = masquer pour elle.
function estModifiable(c: Compte): boolean {
  return !c.masque && aPermission("compte.creer");
}
function estSupprimable(c: Compte): boolean {
  return !c.masque && aPermission("compte.archiver");
}
function estReaffichable(c: Compte): boolean {
  return !!c.masque && aPermission("compte.archiver");
}
// Style commun des boutons d'action de ligne : bouton discret à bordure, icône + texte,
// teinte au survol, anneau de focus clavier.
const classeBouton =
  "inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-xs font-medium " +
  "transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-primary";

const estGlobal = (c: Compte | null): boolean => !!c && !c.entreprise_id;

async function reafficherCompte(c: Compte): Promise<void> {
  erreurAction.value = null;
  try {
    await reafficher.mutateAsync(c.id);
  } catch (e) {
    erreurAction.value = messageErreur(e);
  }
}

const MSG_COMPTE_UTILISE = "Ce compte comporte des écritures et ne peut être %action%";

const compteEnEdition = ref<Compte | null>(null);
const edition = reactive({ libelle: "", est_collectif: false });
const erreurEdition = ref<string | null>(null);

function ouvrirEdition(c: Compte): void {
  if (c.utilise) {
    erreurAction.value = MSG_COMPTE_UTILISE.replace("%action%", "modifié");
    return;
  }
  erreurAction.value = null;
  compteEnEdition.value = c;
  edition.libelle = c.libelle;
  edition.est_collectif = c.est_collectif;
  erreurEdition.value = null;
  formulaireOuvert.value = false;
  importOuvert.value = false;
}

async function soumettreEdition(): Promise<void> {
  if (!compteEnEdition.value) return;
  erreurEdition.value = null;
  try {
    await modifier.mutateAsync({
      id: compteEnEdition.value.id,
      // Compte du plan global : seul le libellé change (pour cette entreprise).
      donnees: estGlobal(compteEnEdition.value)
        ? { libelle: edition.libelle.trim() }
        : {
            libelle: edition.libelle.trim(),
            lettrable: edition.est_collectif,
            est_collectif: edition.est_collectif,
          },
    });
    compteEnEdition.value = null;
  } catch (e) {
    erreurEdition.value = messageErreur(e);
  }
}

const compteASupprimer = ref<Compte | null>(null);
const suppressionOuverte = ref(false);
const erreurAction = ref<string | null>(null);

function demanderSuppression(c: Compte): void {
  if (c.utilise) {
    erreurAction.value = MSG_COMPTE_UTILISE.replace("%action%", "supprimé");
    return;
  }
  erreurAction.value = null;
  compteASupprimer.value = c;
  suppressionOuverte.value = true;
}

async function confirmerSuppression(): Promise<void> {
  if (!compteASupprimer.value) return;
  erreurAction.value = null;
  try {
    await supprimer.mutateAsync(compteASupprimer.value.id);
  } catch (e) {
    erreurAction.value = messageErreur(e);
  }
  compteASupprimer.value = null;
}

const exportEnCours = ref(false);
const erreurExport = ref<string | null>(null);
async function exporter(): Promise<void> {
  exportEnCours.value = true;
  erreurExport.value = null;
  try {
    await exporterPlanComptable(entrepriseId);
  } catch (e) {
    erreurExport.value = messageErreur(e);
  } finally {
    exportEnCours.value = false;
  }
}

// --- Import du plan comptable (CSV/Excel) -------------------------------

const importOuvert = ref(false);
const fichierImport = ref<File | null>(null);
const erreurImport = ref<string | null>(null);
const resultatImport = ref<CompteImportResultat | null>(null);

function choisirFichier(e: Event): void {
  fichierImport.value = (e.target as HTMLInputElement).files?.[0] ?? null;
}

async function soumettreImport(): Promise<void> {
  if (!fichierImport.value) return;
  erreurImport.value = null;
  resultatImport.value = null;
  try {
    resultatImport.value = await importer.mutateAsync(fichierImport.value);
    fichierImport.value = null;
  } catch (e) {
    erreurImport.value = messageErreur(e);
  }
}

</script>

<template>
  <div class="space-y-4">
    <div class="flex items-center justify-between">
      <h1 class="text-lg font-semibold text-text">Plan comptable</h1>
      <div class="flex gap-2">
        <button
          type="button"
          :disabled="exportEnCours"
          class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted disabled:opacity-60"
          @click="exporter"
        >
          {{ exportEnCours ? "Export…" : "Exporter (Excel)" }}
        </button>
        <button
          v-if="aPermission('compte.creer')"
          type="button"
          class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted"
          @click="importOuvert = !importOuvert; formulaireOuvert = false"
        >
          Importer le plan comptable
        </button>
        <button
          v-if="aPermission('compte.creer')"
          type="button"
          class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover"
          @click="formulaireOuvert = !formulaireOuvert; importOuvert = false"
        >
          Nouveau compte
        </button>
      </div>
    </div>

    <p v-if="erreurExport" class="text-sm text-danger">{{ erreurExport }}</p>

    <form
      v-if="importOuvert"
      class="space-y-4 rounded-lg border border-border bg-surface p-6"
      @submit.prevent="soumettreImport"
    >
      <div>
        <label class="mb-1 block text-sm font-medium text-text">Fichier (CSV ou Excel)</label>
        <input
          type="file"
          accept=".csv,.xlsx,.xlsm,text/csv"
          required
          class="w-full rounded-md border border-border px-3 py-2 text-sm text-text"
          @change="choisirFichier"
        />
        <p class="mt-1 text-xs text-text-muted">
          Deux colonnes par ligne : numéro de compte, puis libellé. La classe est déduite du
          premier chiffre du numéro (1 à 9).
        </p>
      </div>
      <p v-if="erreurImport" class="text-sm text-danger">{{ erreurImport }}</p>
      <div class="flex justify-end gap-2">
        <button type="button" class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted" @click="importOuvert = false">
          Fermer
        </button>
        <button
          type="submit"
          :disabled="importer.isPending.value || !fichierImport"
          class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60"
        >
          {{ importer.isPending.value ? "Import en cours…" : "Importer" }}
        </button>
      </div>

      <div v-if="resultatImport" class="space-y-2 rounded-md border border-border bg-surface-muted p-3 text-sm">
        <p class="font-medium text-text">
          {{ resultatImport.comptes_crees.length }} compte(s) créé(s), {{ resultatImport.ignores.length }} ignoré(s).
        </p>
        <ul v-if="resultatImport.ignores.length > 0" class="max-h-40 space-y-1 overflow-y-auto text-xs text-text-muted">
          <li v-for="(i, index) in resultatImport.ignores" :key="index">
            {{ i.numero || "(vide)" }} — {{ i.raison }}
          </li>
        </ul>
      </div>
    </form>

    <form
      v-if="formulaireOuvert"
      class="space-y-4 rounded-lg border border-border bg-surface p-6"
      @submit.prevent="soumettre"
    >
      <div class="grid grid-cols-4 gap-4">
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Numéro</label>
          <input v-model="formulaire.numero" required maxlength="20" class="w-full rounded-md border border-border px-3 py-2 text-text" />
        </div>
        <div class="col-span-2">
          <label class="mb-1 block text-sm font-medium text-text">Libellé</label>
          <input v-model="formulaire.libelle" required minlength="2" class="w-full rounded-md border border-border px-3 py-2 text-text" />
        </div>
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Classe</label>
          <input v-model.number="formulaire.classe" type="number" min="1" max="9" required class="w-full rounded-md border border-border px-3 py-2 text-text" />
        </div>
      </div>
      <div class="flex gap-6 text-sm text-text">
        <label class="flex items-center gap-2">
          <input v-model="formulaire.est_collectif" type="checkbox" />
          Compte collectif (tiers, lettrable)
        </label>
      </div>
      <p v-if="erreur" class="text-sm text-danger">{{ erreur }}</p>
      <div class="flex justify-end gap-2">
        <button type="button" class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted" @click="formulaireOuvert = false">
          Annuler
        </button>
        <button type="submit" :disabled="creer.isPending.value" class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60">
          Créer
        </button>
      </div>
    </form>

    <form
      v-if="compteEnEdition"
      class="space-y-4 rounded-lg border border-border bg-surface p-6"
      @submit.prevent="soumettreEdition"
    >
      <h2 class="text-sm font-semibold text-text">Modifier le compte {{ compteEnEdition.numero }}</h2>
      <div>
        <label class="mb-1 block text-sm font-medium text-text">Libellé</label>
        <input v-model="edition.libelle" required minlength="2" class="w-full rounded-md border border-border px-3 py-2 text-text" />
      </div>
      <label v-if="!estGlobal(compteEnEdition)" class="flex items-center gap-2 text-sm text-text">
        <input v-model="edition.est_collectif" type="checkbox" />
        Compte collectif (tiers, lettrable)
      </label>
      <p v-if="estGlobal(compteEnEdition)" class="text-xs text-text-muted">
        Compte du plan comptable global : le nouveau libellé ne s'applique qu'à votre entreprise.
      </p>
      <p class="text-xs text-text-muted">
        Le numéro et la classe ne changent pas : pour les corriger, supprime ce compte (tant qu'il n'a
        aucune écriture) puis recrée-le.
      </p>
      <p v-if="erreurEdition" class="text-sm text-danger">{{ erreurEdition }}</p>
      <div class="flex justify-end gap-2">
        <button type="button" class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted" @click="compteEnEdition = null">
          Annuler
        </button>
        <button type="submit" :disabled="modifier.isPending.value" class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60">
          Enregistrer
        </button>
      </div>
    </form>

    <p v-if="erreurAction" class="rounded-md border border-danger px-3 py-2 text-sm text-danger">{{ erreurAction }}</p>

    <div class="flex items-center gap-2">
      <input
        v-model="rechercheSaisie"
        type="search"
        placeholder="Rechercher par numéro ou libellé…"
        class="w-full max-w-sm rounded-md border border-border px-3 py-2 text-sm text-text"
      />
      <select
        :value="filtres.classe ?? ''"
        class="rounded-md border border-border px-3 py-2 text-sm text-text"
        @change="filtrerParClasse"
      >
        <option value="">Toutes les classes</option>
        <option v-for="n in 9" :key="n" :value="n">Classe {{ n }}</option>
      </select>
      <label class="flex items-center gap-2 text-sm text-text">
        <input v-model="afficherMasques" type="checkbox" />
        Afficher les comptes masqués / désactivés
      </label>
    </div>

    <BaseDataTable :colonnes="colonnes" :lignes="comptes ?? []" :chargement="isLoading" message-vide="Aucun compte.">
      <template #cell-est_collectif="{ valeur }">{{ valeur ? "Oui" : "Non" }}</template>
      <template #cell-libelle="{ ligne }">
        <span :class="ligne.masque ? 'text-text-muted line-through' : ''">{{ ligne.libelle }}</span>
        <span v-if="ligne.personnalise" class="ml-2 text-xs text-text-muted" :title="`Libellé d'origine : ${ligne.libelle_origine}`">
          (renommé)
        </span>
      </template>
      <template #cell-actif="{ ligne }">
        <div class="flex items-center gap-2">
          <StatutBadge
            :libelle="ligne.masque ? 'Masqué' : ligne.actif ? 'Actif' : 'Désactivé'"
            :tonalite="ligne.actif && !ligne.masque ? 'succes' : 'neutre'"
          />
          <div class="flex items-center gap-1.5">
            <button
              v-if="estModifiable(ligne)"
              type="button"
              :class="[classeBouton, 'text-primary hover:border-primary hover:bg-surface-muted']"
              :title="`Modifier le compte ${ligne.numero}`"
              :aria-label="`Modifier le compte ${ligne.numero}`"
              @click.stop="ouvrirEdition(ligne)"
            >
              <svg class="h-3.5 w-3.5" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M13.5 3.5l3 3L7 16H4v-3L13.5 3.5z" />
              </svg>
              Modifier
            </button>
            <button
              v-if="estSupprimable(ligne)"
              type="button"
              :class="[classeBouton, 'text-danger hover:border-danger hover:bg-surface-muted']"
              :title="estGlobal(ligne) ? `Retirer le compte ${ligne.numero} du plan de l'entreprise` : `Supprimer le compte ${ligne.numero}`"
              :aria-label="`Supprimer le compte ${ligne.numero}`"
              @click.stop="demanderSuppression(ligne)"
            >
              <svg class="h-3.5 w-3.5" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M4 6h12M8 6V4h4v2M6 6l.7 10h6.6L14 6M8.5 9v4M11.5 9v4" />
              </svg>
              Supprimer
            </button>
            <button
              v-if="estReaffichable(ligne)"
              type="button"
              :class="[classeBouton, 'text-primary hover:border-primary hover:bg-surface-muted']"
              :title="`Réafficher le compte ${ligne.numero}`"
              :aria-label="`Réafficher le compte ${ligne.numero}`"
              @click.stop="reafficherCompte(ligne)"
            >
              <svg class="h-3.5 w-3.5" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M2 10s3-6 8-6 8 6 8 6-3 6-8 6-8-6-8-6z" />
                <circle cx="10" cy="10" r="2.2" />
              </svg>
              Réafficher
            </button>
          </div>
        </div>
      </template>
    </BaseDataTable>

    <div class="flex items-center justify-between">
      <button
        type="button"
        class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted disabled:opacity-40"
        :disabled="(filtres.decalage ?? 0) === 0"
        @click="pagePrecedente"
      >
        ← Précédent
      </button>
      <button
        type="button"
        class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted disabled:opacity-40"
        :disabled="(comptes ?? []).length < TAILLE_PAGE"
        @click="pageSuivante"
      >
        Suivant →
      </button>
    </div>

    <ConfirmDialog
      v-model:ouvert="suppressionOuverte"
      :titre="estGlobal(compteASupprimer) ? 'Retirer ce compte du plan ?' : 'Supprimer ce compte ?'"
      :message="
        estGlobal(compteASupprimer)
          ? `Le compte ${compteASupprimer?.numero} sera retiré du plan comptable de votre entreprise uniquement (il reste disponible pour les autres). Possible tant qu'il n'a aucune écriture ; vous pourrez le réafficher.`
          : `Le compte ${compteASupprimer?.numero} sera supprimé définitivement. Possible uniquement s'il n'a aucune écriture.`
      "
      :libelle-confirmer="estGlobal(compteASupprimer) ? 'Retirer' : 'Supprimer'"
      dangereux
      @confirmer="confirmerSuppression"
    />
  </div>
</template>