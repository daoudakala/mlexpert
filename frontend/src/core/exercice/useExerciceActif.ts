/**
 * Exercice actif de l'application (voir `exerciceActif.store.ts`).
 *
 * `exerciceId` est un ref modifiable, utilisable tel quel à la place de
 * l'ancien « exercice choisi dans la page » : il vaut le choix mémorisé de
 * l'utilisateur s'il existe toujours, sinon l'exercice OUVERT le plus récent,
 * sinon le plus récent. `exercicePrecedent` (N-1) suit le lien
 * `exercice_precedent_id` de l'exercice actif.
 */
import { computed } from "vue";

import { useAuth } from "@/core/auth/useAuth";
import { useExercices } from "@/modules/exercices/api";
import type { Exercice } from "@/modules/exercices/types";
import { useExerciceActifStore } from "./exerciceActif.store";

export function useExerciceActif() {
  const { contexteActif } = useAuth();
  const store = useExerciceActifStore();
  const entrepriseId = computed<string | null>(() => contexteActif.value?.entreprise.id ?? null);

  const { data, isLoading } = useExercices(entrepriseId);
  // Triés par date de début croissante par le backend.
  const exercices = computed<Exercice[]>(() => data.value ?? []);

  const exerciceId = computed<string | null>({
    get() {
      const liste = exercices.value;
      if (liste.length === 0) return null;
      const choisi = entrepriseId.value ? store.choix[entrepriseId.value] : undefined;
      if (choisi && liste.some((e) => e.id === choisi)) return choisi;
      const ouverts = liste.filter((e) => e.statut === "ouvert");
      return (ouverts.length > 0 ? ouverts[ouverts.length - 1] : liste[liste.length - 1]).id;
    },
    set(id) {
      if (entrepriseId.value && id) store.definir(entrepriseId.value, id);
    },
  });

  const exercice = computed<Exercice | null>(
    () => exercices.value.find((e) => e.id === exerciceId.value) ?? null,
  );
  const exercicePrecedent = computed<Exercice | null>(() => {
    const precedentId = exercice.value?.exercice_precedent_id;
    return precedentId ? (exercices.value.find((e) => e.id === precedentId) ?? null) : null;
  });
  const estCloture = computed(() => exercice.value?.statut === "cloture");

  function definir(id: string): void {
    exerciceId.value = id;
  }

  return { exercices, exerciceId, exercice, exercicePrecedent, estCloture, enChargement: isLoading, definir };
}

/** « 01/01/2026 → 31/12/2026 » */
export function libelleExercice(e: Pick<Exercice, "date_debut" | "date_fin">): string {
  const fr = (iso: string) => iso.split("-").reverse().join("/");
  return `${fr(e.date_debut)} → ${fr(e.date_fin)}`;
}