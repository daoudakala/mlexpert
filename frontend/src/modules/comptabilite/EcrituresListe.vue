<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";

import { useAuth } from "@/core/auth/useAuth";
import BaseDataTable, { type ColonneTable } from "@/core/ui/BaseDataTable.vue";
import StatutBadge from "@/core/ui/StatutBadge.vue";
import { messageErreur } from "@/core/api/erreurs";
import { libelleExercice, useExerciceActif } from "@/core/exercice/useExerciceActif";
import {
  exporterJournalEcritures,
  useJournaux,
  useListeEcritures,
  useMutationsEcritures,
  usePeriodesExercice,
  type FiltresEcritures,
} from "./api";
import type { EcritureImportResultat, EcritureLecture } from "./types";

const router = useRouter();
const route = useRoute();
const { contexteActif, aPermission } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);

const { data: journaux } = useJournaux(entrepriseId);
// L'exercice affiché est toujours l'exercice actif de l'application (sélecteur
// de l'en-tête) : plus de choix « Tous les exercices ».
const { exerciceId, exercice } = useExerciceActif();

const filtres = reactive<FiltresEcritures>({ journalId: null, exerciceId: null, statut: null });
watch(
  exerciceId,
  (id) => {
    filtres.exerciceId = id;
  },
  { immediate: true },
);
const { data: ecrituresExercice, isLoading } = useListeEcritures(
  entrepriseId,
  computed(() => filtres),
);

// --- Mois de travail du journal choisi -----------------------------------------

const journalSelectionne = computed(() => (journaux.value ?? []).find((j) => j.id === filtres.journalId) ?? null);
const { data: periodes } = usePeriodesExercice(entrepriseId, exerciceId);
const aDesMois = computed(() => (periodes.value ?? []).length > 0);
const moisChoisiId = ref<string | null>(null);
const moisChoisi = computed(() => (periodes.value ?? []).find((p) => p.id === moisChoisiId.value) ?? null);
// Changer de journal ou d'exercice repart de la liste des mois.
watch([() => filtres.journalId, exerciceId], () => {
  moisChoisiId.value = null;
});

function nombreEcritures(debut: string, fin: string): number {
  return (ecrituresExercice.value ?? []).filter((e) => e.date_ecriture >= debut && e.date_ecriture <= fin).length;
}

// Un journal choisi, des mois définis, aucun mois choisi : on affiche d'abord
// la liste des mois ; les écritures apparaissent une fois le mois choisi.
const afficherMois = computed(() => !!journalSelectionne.value && aDesMois.value && !moisChoisi.value);
const ecritures = computed(() => {
  const liste = ecrituresExercice.value ?? [];
  const m = moisChoisi.value;
  return m ? liste.filter((e) => e.date_ecriture >= m.date_debut && e.date_ecriture <= m.date_fin) : liste;
});

const peutSaisir = computed(
  () => !!exercice.value && exercice.value.statut === "ouvert" && (!journalSelectionne.value || !aDesMois.value || !!moisChoisi.value),
);
const requeteNouvelle = computed(() => {
  const q: Record<string, string> = {};
  if (journalSelectionne.value) q.journal = journalSelectionne.value.code;
  if (moisChoisi.value) q.mois = moisChoisi.value.id;
  return q;
});
const { importer } = useMutationsEcritures(entrepriseId);

// Le menu latéral filtre par journal via ?journal=<code> (ex. BQ, VT).
const codeJournalDemande = computed(() =>
  typeof route.query.journal === "string" ? route.query.journal : null,
);
const journalDemande = computed(
  () => journaux.value?.find((j) => j.code === codeJournalDemande.value) ?? null,
);
watch(
  [codeJournalDemande, journalDemande],
  () => {
    filtres.journalId = codeJournalDemande.value ? (journalDemande.value?.id ?? null) : null;
  },
  { immediate: true },
);

// --- Import d'écritures (CSV/Excel) -----------------------------------------

const importOuvert = ref(false);
const fichierImport = ref<File | null>(null);
const erreurImport = ref<string | null>(null);
const resultatImport = ref<EcritureImportResultat | null>(null);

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

const colonnes: ColonneTable<EcritureLecture>[] = [
  { cle: "numero", libelle: "N°" },
  { cle: "date_ecriture", libelle: "Date" },
  { cle: "libelle", libelle: "Libellé" },
  { cle: "reference_piece", libelle: "Référence" },
  { cle: "statut", libelle: "Statut" },
];

// --- Export Excel (mêmes filtres que l'écran : journal, exercice, statut, mois) ---

const exportEnCours = ref(false);
const erreurExport = ref<string | null>(null);
async function exporter(): Promise<void> {
  exportEnCours.value = true;
  erreurExport.value = null;
  try {
    await exporterJournalEcritures(entrepriseId, {
      journalId: filtres.journalId,
      exerciceId: filtres.exerciceId,
      statut: filtres.statut,
      dateDebut: moisChoisi.value?.date_debut ?? null,
      dateFin: moisChoisi.value?.date_fin ?? null,
    });
  } catch (err) {
    erreurExport.value = messageErreur(err);
  } finally {
    exportEnCours.value = false;
  }
}

function ouvrir(ligne: EcritureLecture): void {
  router.push({ name: "comptabilite.ecriture", params: { id: ligne.id } });
}
</script>

<template>
  <div class="space-y-4">
    <p v-if="erreurExport" class="text-sm text-danger">{{ erreurExport }}</p>
    <div class="flex items-center justify-between">
      <h1 class="text-lg font-semibold text-text">Écritures</h1>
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
          v-if="aPermission('ecriture.creer')"
          type="button"
          class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted"
          @click="importOuvert = !importOuvert"
        >
          Importer
        </button>
        <router-link
          v-if="aPermission('ecriture.creer')"
          :to="{ name: 'comptabilite.ecriture.nouvelle', query: requeteNouvelle }"
          class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover"
          :class="peutSaisir ? '' : 'pointer-events-none opacity-50'"
          :aria-disabled="!peutSaisir"
          :title="peutSaisir ? '' : 'Choisis un mois (exercice ouvert) avant de saisir une écriture.'"
        >
          Nouvelle écriture
        </router-link>
      </div>
    </div>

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
          Sept colonnes par ligne : journal, date (AAAA-MM-JJ), pièce, compte, libellé, débit, crédit.
          Les lignes qui partagent le même journal + la même date + la même pièce forment une seule
          écriture ; l'exercice se déduit automatiquement de la date.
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
          {{ resultatImport.ecritures_creees.length }} écriture(s) créée(s), {{ resultatImport.ignorees.length }} ignorée(s).
        </p>
        <ul v-if="resultatImport.ignorees.length > 0" class="max-h-40 space-y-1 overflow-y-auto text-xs text-text-muted">
          <li v-for="(i, index) in resultatImport.ignorees" :key="index">
            {{ i.journal }} / {{ i.date }} / {{ i.piece || "(pièce vide)" }} — {{ i.raison }}
          </li>
        </ul>
      </div>
    </form>

    <div class="flex gap-4">
      <select v-model="filtres.journalId" class="rounded-md border border-border px-3 py-2 text-sm text-text">
        <option :value="null">Tous les journaux</option>
        <option v-for="j in journaux" :key="j.id" :value="j.id">{{ j.code }} — {{ j.libelle }}</option>
      </select>
      <p class="self-center text-sm text-text-muted">
        Exercice actif :
        <span class="font-medium text-text">{{ exercice ? libelleExercice(exercice) : "aucun" }}</span>
        <span v-if="exercice?.statut === 'cloture'"> (clôturé — lecture seule)</span>
      </p>
      <select v-model="filtres.statut" class="rounded-md border border-border px-3 py-2 text-sm text-text">
        <option :value="null">Tous les statuts</option>
        <option value="brouillon">Brouillon</option>
        <option value="validee">Validée</option>
      </select>
    </div>

    <!-- Liste des mois de l'exercice : on choisit un mois avant de voir / passer des écritures -->
    <div v-if="journalSelectionne && aDesMois" class="space-y-2">
      <div class="flex items-center justify-between">
        <p class="text-sm font-medium text-text">
          {{ journalSelectionne.libelle }} — {{ moisChoisi ? moisChoisi.libelle ?? moisChoisi.date_debut : "choisis un mois" }}
        </p>
        <button
          v-if="moisChoisi"
          type="button"
          class="text-sm text-primary hover:underline"
          @click="moisChoisiId = null"
        >
          ← Tous les mois
        </button>
      </div>
      <div v-if="!moisChoisi" class="grid gap-2 sm:grid-cols-3 lg:grid-cols-4">
        <button
          v-for="p in periodes"
          :key="p.id"
          type="button"
          class="rounded-lg border border-border bg-surface p-3 text-left hover:bg-surface-muted"
          @click="moisChoisiId = p.id"
        >
          <p class="text-sm font-medium text-text">{{ p.libelle ?? p.date_debut }}</p>
          <p class="text-xs text-text-muted">
            {{ nombreEcritures(p.date_debut, p.date_fin) }} écriture(s)
            <span v-if="p.statut === 'cloturee'"> — clôturé</span>
          </p>
        </button>
      </div>
    </div>
    <p v-else-if="journalSelectionne && !aDesMois && exercice" class="text-xs text-text-muted">
      Aucun mois de travail défini pour cet exercice : crée-les depuis « Nouvelle écriture » ou la liste des exercices.
    </p>

    <BaseDataTable
      v-if="!afficherMois"
      :colonnes="colonnes"
      :lignes="ecritures ?? []"
      :chargement="isLoading"
      message-vide="Aucune écriture pour le moment."
      @ligne-cliquee="ouvrir"
    >
      <template #cell-numero="{ valeur }">{{ valeur ?? "—" }}</template>
      <template #cell-reference_piece="{ valeur }">{{ valeur ?? "—" }}</template>
      <template #cell-statut="{ valeur }">
        <StatutBadge
          :libelle="valeur === 'validee' ? 'Validée' : 'Brouillon'"
          :tonalite="valeur === 'validee' ? 'succes' : 'avertissement'"
        />
      </template>
    </BaseDataTable>
  </div>
</template>