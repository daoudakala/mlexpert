<script setup lang="ts">
/**
 * Sélecteur de l'exercice actif, affiché dans l'en-tête de l'application :
 * le choix s'applique à tous les modules (tableau de bord, journaux,
 * écritures, balances, immobilisations, lettrage).
 */
import { libelleExercice, useExerciceActif } from "@/core/exercice/useExerciceActif";

const { exercices, exerciceId } = useExerciceActif();
</script>

<template>
  <div v-if="exercices.length > 0" class="flex items-center gap-2">
    <label class="hidden text-xs text-text-muted sm:block" for="exercice-actif">Exercice</label>
    <select
      id="exercice-actif"
      v-model="exerciceId"
      class="max-w-[16rem] truncate rounded-md border border-border bg-surface px-2 py-1.5 text-sm text-text"
    >
      <option v-for="e in exercices" :key="e.id" :value="e.id">
        {{ libelleExercice(e) }}{{ e.statut === "cloture" ? " (clôturé)" : "" }}
      </option>
    </select>
  </div>
</template>