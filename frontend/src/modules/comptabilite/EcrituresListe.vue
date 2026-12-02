<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";

import { useAuth } from "@/core/auth/useAuth";
import BaseDataTable, { type ColonneTable } from "@/core/ui/BaseDataTable.vue";
import StatutBadge from "@/core/ui/StatutBadge.vue";
import { messageErreur } from "@/core/api/erreurs";
import { formaterMontant } from "@/core/ui/formatage";
import { libelleExercice, useExerciceActif } from "@/core/exercice/useExerciceActif";
import BoutonAction from "@/core/ui/BoutonAction.vue";
import {
  exporterJournalEcritures,
  useComptesEntreprise,
  useEcriture,
  useJournaux,
  useListeEcritures,
  useResumeJournal,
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
// Le journal des à-nouveaux est HORS mois de travail (voir le backend) : ses
// écritures, datées du premier jour de l'exercice, s'affichent directement,
// sans passer par la liste des mois.
const estJournalANouveaux = computed(() => journalSelectionne.value?.type_journal === "a_nouveaux");
const aDesMois = computed(() => (periodes.value ?? []).length > 0 && !estJournalANouveaux.value);
const moisChoisiId = ref<string | null>(null);
const moisChoisi = computed(() => (periodes.value ?? []).find((p) => p.id === moisChoisiId.value) ?? null);
// Changer de journal ou d'exercice repart de la liste des mois.
watch([() => filtres.journalId, exerciceId], () => {
  moisChoisiId.value = null;
});

// --- Synthèse d'un journal de caisse / banque pour le mois choisi ---------------
// Affichée dès l'arrivée sur le mois ; elle se recalcule seule après chaque
// création, modification, validation ou suppression d'écriture (les mutations
// invalident la requête « resume-journal »).
const estTresorerie = computed(() =>
  ["banque", "caisse"].includes(journalSelectionne.value?.type_journal ?? ""),
);
const { data: resume, isPending: resumeEnCours } = useResumeJournal(
  entrepriseId,
  computed(() => (estTresorerie.value && moisChoisi.value ? filtres.journalId : null)),
  computed(() => moisChoisi.value?.date_debut ?? null),
  computed(() => moisChoisi.value?.date_fin ?? null),
);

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

// Clic sur une écriture : on ouvre d'abord son DÉTAIL en lecture seule (quel
// que soit son statut). Le passage en édition est un geste explicite
// (« Modifier »), réservé aux brouillons.
const ecritureDetailId = ref<string | null>(null);
const {
  data: ecritureDetail,
  isPending: detailEnAttente,
  isError: detailEnErreur,
  error: erreurDetail,
} = useEcriture(entrepriseId, ecritureDetailId);
const { data: comptesDetail } = useComptesEntreprise(entrepriseId, computed(() => ({ limite: 5000 })));

function ouvrir(ligne: EcritureLecture): void {
  ecritureDetailId.value = ligne.id;
}
function fermerDetail(): void {
  ecritureDetailId.value = null;
}
function modifierDepuisDetail(): void {
  const id = ecritureDetailId.value;
  if (!id) return;
  ecritureDetailId.value = null;
  router.push({ name: "comptabilite.ecriture", params: { id } });
}
function libelleCompte(compteId: string): string {
  const c = (comptesDetail.value ?? []).find((x) => x.id === compteId);
  return c ? `${c.numero} — ${c.libelle}` : "—";
}
function libelleJournal(journalId: string): string {
  const j = (journaux.value ?? []).find((x) => x.id === journalId);
  return j ? `${j.code} — ${j.libelle}` : "—";
}
const totalDebitDetail = computed(() =>
  (ecritureDetail.value?.lignes ?? []).reduce((t, l) => t + Number(l.debit), 0),
);
const totalCreditDetail = computed(() =>
  (ecritureDetail.value?.lignes ?? []).reduce((t, l) => t + Number(l.credit), 0),
);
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
        <BoutonAction v-if="moisChoisi" variante="primaire" icone="retour" @click="moisChoisiId = null">
          Tous les mois
        </BoutonAction>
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
    <p v-else-if="journalSelectionne && !aDesMois && !estJournalANouveaux && exercice" class="text-xs text-text-muted">
      Aucun mois de travail défini pour cet exercice : crée-les depuis « Nouvelle écriture » ou la liste des exercices.
    </p>

    <div
      v-if="estTresorerie && moisChoisi"
      class="rounded-lg border border-border bg-surface p-4"
    >
      <h2 class="mb-3 text-sm font-semibold text-text">
        Situation de {{ journalSelectionne?.libelle }} — {{ moisChoisi.libelle ?? moisChoisi.date_debut }}
      </h2>
      <p v-if="resumeEnCours" class="text-sm text-text-muted">Calcul de la situation…</p>
      <dl v-else-if="resume" class="grid grid-cols-2 gap-3 md:grid-cols-4">
        <div class="rounded-md border border-border border-l-4 border-l-text-muted p-3">
          <dt class="text-xs text-text-muted">Solde initial</dt>
          <dd class="mt-1 text-lg font-semibold tabular-nums text-text">{{ formaterMontant(resume.solde_initial) || "0" }}</dd>
        </div>
        <div class="rounded-md border border-border border-l-4 border-l-primary p-3">
          <dt class="text-xs text-text-muted">Total des débits</dt>
          <dd class="mt-1 text-lg font-semibold tabular-nums text-primary">{{ formaterMontant(resume.total_debit) || "0" }}</dd>
        </div>
        <div class="rounded-md border border-border border-l-4 border-l-success p-3">
          <dt class="text-xs text-text-muted">Total des crédits</dt>
          <dd class="mt-1 text-lg font-semibold tabular-nums text-success">{{ formaterMontant(resume.total_credit) || "0" }}</dd>
        </div>
        <div
          class="rounded-md border border-border border-l-4 p-3"
          :class="Number(resume.solde_final) < 0 ? 'border-l-danger' : 'border-l-primary'"
        >
          <dt class="text-xs text-text-muted">Solde final</dt>
          <dd
            class="mt-1 text-lg font-semibold tabular-nums"
            :class="Number(resume.solde_final) < 0 ? 'text-danger' : 'text-text'"
          >
            {{ formaterMontant(resume.solde_final) || "0" }}
          </dd>
        </div>
      </dl>
      <p class="mt-2 text-xs text-text-muted">
        Solde initial = report de la clôture du mois précédent (ou ouverture de l'exercice). Écritures validées
        uniquement, en débit − crédit sur les comptes de trésorerie du journal.
      </p>
    </div>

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
    <!-- Détail d'une écriture (lecture seule) -->
    <Teleport to="body">
    <div
      v-if="ecritureDetailId"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      @click.self="fermerDetail"
    >
      <div class="max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-lg bg-surface p-5 shadow-xl">
        <p v-if="detailEnAttente" class="text-sm text-text-muted">Chargement…</p>
        <template v-else-if="ecritureDetail">
          <div class="flex items-start justify-between gap-3">
            <div>
              <h2 class="text-lg font-semibold text-text">
                Écriture {{ ecritureDetail.numero ?? "(brouillon)" }}
              </h2>
              <p class="text-sm text-text-muted">{{ ecritureDetail.libelle }}</p>
            </div>
            <StatutBadge
              :libelle="ecritureDetail.statut === 'validee' ? 'Validée' : 'Brouillon'"
              :tonalite="ecritureDetail.statut === 'validee' ? 'succes' : 'avertissement'"
            />
          </div>

          <dl class="mt-4 grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
            <div>
              <dt class="text-text-muted">Date</dt>
              <dd class="text-text">{{ ecritureDetail.date_ecriture }}</dd>
            </div>
            <div>
              <dt class="text-text-muted">Journal</dt>
              <dd class="text-text">{{ libelleJournal(ecritureDetail.journal_id) }}</dd>
            </div>
            <div>
              <dt class="text-text-muted">Pièce</dt>
              <dd class="text-text">{{ ecritureDetail.reference_piece ?? "—" }}</dd>
            </div>
            <div>
              <dt class="text-text-muted">Statut</dt>
              <dd class="text-text">{{ ecritureDetail.statut === "validee" ? "Validée" : "Brouillon" }}</dd>
            </div>
          </dl>

          <div class="mt-4 overflow-x-auto rounded-lg border border-border">
            <table class="w-full text-sm">
              <thead class="bg-surface-muted text-left text-text-muted">
                <tr>
                  <th class="px-3 py-2">Compte</th>
                  <th class="px-3 py-2">Libellé</th>
                  <th class="px-3 py-2">Lettrage</th>
                  <th class="px-3 py-2 text-right">Débit</th>
                  <th class="px-3 py-2 text-right">Crédit</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="l in ecritureDetail.lignes" :key="l.id" class="border-t border-border">
                  <td class="px-3 py-2 text-text">{{ libelleCompte(l.compte_id) }}</td>
                  <td class="px-3 py-2 text-text-muted">{{ l.libelle ?? "—" }}</td>
                  <td class="px-3 py-2 text-text-muted">{{ l.code_lettrage ?? "—" }}</td>
                  <td class="px-3 py-2 text-right text-text">{{ Number(l.debit) ? formaterMontant(l.debit) : "" }}</td>
                  <td class="px-3 py-2 text-right text-text">{{ Number(l.credit) ? formaterMontant(l.credit) : "" }}</td>
                </tr>
              </tbody>
              <tfoot class="border-t border-border bg-surface-muted font-medium">
                <tr>
                  <td class="px-3 py-2 text-text" colspan="3">Total</td>
                  <td class="px-3 py-2 text-right text-text">{{ formaterMontant(String(totalDebitDetail)) }}</td>
                  <td class="px-3 py-2 text-right text-text">{{ formaterMontant(String(totalCreditDetail)) }}</td>
                </tr>
              </tfoot>
            </table>
          </div>

          <div class="mt-4 flex justify-end gap-2">
            <button
              v-if="ecritureDetail.statut === 'brouillon' && aPermission('ecriture.creer')"
              type="button"
              class="rounded-md bg-primary px-3 py-2 text-sm font-medium text-white"
              @click="modifierDepuisDetail"
            >
              Modifier le brouillon
            </button>
            <button
              type="button"
              class="rounded-md border border-border px-3 py-2 text-sm text-text hover:bg-surface-muted"
              @click="fermerDetail"
            >
              Fermer
            </button>
          </div>
        </template>
        <p v-else class="text-sm text-danger">
          Impossible de charger cette écriture{{ detailEnErreur ? ` : ${messageErreur(erreurDetail)}` : "." }}
        </p>
      </div>
    </div>
    </Teleport>
  </div>
</template>