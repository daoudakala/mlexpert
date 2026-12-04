/**
 * Accès réseau de l'inventaire de caisse (V7). Fichier à part : il n'en
 * dépend pas du `api.ts` existant de la trésorerie.
 */
import { computed, type Ref } from "vue";
import { useMutation, useQuery, useQueryClient } from "@tanstack/vue-query";

import { apiClient } from "@/core/api/client";

export type TypeInventaireCaisse = "ponctuel" | "periodique" | "annuel";

export interface CoupureSaisie {
  nature: "billet" | "piece";
  valeur: number;
  quantite: number;
}

export interface InventaireCaisseCreation {
  compte_comptable_id: string;
  date_inventaire: string;
  type_inventaire: TypeInventaireCaisse;
  detail: CoupureSaisie[];
  commentaire?: string | null;
}

export interface InventaireCaisse {
  id: string;
  exercice_id: string;
  compte_comptable_id: string;
  date_inventaire: string;
  type_inventaire: TypeInventaireCaisse;
  solde_theorique: string;
  solde_physique: string;
  ecart: string; // physique − théorique : > 0 excédent, < 0 déficit
  detail: { nature: string; valeur: number; quantite: number; montant: number }[];
  commentaire: string | null;
  cree_le: string;
  modifie_le?: string | null;
}

export interface InventaireCaisseMiseAJour {
  date_inventaire?: string;
  type_inventaire?: TypeInventaireCaisse;
  detail?: CoupureSaisie[];
  commentaire?: string | null;
}

export interface SoldeTheorique {
  compte_comptable_id: string;
  date_inventaire: string;
  exercice_id: string;
  solde_theorique: string;
}

export const COUPURES_BILLETS = [10000, 5000, 2000, 1000, 500];
export const COUPURES_PIECES = [500, 250, 200, 100, 50, 25, 10, 5];

function racine(entrepriseId: Ref<string | null | undefined>): string {
  return `/tresorerie/entreprises/${entrepriseId.value}/inventaires-caisse`;
}

export function useSoldeTheoriqueCaisse(
  entrepriseId: Ref<string | null | undefined>,
  compteComptableId: Ref<string | null | undefined>,
  dateInventaire: Ref<string>,
) {
  return useQuery({
    queryKey: computed(() => ["solde-theorique-caisse", entrepriseId.value, compteComptableId.value, dateInventaire.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<SoldeTheorique>(`${racine(entrepriseId)}/solde-theorique`, {
        params: { compte_comptable_id: compteComptableId.value, date_inventaire: dateInventaire.value },
      });
      return data;
    },
    enabled: () => !!entrepriseId.value && !!compteComptableId.value && !!dateInventaire.value,
    retry: false,
  });
}

export function useInventairesCaisse(
  entrepriseId: Ref<string | null | undefined>,
  compteComptableId: Ref<string | null | undefined>,
) {
  return useQuery({
    queryKey: computed(() => ["inventaires-caisse", entrepriseId.value, compteComptableId.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<InventaireCaisse[]>(racine(entrepriseId), {
        params: { compte_comptable_id: compteComptableId.value },
      });
      return data;
    },
    enabled: () => !!entrepriseId.value && !!compteComptableId.value,
  });
}

export function useCreerInventaireCaisse(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (donnees: InventaireCaisseCreation) => {
      const { data } = await apiClient.post<InventaireCaisse>(racine(entrepriseId), donnees);
      return data;
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["inventaires-caisse"] }),
  });
}

/** V7 : modification d'un inventaire existant (un seul inventaire par caisse et par mois). */
export function useModifierInventaireCaisse(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (p: { id: string; donnees: InventaireCaisseMiseAJour }) => {
      const { data } = await apiClient.patch<InventaireCaisse>(`${racine(entrepriseId)}/${p.id}`, p.donnees);
      return data;
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["inventaires-caisse"] }),
  });
}