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
import BoutonAction from "@/core/ui/BoutonAction.vue";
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

async function genererANouveauxPour(e: Exercice): Promise<void> {
  erreurANouveaux.value = null;
  try {
    await genererANouveaux.mutateAsync(e.id);
  } catch (err) {
    erreurANouveaux.value = messageErreur(err);
  }
}

const colonnes: ColonneTable<Exercice>[] = [
  { cle: "date_debut", libelle: "Début" },
  { cle: "date_fin", libelle: "Fin" },
  { cle: "statut", libelle: "Statut" },
];

const afficherFormulaireCreation = ref(false);
const formulaire = reactive({ date_debut: "", date_fin: "" });
const erreurCreation = ref<string | null>(null);

async function soumettreCreation(): Promise<void> {
  erreurCreation.value = null;
  try {
    // La liste est triée par date de début croissante : le dernier est le plus récent.
    const liste = exercices.value ?? [];
    const dernierExercice = liste[liste.length - 1];
    await creer.mutateAsync({
      date_debut: formulaire.date_debut,
      date_fin: formulaire.date_fin,
      exercice_precedent_id: dernierExercice?.id ?? null,
    });
    formulaire.date_debut = "";
    formulaire.date_fin = "";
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
        @click="afficherFormulaireCreation = !afficherFormulaireCreation"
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
      <div class="grid grid-cols-2 gap-4">
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Date de début</label>
          <input v-model="formulaire.date_debut" type="date" required class="w-full rounded-md border border-border px-3 py-2 text-text" />
        </div>
        <div>
          <label class="mb-1 block text-sm font-medium text-text">Date de fin</label>
          <input v-model="formulaire.date_fin" type="date" required class="w-full rounded-md border border-border px-3 py-2 text-text" />
        </div>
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
          <div v-if="aPermission('exercice.valider') || aPermission('exercice.annuler')" class="flex flex-wrap gap-1.5">
            <BoutonAction
              v-if="ligne.statut === 'ouvert' && aPermission('exercice.valider')"
              variante="danger"
              icone="cloturer"
              @click.stop="demanderCloture(ligne)"
            >
              Clôturer
            </BoutonAction>
            <BoutonAction
              v-if="ligne.statut === 'cloture' && aPermission('exercice.annuler')"
              variante="primaire"
              icone="reactiver"
              @click.stop="reouvrirExercice(ligne)"
            >
              Rouvrir
            </BoutonAction>
            <BoutonAction
              v-if="ligne.statut === 'ouvert' && aUnPrecedentCloture(ligne) && aPermission('ecriture.creer')"
              variante="primaire"
              icone="generer"
              @click.stop="genererANouveauxPour(ligne)"
            >
              Générer les à-nouveaux
            </BoutonAction>
          </div>
        </div>
      </template>
    </BaseDataTable>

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