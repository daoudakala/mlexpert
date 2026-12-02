<script setup lang="ts">
/**
 * Bouton d'action de ligne de tableau (Désactiver, Réactiver, Supprimer,
 * Modifier…) : discret au repos, il se colore au survol/focus, avec une petite
 * icône pour être reconnu d'un coup d'œil. Couleurs = jetons du thème
 * (tokens.css), donc compatible mode sombre.
 *
 * Usage :
 *   <BoutonAction variante="danger" icone="desactiver" @click="…">Désactiver</BoutonAction>
 *   <BoutonAction variante="primaire" icone="reactiver" @click="…">Réactiver</BoutonAction>
 */
import { computed } from "vue";

type Variante = "danger" | "primaire" | "neutre";
type Icone = "desactiver" | "reactiver" | "supprimer" | "modifier" | "voir" | "aucune";

const props = withDefaults(
  defineProps<{
    variante?: Variante;
    icone?: Icone;
    disabled?: boolean;
    type?: "button" | "submit";
  }>(),
  { variante: "neutre", icone: "aucune", disabled: false, type: "button" },
);

const classesVariante = computed(() => {
  switch (props.variante) {
    case "danger":
      return "text-danger hover:bg-danger-bg focus-visible:ring-danger/40";
    case "primaire":
      return "text-primary hover:bg-primary/10 focus-visible:ring-primary/40";
    default:
      return "text-text-muted hover:bg-surface-muted hover:text-text focus-visible:ring-border";
  }
});
</script>

<template>
  <button
    :type="type"
    :disabled="disabled"
    class="inline-flex items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 py-1 text-xs font-medium transition-colors duration-150 focus:outline-none focus-visible:ring-2 active:scale-[0.97] disabled:pointer-events-none disabled:opacity-50"
    :class="classesVariante"
  >
    <svg
      v-if="icone !== 'aucune'"
      class="h-3.5 w-3.5 shrink-0"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      stroke-width="2"
      stroke-linecap="round"
      stroke-linejoin="round"
      aria-hidden="true"
    >
      <!-- désactiver : cercle barré -->
      <template v-if="icone === 'desactiver'">
        <circle cx="12" cy="12" r="9" />
        <path d="M5.6 5.6l12.8 12.8" />
      </template>
      <!-- réactiver : flèche circulaire -->
      <template v-else-if="icone === 'reactiver'">
        <path d="M3 12a9 9 0 1 0 3-6.7" />
        <path d="M3 4v5h5" />
      </template>
      <!-- supprimer : corbeille -->
      <template v-else-if="icone === 'supprimer'">
        <path d="M4 7h16" />
        <path d="M9 7V4h6v3" />
        <path d="M6 7l1 13h10l1-13" />
      </template>
      <!-- modifier : crayon -->
      <template v-else-if="icone === 'modifier'">
        <path d="M4 20h4L19 9l-4-4L4 16v4z" />
      </template>
      <!-- voir : œil -->
      <template v-else-if="icone === 'voir'">
        <path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z" />
        <circle cx="12" cy="12" r="3" />
      </template>
    </svg>
    <slot />
  </button>
</template>