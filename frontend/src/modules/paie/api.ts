/**
 * Accès réseau du module paie — employés, rubriques, bulletins. Même
 * convention que immobilisations/tresorerie : pas de suppression dure
 * pour employé/rubrique (désactivation logique), un brouillon de bulletin
 * peut être supprimé mais pas un bulletin validé (voir service.py).
 */
import { computed, type Ref } from "vue";
import { useMutation, useQuery, useQueryClient } from "@tanstack/vue-query";

import { apiClient } from "@/core/api/client";
import { telechargerFichier } from "@/core/api/telechargement";
import type { EcritureLecture } from "@/modules/comptabilite/types";
import type {
  Bulletin,
  BulletinCalculeCreation,
  BulletinCreation,
  CalculBulletin,
  BulletinMiseAJourLignes,
  Employe,
  EmployeCreation,
  EmployeMiseAJour,
  GenerationEcritureBulletinDemande,
  LigneBulletin,
  LogoPaie,
  ParametresPaie,
  RecapSalaires,
  RubriquePaie,
  RubriquePaieCreation,
  SimulationBulletinDemande,
} from "./types";

function racinePaie(entrepriseId: Ref<string | null | undefined>): string {
  return `/paie/entreprises/${entrepriseId.value}`;
}

// --- Employés ----------------------------------------------------------------

export interface FiltresEmployes {
  actifsSeulement?: boolean;
}

export function useListeEmployes(
  entrepriseId: Ref<string | null | undefined>,
  filtres: Ref<FiltresEmployes>,
) {
  return useQuery({
    queryKey: computed(() => ["employes", entrepriseId.value, filtres.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<Employe[]>(`${racinePaie(entrepriseId)}/employes`, {
        params: { actifs_seulement: filtres.value.actifsSeulement ?? true },
      });
      return data;
    },
    enabled: () => !!entrepriseId.value,
  });
}

export function useEmploye(entrepriseId: Ref<string | null | undefined>, employeId: Ref<string | null>) {
  return useQuery({
    queryKey: ["employe-detail", entrepriseId, employeId],
    queryFn: async () => {
      const { data } = await apiClient.get<Employe>(
        `${racinePaie(entrepriseId)}/employes/${employeId.value}`,
      );
      return data;
    },
    enabled: () => !!entrepriseId.value && !!employeId.value,
  });
}

export function useMutationsEmployes(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  const invalider = () => queryClient.invalidateQueries({ queryKey: ["employes"] });
  const invaliderDetail = () => queryClient.invalidateQueries({ queryKey: ["employe-detail"] });

  const creer = useMutation({
    mutationFn: async (donnees: EmployeCreation) => {
      const { data } = await apiClient.post<Employe>(`${racinePaie(entrepriseId)}/employes`, donnees);
      return data;
    },
    onSuccess: invalider,
  });

  const modifier = useMutation({
    mutationFn: async ({ id, donnees }: { id: string; donnees: EmployeMiseAJour }) => {
      const { data } = await apiClient.patch<Employe>(
        `${racinePaie(entrepriseId)}/employes/${id}`,
        donnees,
      );
      return data;
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  const desactiver = useMutation({
    mutationFn: async ({ id, date_sortie }: { id: string; date_sortie: string }) => {
      const { data } = await apiClient.post<Employe>(
        `${racinePaie(entrepriseId)}/employes/${id}/desactiver`,
        { date_sortie },
      );
      return data;
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  const reactiver = useMutation({
    mutationFn: async (id: string) => {
      const { data } = await apiClient.post<Employe>(
        `${racinePaie(entrepriseId)}/employes/${id}/reactiver`,
      );
      return data;
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  return { creer, modifier, desactiver, reactiver };
}

// --- Rubriques de paie ---------------------------------------------------------

export function useListeRubriques(
  entrepriseId: Ref<string | null | undefined>,
  actifsSeulement: Ref<boolean> = computed(() => true) as Ref<boolean>,
) {
  return useQuery({
    queryKey: computed(() => ["rubriques-paie", entrepriseId.value, actifsSeulement.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<RubriquePaie[]>(`${racinePaie(entrepriseId)}/rubriques`, {
        params: { actifs_seulement: actifsSeulement.value },
      });
      return data;
    },
    enabled: () => !!entrepriseId.value,
  });
}

export function useMutationsRubriques(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  const invalider = () => queryClient.invalidateQueries({ queryKey: ["rubriques-paie"] });

  const creer = useMutation({
    mutationFn: async (donnees: RubriquePaieCreation) => {
      const { data } = await apiClient.post<RubriquePaie>(
        `${racinePaie(entrepriseId)}/rubriques`,
        donnees,
      );
      return data;
    },
    onSuccess: invalider,
  });

  const definirCompteComptable = useMutation({
    mutationFn: async ({ id, compteComptableId }: { id: string; compteComptableId: string }) => {
      const { data } = await apiClient.post<RubriquePaie>(
        `${racinePaie(entrepriseId)}/rubriques/${id}/compte-comptable`,
        { compte_comptable_id: compteComptableId },
      );
      return data;
    },
    onSuccess: invalider,
  });

  const desactiver = useMutation({
    mutationFn: async (id: string) => {
      await apiClient.post(`${racinePaie(entrepriseId)}/rubriques/${id}/desactiver`);
    },
    onSuccess: invalider,
  });

  return { creer, definirCompteComptable, desactiver };
}

// --- Bulletins de paie -----------------------------------------------------------

export interface FiltresBulletins {
  employeId?: string;
  exerciceId?: string;
  statut?: string;
}

export function useListeBulletins(
  entrepriseId: Ref<string | null | undefined>,
  filtres: Ref<FiltresBulletins>,
) {
  return useQuery({
    queryKey: computed(() => ["bulletins", entrepriseId.value, filtres.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<Bulletin[]>(`${racinePaie(entrepriseId)}/bulletins`, {
        params: {
          employe_id: filtres.value.employeId || undefined,
          exercice_id: filtres.value.exerciceId || undefined,
          statut: filtres.value.statut || undefined,
        },
      });
      return data;
    },
    enabled: () => !!entrepriseId.value,
  });
}

export function useBulletin(entrepriseId: Ref<string | null | undefined>, bulletinId: Ref<string | null>) {
  return useQuery({
    queryKey: ["bulletin-detail", entrepriseId, bulletinId],
    queryFn: async () => {
      const { data } = await apiClient.get<Bulletin>(
        `${racinePaie(entrepriseId)}/bulletins/${bulletinId.value}`,
      );
      return data;
    },
    enabled: () => !!entrepriseId.value && !!bulletinId.value,
  });
}

export function useLignesBulletin(
  entrepriseId: Ref<string | null | undefined>,
  bulletinId: Ref<string | null>,
) {
  return useQuery({
    queryKey: ["bulletin-lignes", entrepriseId, bulletinId],
    queryFn: async () => {
      const { data } = await apiClient.get<LigneBulletin[]>(
        `${racinePaie(entrepriseId)}/bulletins/${bulletinId.value}/lignes`,
      );
      return data;
    },
    enabled: () => !!entrepriseId.value && !!bulletinId.value,
  });
}

export function useMutationsBulletins(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  const invalider = () => queryClient.invalidateQueries({ queryKey: ["bulletins"] });
  const invaliderDetail = () => {
    queryClient.invalidateQueries({ queryKey: ["bulletin-detail"] });
    queryClient.invalidateQueries({ queryKey: ["bulletin-lignes"] });
  };

  const creer = useMutation({
    mutationFn: async (donnees: BulletinCreation) => {
      const { data } = await apiClient.post<Bulletin>(`${racinePaie(entrepriseId)}/bulletins`, donnees);
      return data;
    },
    onSuccess: invalider,
  });

  const modifier = useMutation({
    mutationFn: async ({ id, donnees }: { id: string; donnees: BulletinMiseAJourLignes }) => {
      const { data } = await apiClient.patch<Bulletin>(
        `${racinePaie(entrepriseId)}/bulletins/${id}`,
        donnees,
      );
      return data;
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  const supprimer = useMutation({
    mutationFn: async (id: string) => {
      await apiClient.post(`${racinePaie(entrepriseId)}/bulletins/${id}/supprimer`);
    },
    onSuccess: invalider,
  });

  const valider = useMutation({
    mutationFn: async (id: string) => {
      const { data } = await apiClient.post<Bulletin>(
        `${racinePaie(entrepriseId)}/bulletins/${id}/valider`,
      );
      return data;
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  const genererEcriture = useMutation({
    mutationFn: async ({ id, donnees }: { id: string; donnees: GenerationEcritureBulletinDemande }) => {
      const { data } = await apiClient.post<EcritureLecture>(
        `${racinePaie(entrepriseId)}/bulletins/${id}/generer-ecriture`,
        donnees,
      );
      return data;
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  // V6 : correction d'un bulletin validé par un bulletin inverse.
  const inverser = useMutation({
    mutationFn: async (id: string) => {
      const { data } = await apiClient.post<Bulletin>(`${racinePaie(entrepriseId)}/bulletins/${id}/inverse`);
      return data;
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  return { creer, modifier, supprimer, valider, genererEcriture, inverser };
}

// --- Paramètres de paie et calcul automatique ----------------------------------

export function useParametresPaie(entrepriseId: Ref<string | null | undefined>) {
  return useQuery({
    queryKey: computed(() => ["parametres-paie", entrepriseId.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<ParametresPaie>(`${racinePaie(entrepriseId)}/parametres`);
      return data;
    },
    enabled: () => !!entrepriseId.value,
  });
}

export function useEnregistrerParametresPaie(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (donnees: ParametresPaie) => {
      const { data } = await apiClient.put<ParametresPaie>(`${racinePaie(entrepriseId)}/parametres`, donnees);
      return data;
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["parametres-paie"] }),
  });
}

/** Aperçu en direct : le calcul est fait par le backend, qui reste l'unique source des formules. */
export function useSimulerBulletin(entrepriseId: Ref<string | null | undefined>) {
  return useMutation({
    mutationFn: async (donnees: SimulationBulletinDemande) => {
      const { data } = await apiClient.post<CalculBulletin>(
        `${racinePaie(entrepriseId)}/bulletins/simulation`,
        donnees,
      );
      return data;
    },
  });
}

export function useCreerBulletinCalcule(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (donnees: BulletinCalculeCreation) => {
      const { data } = await apiClient.post<Bulletin>(`${racinePaie(entrepriseId)}/bulletins/calcules`, donnees);
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["bulletins"] });
      queryClient.invalidateQueries({ queryKey: ["rubriques-paie"] });
    },
  });
}

// --- V6 : logo de l'en-tête du bulletin --------------------------------------------

export function useLogoPaie(entrepriseId: Ref<string | null | undefined>) {
  return useQuery({
    queryKey: computed(() => ["logo-paie", entrepriseId.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<LogoPaie>(`${racinePaie(entrepriseId)}/logo`);
      return data.logo;
    },
    enabled: () => !!entrepriseId.value,
  });
}

export function useMutationsLogo(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  const invalider = () => queryClient.invalidateQueries({ queryKey: ["logo-paie"] });

  const enregistrer = useMutation({
    mutationFn: async (logo: string) => {
      const { data } = await apiClient.put<LogoPaie>(`${racinePaie(entrepriseId)}/logo`, { logo });
      return data.logo;
    },
    onSuccess: invalider,
  });

  const supprimer = useMutation({
    mutationFn: async () => {
      await apiClient.delete(`${racinePaie(entrepriseId)}/logo`);
    },
    onSuccess: invalider,
  });

  return { enregistrer, supprimer };
}

/** Lit un fichier image choisi par l'utilisateur et le renvoie en URL de données. */
export function lireImageEnUrlDeDonnees(fichier: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const lecteur = new FileReader();
    lecteur.onload = () => resolve(String(lecteur.result));
    lecteur.onerror = () => reject(new Error("Lecture du fichier impossible."));
    lecteur.readAsDataURL(fichier);
  });
}

// --- V6 : état récapitulatif annuel des salaires ---------------------------------------

export function useRecapitulatifAnnuel(
  entrepriseId: Ref<string | null | undefined>,
  exerciceId: Ref<string | null | undefined>,
) {
  return useQuery({
    queryKey: computed(() => ["recapitulatif-salaires", entrepriseId.value, exerciceId.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<RecapSalaires>(`${racinePaie(entrepriseId)}/recapitulatif-annuel`, {
        params: { exercice_id: exerciceId.value },
      });
      return data;
    },
    enabled: () => !!entrepriseId.value && !!exerciceId.value,
  });
}

export function exporterRecapitulatifAnnuel(entrepriseId: string, exerciceId: string): Promise<void> {
  return telechargerFichier(
    `/paie/entreprises/${entrepriseId}/recapitulatif-annuel/export`,
    { exercice_id: exerciceId },
    "recapitulatif-salaires.xlsx",
  );
}