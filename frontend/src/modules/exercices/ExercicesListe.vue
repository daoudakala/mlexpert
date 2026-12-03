<script setup lang="ts">
/**
 * Exercices de l'entreprise active — permissions `exercice.*` (convention
 * cahier section 6 : `valider` = clôturer, `annuler` = rouvrir).
 */
import { computed, reactive, ref } from "vue";
import { useRouter } from "vue-router";

import { useAuth } from "@/core/auth/useAuth";
import { messageErreur } from "@/core/api/erreurs";
import BaseDataTable, { type ColonneTable } from "@/core/ui/BaseDataTable.vue";
import BaseFormulaire from "@/core/ui/BaseFormulaire.vue";
import StatutBadge from "@/core/ui/StatutBadge.vue";
import { useExerciceActif } from "@/core/exercice/useExerciceActif";
import { useMutationGenererANouveaux } from "@/modules/comptabilite/api";
import { useExercices, useMutationsExercices } from "./api";
import type { Exercice } from "./types";

const router = useRouter();
const { contexteActif, aPermission } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);

const { data: exercices, isLoading } = useExercices(entrepriseId);
const { creer, cloturer, reouvrir } = useMutationsExercices(entrepriseId);
const genererANouveaux = useMutationGenererANouveaux(entrepriseId);
const { definir: definirExerciceActif } = useExerciceActif();
const erreurANouveaux = ref<string | null>(null);

// Les à-nouveaux se versent dans un exercice DÉJÀ créé : le bouton apparaît dès
// qu'un exercice clôturé le précède dans le temps (lien enregistré ou non).
function aUnPrecedentCloture(e: Exercice): boolean {
  return (exercices.value ?? []).some((x) => x.statut === "cloture" && x.date_fin < e.date_debut);
}

const exerciceANouveaux = ref<Exercice | null>(null);

function demanderANouveaux(e: Exercice): void {
  erreurANouveaux.value = null;
  exerciceANouveaux.value = e;
}

// V6 : les à-nouveaux existants sont supprimés puis recréés.
async function confirmerANouveaux(): Promise<void> {
  const e = exerciceANouveaux.value;
  if (!e) return;
  erreurANouveaux.value = null;
  try {
    await genererANouveaux.mutateAsync(e.id);
    messageCloture.value = `À-nouveaux de l'exercice ${anneeDe(e)} générés.`;
  } catch (err) {
    erreurANouveaux.value = messageErreur(err);
  } finally {
    exerciceANouveaux.value = null;
  }
}

function anneeDe(e: Exercice): string {
  return e.date_debut.slice(0, 4);
}

const colonnes: ColonneTable<Exercice>[] = [
  { cle: "date_debut", libelle: "Début" },
  { cle: "date_fin", libelle: "Fin" },
  { cle: "statut", libelle: "Statut" },
];

const afficherFormulaireCreation = ref(false);
const anneeProposee = computed(() => {
  const liste = exercices.value ?? [];
  const derniere = liste.reduce((max, e) => Math.max(max, Number(e.date_fin.slice(0, 4))), 0);
  return derniere > 0 ? derniere + 1 : new Date().getFullYear();
});
const formulaire = reactive({ annee: 0 });
const erreurCreation = ref<string | null>(null);

function basculerFormulaireCreation(): void {
  afficherFormulaireCreation.value = !afficherFormulaireCreation.value;
  if (afficherFormulaireCreation.value) formulaire.annee = anneeProposee.value;
}

// V6 : on ne saisit que l'année N ; l'exercice couvre du 01/01/N au 31/12/N.
async function soumettreCreation(): Promise<void> {
  erreurCreation.value = null;
  const annee = Math.trunc(Number(formulaire.annee));
  if (!Number.isFinite(annee) || annee < 1900 || annee > 2200) {
    erreurCreation.value = "Saisis une année valide (ex. 2027).";
    return;
  }
  try {
    // L'exercice précédent est celui qui finit avant le 01/01/N (le plus récent).
    const debut = `${annee}-01-01`;
    const precedent = (exercices.value ?? [])
      .filter((e) => e.date_fin < debut)
      .sort((x, y) => (x.date_fin < y.date_fin ? 1 : -1))[0];
    await creer.mutateAsync({
      date_debut: debut,
      date_fin: `${annee}-12-31`,
      exercice_precedent_id: precedent?.id ?? null,
    });
    afficherFormulaireCreation.value = false;
  } catch (e) {
    erreurCreation.value = messageErreur(e);
  }
}

const exerciceCible = ref<Exercice | null>(null);
const confirmationCloture = ref(false);
const optionsCloture = reactive({ creer_exercice_suivant: true, generer_a_nouveaux: true });
const erreurCloture = ref<string | null>(null);
const messageCloture = ref<string | null>(null);

function demanderCloture(e: Exercice): void {
  exerciceCible.value = e;
  optionsCloture.creer_exercice_suivant = true;
  optionsCloture.generer_a_nouveaux = true;
  erreurCloture.value = null;
  confirmationCloture.value = true;
}

async function confirmerCloture(): Promise<void> {
  if (!exerciceCible.value) return;
  erreurCloture.value = null;
  try {
    const resultat = await cloturer.mutateAsync({
      id: exerciceCible.value.id,
      options: { ...optionsCloture },
    });
    const morceaux = ["Exercice clôturé."];
    if (resultat.a_nouveaux_generes) morceaux.push("Les à-nouveaux ont été générés dans l'exercice suivant.");
    if (resultat.avertissement) morceaux.push(resultat.avertissement);
    messageCloture.value = morceaux.join(" ");
    // Après la clôture, on bascule sur l'exercice suivant (s'il existe).
    if (resultat.exercice_suivant) definirExerciceActif(resultat.exercice_suivant.id);
    confirmationCloture.value = false;
  } catch (e) {
    erreurCloture.value = messageErreur(e);
  }
}

async function reouvrirExercice(e: Exercice): Promise<void> {
  await reouvrir.mutateAsync(e.id);
}

function ouvrirPeriodes(e: Exercice): void {
  router.push({ name: "exercices.detail", params: { id: e.id } });
}
</script>

<template>
  <div class="space-y-4">
    <div class="flex items-center justify-between">
      <h1 class="text-lg font-semibold text-text">Exercices</h1>
      <button
        v-if="aPermission('exercice.creer')"
        type="button"
        class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover"
        @click="basculerFormulaireCreation"
      >
        Nouvel exercice
      </button>
    </div>

    <BaseFormulaire
      v-if="afficherFormulaireCreation"
      titre="Créer un exercice"
      libelle-enregistrer="Créer"
      :erreur="erreurCreation"
      :en-envoi="creer.isPending.value"
      @soumettre="soumettreCreation"
      @annuler="afficherFormulaireCreation = false"
    >
      <div class="max-w-xs">
        <label class="mb-1 block text-sm font-medium text-text">Année de l'exercice</label>
        <input
          v-model.number="formulaire.annee"
          type="number"
          min="1900"
          max="2200"
          step="1"
          required
          class="w-full rounded-md border border-border px-3 py-2 text-text"
        />
        <p class="mt-1 text-xs text-text-muted">
          L'exercice couvrira du 01/01/{{ formulaire.annee || "N" }} au 31/12/{{ formulaire.annee || "N" }} et sera
          ouvert immédiatement.
        </p>
      </div>
    </BaseFormulaire>

    <p v-if="erreurANouveaux" class="text-sm text-danger">{{ erreurANouveaux }}</p>
    <p v-if="messageCloture" class="rounded-md bg-success-bg px-3 py-2 text-sm text-success">{{ messageCloture }}</p>

    <BaseDataTable
      :colonnes="colonnes"
      :lignes="exercices ?? []"
      :chargement="isLoading"
      message-vide="Aucun exercice pour le moment."
      @ligne-cliquee="ouvrirPeriodes"
    >
      <template #cell-statut="{ ligne, valeur }">
        <div class="flex items-center justify-between gap-2">
          <StatutBadge
            :libelle="valeur === 'ouvert' ? 'Ouvert' : 'Clôturé'"
            :tonalite="valeur === 'ouvert' ? 'succes' : 'neutre'"
          />
          <div v-if="aPermission('exercice.valider') || aPermission('exercice.annuler')" class="flex gap-2">
            <button
              v-if="ligne.statut === 'ouvert' && aPermission('exercice.valider')"
              type="button"
              class="text-xs text-danger hover:underline"
              @click.stop="demanderCloture(ligne)"
            >
              Clôturer
            </button>
            <button
              v-if="ligne.statut === 'cloture' && aPermission('exercice.annuler')"
              type="button"
              class="text-xs text-primary hover:underline"
              @click.stop="reouvrirExercice(ligne)"
            >
              Rouvrir
            </button>
            <button
              v-if="ligne.statut === 'ouvert' && aUnPrecedentCloture(ligne) && aPermission('ecriture.creer')"
              type="button"
              class="text-xs text-primary hover:underline"
              @click.stop="demanderANouveaux(ligne)"
            >
              Générer les à-nouveaux
            </button>
          </div>
        </div>
      </template>
    </BaseDataTable>

    <div
      v-if="exerciceANouveaux"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      @click.self="exerciceANouveaux = null"
    >
      <div class="w-full max-w-md space-y-4 rounded-lg border border-border bg-surface p-6 shadow-lg">
        <h2 class="text-base font-semibold text-text">Générer les à-nouveaux ?</h2>
        <p class="text-sm text-text-muted">
          Les à-nouveaux déjà présents dans l'exercice {{ anneeDe(exerciceANouveaux) }} seront
          <strong>supprimés puis recréés</strong> à partir des soldes de clôture de l'exercice précédent.
        </p>
        <div class="flex justify-end gap-2">
          <button
            type="button"
            class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted"
            @click="exerciceANouveaux = null"
          >
            Annuler
          </button>
          <button
            type="button"
            :disabled="genererANouveaux.isPending.value"
            class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60"
            @click="confirmerANouveaux"
          >
            {{ genererANouveaux.isPending.value ? "Génération…" : "Générer" }}
          </button>
        </div>
      </div>
    </div>

    <div
      v-if="confirmationCloture"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      @click.self="confirmationCloture = false"
    >
      <div class="w-full max-w-md space-y-4 rounded-lg border border-border bg-surface p-6 shadow-lg">
        <h2 class="text-base font-semibold text-text">Clôturer cet exercice ?</h2>
        <p class="text-sm text-text-muted">
          Le système contrôle que les écritures sont équilibrées et qu'aucune n'est en brouillon, clôture les mois
          de travail, puis passe l'exercice en lecture seule : plus aucune écriture ne pourra y être créée,
          modifiée, supprimée ni validée tant qu'il n'est pas rouvert.
        </p>
        <label class="flex items-start gap-2 text-sm text-text">
          <input v-model="optionsCloture.creer_exercice_suivant" type="checkbox" class="mt-1" />
          Créer l'exercice suivant s'il n'existe pas
        </label>
        <label class="flex items-start gap-2 text-sm text-text">
          <input v-model="optionsCloture.generer_a_nouveaux" type="checkbox" class="mt-1" />
          Générer les à-nouveaux (soldes des comptes de bilan, classes 1 à 5) dans l'exercice suivant
        </label>
        <p v-if="erreurCloture" class="text-sm text-danger">{{ erreurCloture }}</p>
        <div class="flex justify-end gap-2">
          <button
            type="button"
            class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted"
            @click="confirmationCloture = false"
          >
            Annuler
          </button>
          <button
            type="button"
            :disabled="cloturer.isPending.value"
            class="rounded-md bg-danger px-3 py-1.5 text-sm font-medium text-white hover:opacity-90 disabled:opacity-60"
            @click="confirmerCloture"
          >
            {{ cloturer.isPending.value ? "Clôture en cours…" : "Clôturer" }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>