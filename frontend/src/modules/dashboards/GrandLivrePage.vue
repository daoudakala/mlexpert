<script setup lang="ts">
/**
 * États / Grand livre : pour chaque compte, les écritures validées classées
 * par date, avec journal, pièce, libellé, tiers, lettrage, débit, crédit et
 * solde cumulé (une seule colonne, suffixée D ou C).
 * Filtres : plage de comptes, journal, lettrage, recherche libre, période.
 * Export Excel avec les mêmes filtres ; impression / PDF via le navigateur.
 */
import { computed, reactive, ref, watch } from "vue";

import { messageErreur } from "@/core/api/erreurs";
import { useAuth } from "@/core/auth/useAuth";
import { useExerciceActif } from "@/core/exercice/useExerciceActif";
import { formaterMontant } from "@/core/ui/formatage";
import { useJournaux } from "@/modules/comptabilite/api";
import { exporterGrandLivreGeneral, useGrandLivreGeneral, type FiltresGrandLivre } from "./api";

const { contexteActif, aPermission } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);
const { exerciceId } = useExerciceActif();

const { data: journaux } = useJournaux(
  computed(() => (aPermission("journal.consulter") ? entrepriseId.value : null)),
  computed(() => false),
);

// Les filtres saisis ne partent qu'au clic sur « Appliquer » (ou Entrée).
const saisie = reactive<FiltresGrandLivre>({
  dateDebut: null,
  dateFin: null,
  compteDebut: "",
  compteFin: "",
  journalId: null,
  lettrage: "tous",
  recherche: "",
});
const filtres = ref<FiltresGrandLivre>({ ...saisie });

function appliquer(): void {
  filtres.value = { ...saisie };
}

function reinitialiser(): void {
  saisie.dateDebut = null;
  saisie.dateFin = null;
  saisie.compteDebut = "";
  saisie.compteFin = "";
  saisie.journalId = null;
  saisie.lettrage = "tous";
  saisie.recherche = "";
  appliquer();
}

watch(exerciceId, () => {
  saisie.dateDebut = null;
  saisie.dateFin = null;
  appliquer();
});

const { data: grandLivre, isPending, isError, error } = useGrandLivreGeneral(
  entrepriseId,
  exerciceId,
  filtres,
);

// --- Indicateurs -----------------------------------------------------------

const nombreEcritures = computed(
  () => grandLivre.value?.comptes.reduce((n, c) => n + c.lignes.length, 0) ?? 0,
);

// Lignes non lettrées sur les comptes de tiers (fournisseurs 40x, clients 41x).
const nonLettreesTiers = computed(() => {
  let n = 0;
  for (const c of grandLivre.value?.comptes ?? []) {
    if (!/^(40|41)/.test(c.numero)) continue;
    n += c.lignes.filter((l) => !l.code_lettrage).length;
  }
  return n;
});

const resumeComptes = computed(() => {
  const liste = grandLivre.value?.comptes ?? [];
  if (liste.length === 0) return "Aucun compte";
  const premier = liste[0].numero;
  const dernier = liste[liste.length - 1].numero;
  const n = liste.length;
  const plage = premier === dernier ? premier : `${premier} à ${dernier}`;
  return `${plage} (${n} compte${n > 1 ? "s" : ""})`;
});

// --- Affichage -------------------------------------------------------------

function montant(valeur: string | number): string {
  return Number(valeur) === 0 ? "" : formaterMontant(valeur);
}

// Solde cumulé (débit − crédit) : montant absolu + sens D / C.
function solde(valeur: string | number): string {
  const n = Number(valeur);
  if (n === 0) return "0";
  return `${formaterMontant(Math.abs(n))} ${n > 0 ? "D" : "C"}`;
}

// Couleur d'une pastille de lettrage : une teinte par lettre, pour repérer
// d'un coup d'œil les lignes qui se lettrent entre elles.
const TEINTES_LETTRAGE = [
  "bg-primary/10 text-primary",
  "bg-success/10 text-success",
  "bg-warning-bg text-warning",
  "bg-danger/10 text-danger",
];
function teinteLettrage(code: string): string {
  let h = 0;
  for (const ch of code) h = (h * 31 + ch.charCodeAt(0)) % 997;
  return TEINTES_LETTRAGE[h % TEINTES_LETTRAGE.length];
}

function estCompteTiers(numero: string): boolean {
  return /^(40|41)/.test(numero);
}

function classeSolde(valeur: string | number): string {
  const n = Number(valeur);
  if (n === 0) return "text-text-muted";
  return n > 0 ? "text-primary" : "text-success";
}

function dateAffichee(iso: string): string {
  const [a, m, j] = iso.split("-");
  return `${j}/${m}/${a}`;
}

// --- Export / impression -----------------------------------------------------

const exportEnCours = ref(false);
const erreurExport = ref<string | null>(null);

async function exporter(): Promise<void> {
  if (!exerciceId.value) return;
  exportEnCours.value = true;
  erreurExport.value = null;
  try {
    await exporterGrandLivreGeneral(entrepriseId, exerciceId.value, filtres.value);
  } catch (e) {
    erreurExport.value = messageErreur(e);
  } finally {
    exportEnCours.value = false;
  }
}

function imprimer(): void {
  window.print();
}

const champ =
  "w-full rounded-md border border-border bg-surface px-3 py-1.5 text-sm text-text focus:outline-none focus:ring-2 focus:ring-primary/40";
</script>

<template>
  <div class="space-y-5">
    <!-- En-tête -->
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <p class="text-xs font-medium uppercase tracking-wide text-text-muted">États</p>
        <h1 class="text-xl font-semibold text-text">Grand livre</h1>
        <p v-if="grandLivre" class="mt-0.5 text-xs text-text-muted">
          Du {{ dateAffichee(grandLivre.date_debut) }} au {{ dateAffichee(grandLivre.date_fin) }} ·
          écritures validées uniquement
        </p>
      </div>
      <div class="no-print flex gap-2">
        <button
          type="button"
          class="rounded-md border border-border bg-surface px-3 py-1.5 text-sm font-medium text-text hover:bg-surface-muted disabled:opacity-60"
          :disabled="!grandLivre || exportEnCours"
          @click="exporter"
        >
          {{ exportEnCours ? "Export en cours…" : "Exporter Excel" }}
        </button>
        <button
          type="button"
          class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60"
          :disabled="!grandLivre"
          @click="imprimer"
        >
          Imprimer / PDF
        </button>
      </div>
    </div>

    <!-- Filtres -->
    <form
      class="no-print rounded-lg border border-border bg-surface p-4"
      @submit.prevent="appliquer"
    >
      <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <label class="mb-1 block text-xs font-medium text-text-muted">Comptes</label>
          <div class="flex items-center gap-2">
            <input v-model="saisie.compteDebut" placeholder="Du compte (ex. 411)" :class="champ" />
            <span class="text-xs text-text-muted">à</span>
            <input v-model="saisie.compteFin" placeholder="Au compte (ex. 521)" :class="champ" />
          </div>
          <p v-if="grandLivre" class="mt-1 text-xs text-text-muted">{{ resumeComptes }}</p>
        </div>

        <div v-if="aPermission('journal.consulter')">
          <label class="mb-1 block text-xs font-medium text-text-muted">Journal</label>
          <select v-model="saisie.journalId" :class="champ">
            <option :value="null">Tous les journaux</option>
            <option v-for="j in journaux" :key="j.id" :value="j.id">{{ j.code }} — {{ j.libelle }}</option>
          </select>
        </div>

        <div>
          <label class="mb-1 block text-xs font-medium text-text-muted">Lettrage</label>
          <select v-model="saisie.lettrage" :class="champ">
            <option value="tous">Lettrées et non lettrées</option>
            <option value="lettrees">Lettrées seulement</option>
            <option value="non_lettrees">Non lettrées seulement</option>
          </select>
        </div>

        <div>
          <label class="mb-1 block text-xs font-medium text-text-muted">Recherche</label>
          <input v-model="saisie.recherche" placeholder="Libellé, pièce, tiers…" :class="champ" />
        </div>

        <div>
          <label class="mb-1 block text-xs font-medium text-text-muted">Du</label>
          <input v-model="saisie.dateDebut" type="date" :class="champ" />
        </div>
        <div>
          <label class="mb-1 block text-xs font-medium text-text-muted">Au</label>
          <input v-model="saisie.dateFin" type="date" :class="champ" />
        </div>

        <div class="flex items-end gap-2 sm:col-span-2">
          <button
            type="submit"
            class="rounded-md bg-primary px-4 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover"
          >
            Appliquer
          </button>
          <button
            type="button"
            class="rounded-md border border-border px-4 py-1.5 text-sm text-text hover:bg-surface-muted"
            @click="reinitialiser"
          >
            Réinitialiser
          </button>
        </div>
      </div>
    </form>

    <p v-if="erreurExport" class="text-sm text-danger">{{ erreurExport }}</p>
    <p v-if="isPending" class="text-sm text-text-muted">Chargement…</p>
    <p v-else-if="isError" class="text-sm text-danger">{{ messageErreur(error) }}</p>

    <template v-else-if="grandLivre">
      <!-- Indicateurs -->
      <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div class="rounded-lg border border-border border-l-4 border-l-text-muted bg-surface p-4">
          <p class="text-xs text-text-muted">Écritures affichées</p>
          <p class="mt-1 text-2xl font-semibold tabular-nums text-text">{{ nombreEcritures }}</p>
        </div>
        <div class="rounded-lg border border-border border-l-4 border-l-primary bg-surface p-4">
          <p class="text-xs text-text-muted">Total débit</p>
          <p class="mt-1 text-2xl font-semibold tabular-nums text-primary">
            {{ formaterMontant(grandLivre.total_debit) || "0" }}
          </p>
        </div>
        <div class="rounded-lg border border-border border-l-4 border-l-success bg-surface p-4">
          <p class="text-xs text-text-muted">Total crédit</p>
          <p class="mt-1 text-2xl font-semibold tabular-nums text-success">
            {{ formaterMontant(grandLivre.total_credit) || "0" }}
          </p>
        </div>
        <div
          class="rounded-lg border border-border border-l-4 bg-surface p-4"
          :class="nonLettreesTiers > 0 ? 'border-l-warning' : 'border-l-success'"
        >
          <p class="text-xs text-text-muted">Écritures non lettrées (tiers 40/41)</p>
          <p
            class="mt-1 text-2xl font-semibold tabular-nums"
            :class="nonLettreesTiers > 0 ? 'text-warning' : 'text-success'"
          >
            {{ nonLettreesTiers }}
          </p>
        </div>
      </div>

      <p
        v-if="grandLivre.comptes.length === 0"
        class="rounded-lg border border-border bg-surface p-6 text-center text-sm text-text-muted"
      >
        Aucune écriture pour ces filtres.
      </p>

      <!-- Un bloc par compte -->
      <section
        v-for="c in grandLivre.comptes"
        :key="c.compte_id"
        class="gl-compte overflow-x-auto rounded-lg border border-border bg-surface"
      >
        <header
          class="flex items-center justify-between gap-3 border-b border-l-4 border-border border-l-primary bg-primary/5 px-4 py-2"
        >
          <h2 class="text-sm font-semibold text-primary">
            <span class="tabular-nums">{{ c.numero }}</span> · {{ c.libelle }}
          </h2>
          <span class="text-xs text-text-muted">
            {{ c.lignes.length }} ligne{{ c.lignes.length > 1 ? "s" : "" }} · solde
            <span class="font-semibold tabular-nums" :class="classeSolde(c.solde_final)">{{ solde(c.solde_final) }}</span>
          </span>
        </header>

        <table class="w-full min-w-[980px] text-sm">
          <thead class="text-xs font-medium uppercase text-text-muted">
            <tr class="border-b border-border">
              <th class="px-3 py-2 text-left">Date</th>
              <th class="px-3 py-2 text-left">Journal</th>
              <th class="px-3 py-2 text-left">N° pièce</th>
              <th class="px-3 py-2 text-left">Libellé</th>
              <th class="px-3 py-2 text-left">Tiers</th>
              <th class="px-3 py-2 text-left">Lettrage</th>
              <th class="px-3 py-2 text-right text-primary">Débit</th>
              <th class="px-3 py-2 text-right text-success">Crédit</th>
              <th class="px-3 py-2 text-right">Solde</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-border text-text">
            <tr v-if="Number(c.solde_anterieur) !== 0" class="italic text-text-muted">
              <td class="px-3 py-1.5" colspan="8">Solde antérieur à la période</td>
              <td class="px-3 py-1.5 text-right tabular-nums">{{ solde(c.solde_anterieur) }}</td>
            </tr>
            <tr v-for="l in c.lignes" :key="l.ligne_ecriture_id" class="hover:bg-primary/5">
              <td class="whitespace-nowrap px-3 py-1.5">{{ dateAffichee(l.date_ecriture) }}</td>
              <td class="px-3 py-1.5">{{ l.code_journal }}</td>
              <td class="whitespace-nowrap px-3 py-1.5">
                <router-link
                  v-if="aPermission('ecriture.consulter')"
                  :to="{ name: 'comptabilite.ecriture', params: { id: l.ecriture_id } }"
                  class="text-primary hover:underline"
                >
                  {{ l.numero_piece ?? "—" }}
                </router-link>
                <span v-else>{{ l.numero_piece ?? "—" }}</span>
              </td>
              <td class="px-3 py-1.5">{{ l.libelle }}</td>
              <td class="px-3 py-1.5 text-text-muted">{{ l.nom_tiers ?? "" }}</td>
              <td class="px-3 py-1.5">
                <span
                  v-if="l.code_lettrage"
                  class="inline-block min-w-6 rounded-full px-2 py-0.5 text-center text-xs font-semibold"
                  :class="teinteLettrage(l.code_lettrage)"
                >
                  {{ l.code_lettrage }}
                </span>
                <span
                  v-else-if="estCompteTiers(c.numero)"
                  class="inline-block rounded-full bg-warning-bg px-2 py-0.5 text-xs font-medium text-warning"
                >
                  à lettrer
                </span>
              </td>
              <td class="px-3 py-1.5 text-right tabular-nums text-primary">{{ montant(l.debit) }}</td>
              <td class="px-3 py-1.5 text-right tabular-nums text-success">{{ montant(l.credit) }}</td>
              <td
                class="whitespace-nowrap px-3 py-1.5 text-right font-medium tabular-nums"
                :class="classeSolde(l.solde_progressif)"
              >
                {{ solde(l.solde_progressif) }}
              </td>
            </tr>
          </tbody>
          <tfoot class="bg-primary/10 font-semibold text-text">
            <tr class="border-t-2 border-primary/40">
              <td class="px-3 py-2" colspan="6">Total du compte {{ c.numero }}</td>
              <td class="px-3 py-2 text-right tabular-nums text-primary">{{ montant(c.total_debit) }}</td>
              <td class="px-3 py-2 text-right tabular-nums text-success">{{ montant(c.total_credit) }}</td>
              <td class="whitespace-nowrap px-3 py-2 text-right tabular-nums" :class="classeSolde(c.solde_final)">
                {{ solde(c.solde_final) }}
              </td>
            </tr>
          </tfoot>
        </table>
      </section>

      <div
        v-if="grandLivre.comptes.length > 0"
        class="flex flex-wrap justify-end gap-6 rounded-lg border border-border bg-surface px-4 py-3 text-sm font-semibold text-text"
      >
        <span>Total général</span>
        <span class="tabular-nums text-primary">Débit : {{ formaterMontant(grandLivre.total_debit) }}</span>
        <span class="tabular-nums text-success">Crédit : {{ formaterMontant(grandLivre.total_credit) }}</span>
      </div>
    </template>
  </div>
</template>

<style>
/* Impression / PDF : on ne garde que le contenu du grand livre. */
@media print {
  .no-print,
  aside,
  nav {
    display: none !important;
  }
  .gl-compte {
    break-inside: avoid-page;
    overflow: visible !important;
    border-color: #999 !important;
  }
  .gl-compte table {
    min-width: 0 !important;
    font-size: 10px;
  }
  body {
    background: #fff !important;
  }
  * {
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }
}
</style>