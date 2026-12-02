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
type Icone =
  | "desactiver" | "reactiver" | "supprimer" | "modifier" | "voir"
  | "cloturer" | "generer" | "telecharger" | "confirmer" | "fermer" | "retour" | "joindre"
  | "aucune";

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
      <!-- clôturer : cadenas -->
      <template v-else-if="icone === 'cloturer'">
        <rect x="5" y="11" width="14" height="9" rx="2" />
        <path d="M8 11V8a4 4 0 0 1 8 0v3" />
      </template>
      <!-- générer : plus dans un cercle -->
      <template v-else-if="icone === 'generer'">
        <circle cx="12" cy="12" r="9" />
        <path d="M12 8v8M8 12h8" />
      </template>
      <!-- télécharger : flèche vers le bas -->
      <template v-else-if="icone === 'telecharger'">
        <path d="M12 4v11" />
        <path d="M7 11l5 5 5-5" />
        <path d="M5 20h14" />
      </template>
      <!-- confirmer : coche -->
      <template v-else-if="icone === 'confirmer'">
        <path d="M5 12.5l4.5 4.5L19 7.5" />
      </template>
      <!-- fermer / ignorer / détacher : croix -->
      <template v-else-if="icone === 'fermer'">
        <path d="M6 6l12 12M18 6L6 18" />
      </template>
      <!-- retour : flèche vers la gauche -->
      <template v-else-if="icone === 'retour'">
        <path d="M19 12H5" />
        <path d="M11 6l-6 6 6 6" />
      </template>
      <!-- joindre : trombone -->
      <template v-else-if="icone === 'joindre'">
        <path d="M20 11l-8.5 8.5a5 5 0 0 1-7-7L13 4a3.5 3.5 0 0 1 5 5l-8.5 8.5a2 2 0 0 1-3-3L14 7" />
      </template>
    </svg>
    <slot />
  </button>
</template>