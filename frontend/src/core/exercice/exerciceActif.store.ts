/**
 * Exercice actif de la session : un seul choix par entreprise, partagé par
 * tous les modules (tableau de bord, journaux, écritures, balances,
 * immobilisations, lettrage). Mémorisé dans le navigateur pour survivre à un
 * rechargement ; le stockage peut être indisponible (navigation privée) :
 * l'application fonctionne alors sans mémoire.
 */
import { defineStore } from "pinia";
import { ref } from "vue";

const CLE_STOCKAGE = "mlexpert.exercice-actif";

function lire(): Record<string, string> {
  try {
    const brut = window.localStorage.getItem(CLE_STOCKAGE);
    const valeur = brut ? JSON.parse(brut) : {};
    return typeof valeur === "object" && valeur !== null ? (valeur as Record<string, string>) : {};
  } catch {
    return {};
  }
}

export const useExerciceActifStore = defineStore("exerciceActif", () => {
  /** entreprise_id -> exercice_id choisi. */
  const choix = ref<Record<string, string>>(lire());

  function definir(entrepriseId: string, exerciceId: string): void {
    choix.value = { ...choix.value, [entrepriseId]: exerciceId };
    try {
      window.localStorage.setItem(CLE_STOCKAGE, JSON.stringify(choix.value));
    } catch {
      /* stockage indisponible : le choix reste valable pour la session */
    }
  }

  return { choix, definir };
});