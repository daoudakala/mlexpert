import { computed, type Ref } from "vue";
import { useMutation, useQuery, useQueryClient } from "@tanstack/vue-query";

import { apiClient } from "@/core/api/client";
import { telechargerFichier } from "@/core/api/telechargement";
import type {
  AppliquerModeleDonnees,
  Compte,
  CompteCreation,
  CompteImportResultat,
  CompteModification,
  EcritureAvecLignes,
  EcritureCreation,
  EcritureDuplication,
  EcritureImportResultat,
  EcritureLecture,
  EcritureMiseAJour,
  EcritureExtourne,
  EcritureRecurrenteAvecLignes,
  EcritureRecurrenteCreation,
  EcritureRecurrenteMiseAJour,
  GenerationEcheancesDemande,
  GenerationEcheancesResultat,
  Journal,
  JournalCreation,
  LettrageDemande,
  LettrageReponse,
  LigneLettrage,
  ModeleEcritureAvecLignes,
  ModeleEcritureCreation,
  ModeleEcritureMiseAJour,
  PeriodeMois,
  ResumeJournalTresorerie,
} from "./types";

/** Les comptes éligibles comme compte collectif d'un tiers (compte lettrable
 * + est_collectif) — voir GET /comptabilite/entreprises/{id}/comptes/collectifs. */
export function useComptesCollectifs(entrepriseId: Ref<string | null | undefined>) {
  return useQuery({
    queryKey: ["comptes-collectifs", entrepriseId],
    queryFn: async () => {
      const { data } = await apiClient.get<Compte[]>(
        `/comptabilite/entreprises/${entrepriseId.value}/comptes/collectifs`,
      );
      return data;
    },
    enabled: () => !!entrepriseId.value,
  });
}

export interface FiltresComptes {
  recherche?: string | null;
  classe?: number | null;
  // V7 : false = inclut aussi les comptes masqués ou désactivés (défaut : actifs seulement).
  actifs_seulement?: boolean;
  limite?: number;
  decalage?: number;
}

/** Tout le plan comptable de l'entreprise (actifs par défaut) — utilisé
 * pour choisir le compte comptable d'un compte bancaire (module trésorerie)
 * et par toutes les listes déroulantes de choix de compte ailleurs dans
 * l'app. `filtres` est optionnel : un appel sans second argument se
 * comporte exactement comme avant (liste complète, jusqu'à 1000 comptes,
 * pas de recherche) — seule `ComptesListe.vue` (page de recherche
 * paginée du plan comptable) passe une recherche et une pagination. */
export function useComptesEntreprise(
  entrepriseId: Ref<string | null | undefined>,
  filtres: Ref<FiltresComptes> = computed(() => ({})) as Ref<FiltresComptes>,
) {
  return useQuery({
    queryKey: computed(() => ["comptes-entreprise", entrepriseId.value, filtres.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<Compte[]>(
        `/comptabilite/entreprises/${entrepriseId.value}/comptes`,
        {
          params: {
            recherche: filtres.value.recherche || undefined,
            classe: filtres.value.classe ?? undefined,
            actifs_seulement: filtres.value.actifs_seulement ?? undefined,
            limite: filtres.value.limite ?? 1000,
            decalage: filtres.value.decalage ?? 0,
          },
        },
      );
      return data;
    },
    enabled: () => !!entrepriseId.value,
  });
}

/** Les journaux de l'entreprise (actifs par défaut) — utilisé pour choisir
 * le journal d'un compte bancaire (module trésorerie). */
export function useJournaux(
  entrepriseId: Ref<string | null | undefined>,
  actifsSeulement: Ref<boolean> = computed(() => true) as Ref<boolean>,
) {
  return useQuery({
    queryKey: computed(() => ["journaux", entrepriseId.value, actifsSeulement.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<Journal[]>(
        `/comptabilite/entreprises/${entrepriseId.value}/journaux`,
        { params: { actifs_seulement: actifsSeulement.value } },
      );
      return data;
    },
    enabled: () => !!entrepriseId.value,
  });
}

function racineCompta(entrepriseId: Ref<string | null | undefined>): string {
  return `/comptabilite/entreprises/${entrepriseId.value}`;
}

// --- Plan comptable (extensions propres à l'entreprise) ----------------------

export function useMutationsComptes(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  const invalider = () => {
    queryClient.invalidateQueries({ queryKey: ["comptes-entreprise"] });
    queryClient.invalidateQueries({ queryKey: ["comptes-collectifs"] });
  };

  const creer = useMutation({
    mutationFn: async (donnees: CompteCreation) => {
      const { data } = await apiClient.post<Compte>(`${racineCompta(entrepriseId)}/comptes`, donnees);
      return data;
    },
    onSuccess: invalider,
  });

  // V6 : modification d'un compte sans écriture (le backend refuse sinon).
  const modifier = useMutation({
    mutationFn: async ({ id, donnees }: { id: string; donnees: CompteModification }) => {
      const { data } = await apiClient.patch<Compte>(`${racineCompta(entrepriseId)}/comptes/${id}`, donnees);
      return data;
    },
    onSuccess: invalider,
  });

  const desactiver = useMutation({
    mutationFn: async (id: string) => {
      await apiClient.post(`${racineCompta(entrepriseId)}/comptes/${id}/desactiver`);
    },
    onSuccess: invalider,
  });

  // Suppression définitive d'une extension jamais utilisée (le backend
  // refuse, avec la raison, si le compte porte des écritures, des
  // sous-comptes, des tiers...).
  const supprimer = useMutation({
    mutationFn: async (id: string) => {
      await apiClient.post(`${racineCompta(entrepriseId)}/comptes/${id}/supprimer`);
    },
    onSuccess: invalider,
  });

  // Import en masse (CSV/Excel, voir ComptesListe.vue) : upload multipart,
  // comme le dépôt de document (`documents/api.ts`) — axios fixe lui-même
  // le Content-Type multipart/form-data à partir du FormData.
  const importer = useMutation({
    mutationFn: async (fichier: File) => {
      const formulaire = new FormData();
      formulaire.append("fichier", fichier);
      const { data } = await apiClient.post<CompteImportResultat>(
        `${racineCompta(entrepriseId)}/comptes/importer`,
        formulaire,
      );
      return data;
    },
    onSuccess: invalider,
  });

  // V7 : réaffiche un compte du plan global masqué pour cette entreprise.
  const reafficher = useMutation({
    mutationFn: async (id: string) => {
      const { data } = await apiClient.post<Compte>(`${racineCompta(entrepriseId)}/comptes/${id}/reafficher`);
      return data;
    },
    onSuccess: invalider,
  });

  return { creer, modifier, desactiver, supprimer, reafficher, importer };
}

// --- Mois de travail (périodes de l'exercice) -------------------------------

export function usePeriodesExercice(
  entrepriseId: Ref<string | null | undefined>,
  exerciceId: Ref<string | null | undefined>,
) {
  return useQuery({
    queryKey: computed(() => ["periodes-exercice", entrepriseId.value, exerciceId.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<PeriodeMois[]>(
        `/entreprises/${entrepriseId.value}/exercices/${exerciceId.value}/periodes`,
      );
      return data;
    },
    enabled: () => !!entrepriseId.value && !!exerciceId.value,
  });
}

/** Crée les mois manquants de l'exercice (idempotent). */
export function useMutationGenererMois(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (exerciceId: string) => {
      const { data } = await apiClient.post<PeriodeMois[]>(
        `/entreprises/${entrepriseId.value}/exercices/${exerciceId}/periodes/generer-mensuelles`,
      );
      return data;
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["periodes-exercice"] }),
  });
}

/** Solde initial / débits / crédits / solde final d'un journal de caisse ou
 * de banque sur un mois — voir GET .../journaux/{id}/resume. */
export function useResumeJournal(
  entrepriseId: Ref<string | null | undefined>,
  journalId: Ref<string | null | undefined>,
  dateDebut: Ref<string | null | undefined>,
  dateFin: Ref<string | null | undefined>,
) {
  return useQuery({
    queryKey: computed(() => [
      "resume-journal",
      entrepriseId.value,
      journalId.value,
      dateDebut.value,
      dateFin.value,
    ]),
    queryFn: async () => {
      const { data } = await apiClient.get<ResumeJournalTresorerie>(
        `${racineCompta(entrepriseId)}/journaux/${journalId.value}/resume`,
        { params: { date_debut: dateDebut.value, date_fin: dateFin.value } },
      );
      return data;
    },
    enabled: () => !!entrepriseId.value && !!journalId.value && !!dateDebut.value && !!dateFin.value,
  });
}

// --- À-nouveaux ------------------------------------------------------------

export function useMutationGenererANouveaux(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (exerciceId: string) => {
      const { data } = await apiClient.post<EcritureLecture>(
        `${racineCompta(entrepriseId)}/exercices/${exerciceId}/a-nouveaux`,
      );
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["ecritures"] });
      queryClient.invalidateQueries({ queryKey: ["journaux"] });
    },
  });
}

/** Régénération TRACÉE des à-nouveaux : extourne les à-nouveaux existants puis
 * les refait. Le motif est obligatoire (5 caractères minimum). */
export function useMutationRegenererANouveaux(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ exerciceId, motif }: { exerciceId: string; motif: string }) => {
      const { data } = await apiClient.post<EcritureLecture>(
        `${racineCompta(entrepriseId)}/exercices/${exerciceId}/a-nouveaux`,
        { regenerer: true, motif },
      );
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["ecritures"] });
      queryClient.invalidateQueries({ queryKey: ["resume-journal"] });
    },
  });
}

// --- Journaux ------------------------------------------------------------------

export function useMutationsJournaux(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  const invalider = () => queryClient.invalidateQueries({ queryKey: ["journaux"] });

  const creer = useMutation({
    mutationFn: async (donnees: JournalCreation) => {
      const { data } = await apiClient.post<Journal>(`${racineCompta(entrepriseId)}/journaux`, donnees);
      return data;
    },
    onSuccess: () => {
      invalider();
      queryClient.invalidateQueries({ queryKey: ["comptes-entreprise"] });
    },
  });

  const desactiver = useMutation({
    mutationFn: async (id: string) => {
      await apiClient.post(`${racineCompta(entrepriseId)}/journaux/${id}/desactiver`);
    },
    onSuccess: invalider,
  });

  const reactiver = useMutation({
    mutationFn: async (id: string) => {
      await apiClient.post(`${racineCompta(entrepriseId)}/journaux/${id}/reactiver`);
    },
    onSuccess: invalider,
  });

  // Journaux créés par l'utilisateur uniquement, et vides (le backend refuse
  // sinon, avec la raison). Supprime aussi le compte de trésorerie lié si
  // possible : on rafraîchit donc aussi le plan comptable.
  const supprimer = useMutation({
    mutationFn: async (id: string) => {
      await apiClient.post(`${racineCompta(entrepriseId)}/journaux/${id}/supprimer`);
    },
    onSuccess: () => {
      invalider();
      queryClient.invalidateQueries({ queryKey: ["comptes-entreprise"] });
    },
  });

  return { creer, desactiver, reactiver, supprimer };
}

// --- Modèles d'écriture (saisie par modèle) ---------------------------------
// Un modèle fige le compte et le sens de chaque ligne ; le montant se
// saisit toujours au moment de l'appliquer (voir types.ts).

export function useModelesEcriture(
  entrepriseId: Ref<string | null | undefined>,
  actifsSeulement: Ref<boolean> = computed(() => true) as Ref<boolean>,
) {
  return useQuery({
    queryKey: computed(() => ["modeles-ecriture", entrepriseId.value, actifsSeulement.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<ModeleEcritureAvecLignes[]>(
        `${racineCompta(entrepriseId)}/modeles-ecriture`,
        { params: { actifs_seulement: actifsSeulement.value } },
      );
      return data;
    },
    enabled: () => !!entrepriseId.value,
  });
}

export function useModeleEcriture(
  entrepriseId: Ref<string | null | undefined>,
  modeleId: Ref<string | null>,
) {
  return useQuery({
    queryKey: ["modele-ecriture-detail", entrepriseId, modeleId],
    queryFn: async () => {
      const { data } = await apiClient.get<ModeleEcritureAvecLignes>(
        `${racineCompta(entrepriseId)}/modeles-ecriture/${modeleId.value}`,
      );
      return data;
    },
    enabled: () => !!entrepriseId.value && !!modeleId.value,
  });
}

export function useMutationsModelesEcriture(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  const invalider = () => queryClient.invalidateQueries({ queryKey: ["modeles-ecriture"] });
  const invaliderDetail = () =>
    queryClient.invalidateQueries({ queryKey: ["modele-ecriture-detail"] });

  const creer = useMutation({
    mutationFn: async (donnees: ModeleEcritureCreation) => {
      const { data } = await apiClient.post<ModeleEcritureAvecLignes>(
        `${racineCompta(entrepriseId)}/modeles-ecriture`,
        donnees,
      );
      return data;
    },
    onSuccess: invalider,
  });

  const modifier = useMutation({
    mutationFn: async ({ id, donnees }: { id: string; donnees: ModeleEcritureMiseAJour }) => {
      const { data } = await apiClient.patch<ModeleEcritureAvecLignes>(
        `${racineCompta(entrepriseId)}/modeles-ecriture/${id}`,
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
    mutationFn: async (id: string) => {
      const { data } = await apiClient.patch<ModeleEcritureAvecLignes>(
        `${racineCompta(entrepriseId)}/modeles-ecriture/${id}`,
        { actif: false },
      );
      return data;
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  const appliquer = useMutation({
    mutationFn: async ({ id, donnees }: { id: string; donnees: AppliquerModeleDonnees }) => {
      const { data } = await apiClient.post<EcritureAvecLignes>(
        `${racineCompta(entrepriseId)}/modeles-ecriture/${id}/appliquer`,
        donnees,
      );
      return data;
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["ecritures"] }),
  });

  return { creer, modifier, desactiver, appliquer };
}

// --- Écritures récurrentes ---------------------------------------------------

export function useEcrituresRecurrentes(
  entrepriseId: Ref<string | null | undefined>,
  actifsSeulement: Ref<boolean> = computed(() => true) as Ref<boolean>,
) {
  return useQuery({
    queryKey: computed(() => ["ecritures-recurrentes", entrepriseId.value, actifsSeulement.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<EcritureRecurrenteAvecLignes[]>(
        `${racineCompta(entrepriseId)}/ecritures-recurrentes`,
        { params: { actifs_seulement: actifsSeulement.value } },
      );
      return data;
    },
    enabled: () => !!entrepriseId.value,
  });
}

export function useEcritureRecurrente(
  entrepriseId: Ref<string | null | undefined>,
  ecritureRecurrenteId: Ref<string | null>,
) {
  return useQuery({
    queryKey: ["ecriture-recurrente-detail", entrepriseId, ecritureRecurrenteId],
    queryFn: async () => {
      const { data } = await apiClient.get<EcritureRecurrenteAvecLignes>(
        `${racineCompta(entrepriseId)}/ecritures-recurrentes/${ecritureRecurrenteId.value}`,
      );
      return data;
    },
    enabled: () => !!entrepriseId.value && !!ecritureRecurrenteId.value,
  });
}

export function useMutationsEcrituresRecurrentes(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  const invalider = () => queryClient.invalidateQueries({ queryKey: ["ecritures-recurrentes"] });
  const invaliderDetail = () =>
    queryClient.invalidateQueries({ queryKey: ["ecriture-recurrente-detail"] });

  const creer = useMutation({
    mutationFn: async (donnees: EcritureRecurrenteCreation) => {
      const { data } = await apiClient.post<EcritureRecurrenteAvecLignes>(
        `${racineCompta(entrepriseId)}/ecritures-recurrentes`,
        donnees,
      );
      return data;
    },
    onSuccess: invalider,
  });

  const modifier = useMutation({
    mutationFn: async ({ id, donnees }: { id: string; donnees: EcritureRecurrenteMiseAJour }) => {
      const { data } = await apiClient.patch<EcritureRecurrenteAvecLignes>(
        `${racineCompta(entrepriseId)}/ecritures-recurrentes/${id}`,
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
    mutationFn: async (id: string) => {
      const { data } = await apiClient.patch<EcritureRecurrenteAvecLignes>(
        `${racineCompta(entrepriseId)}/ecritures-recurrentes/${id}`,
        { actif: false },
      );
      return data;
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  const activer = useMutation({
    mutationFn: async (id: string) => {
      const { data } = await apiClient.patch<EcritureRecurrenteAvecLignes>(
        `${racineCompta(entrepriseId)}/ecritures-recurrentes/${id}`,
        { actif: true },
      );
      return data;
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  const genererEcheances = useMutation({
    mutationFn: async ({ id, donnees }: { id: string; donnees: GenerationEcheancesDemande }) => {
      const { data } = await apiClient.post<GenerationEcheancesResultat>(
        `${racineCompta(entrepriseId)}/ecritures-recurrentes/${id}/generer`,
        donnees,
      );
      return data;
    },
    onSuccess: () => {
      invaliderDetail();
      invalider();
      queryClient.invalidateQueries({ queryKey: ["ecritures"] });
    },
  });

  return { creer, modifier, desactiver, activer, genererEcheances };
}

// --- Écritures -------------------------------------------------------------

export interface FiltresEcritures {
  journalId?: string | null;
  exerciceId?: string | null;
  statut?: string | null;
}

export function useListeEcritures(
  entrepriseId: Ref<string | null | undefined>,
  filtres: Ref<FiltresEcritures>,
) {
  return useQuery({
    queryKey: computed(() => ["ecritures", entrepriseId.value, filtres.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<EcritureLecture[]>(`${racineCompta(entrepriseId)}/ecritures`, {
        params: {
          journal_id: filtres.value.journalId || undefined,
          exercice_id: filtres.value.exerciceId || undefined,
          statut: filtres.value.statut || undefined,
        },
      });
      return data;
    },
    enabled: () => !!entrepriseId.value,
  });
}

export function useEcriture(
  entrepriseId: Ref<string | null | undefined>,
  ecritureId: Ref<string | null>,
) {
  return useQuery({
    queryKey: ["ecriture-detail", entrepriseId, ecritureId],
    queryFn: async () => {
      const { data } = await apiClient.get<EcritureAvecLignes>(
        `${racineCompta(entrepriseId)}/ecritures/${ecritureId.value}`,
      );
      return data;
    },
    enabled: () => !!entrepriseId.value && !!ecritureId.value,
  });
}

export function useExournantes(
  entrepriseId: Ref<string | null | undefined>,
  ecritureId: Ref<string | null>,
) {
  return useQuery({
    queryKey: ["ecriture-extournantes", entrepriseId, ecritureId],
    queryFn: async () => {
      const { data } = await apiClient.get<EcritureLecture[]>(
        `${racineCompta(entrepriseId)}/ecritures/${ecritureId.value}/extournant`,
      );
      return data;
    },
    enabled: () => !!entrepriseId.value && !!ecritureId.value,
  });
}

export function useMutationsEcritures(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  const invalider = () => {
    queryClient.invalidateQueries({ queryKey: ["ecritures"] });
    // Le récapitulatif caisse/banque dépend des écritures validées.
    queryClient.invalidateQueries({ queryKey: ["resume-journal"] });
  };
  // Clé partielle volontaire, même raisonnement que tiers/api.ts et
  // tresorerie/api.ts : le matching par préfixe de invalidateQueries
  // suffit, pas besoin de reconstruire la clé exacte.
  const invaliderDetail = () => queryClient.invalidateQueries({ queryKey: ["ecriture-detail"] });

  const creer = useMutation({
    mutationFn: async (donnees: EcritureCreation) => {
      const { data } = await apiClient.post<EcritureAvecLignes>(
        `${racineCompta(entrepriseId)}/ecritures`,
        donnees,
      );
      return data;
    },
    onSuccess: invalider,
  });

  const modifier = useMutation({
    mutationFn: async ({ id, donnees }: { id: string; donnees: EcritureMiseAJour }) => {
      const { data } = await apiClient.patch<EcritureAvecLignes>(
        `${racineCompta(entrepriseId)}/ecritures/${id}`,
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
      await apiClient.post(`${racineCompta(entrepriseId)}/ecritures/${id}/supprimer`);
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  const valider = useMutation({
    mutationFn: async (id: string) => {
      const { data } = await apiClient.post<EcritureLecture>(
        `${racineCompta(entrepriseId)}/ecritures/${id}/valider`,
      );
      return data;
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  const dupliquer = useMutation({
    mutationFn: async ({ id, donnees }: { id: string; donnees: EcritureDuplication }) => {
      const { data } = await apiClient.post<EcritureAvecLignes>(
        `${racineCompta(entrepriseId)}/ecritures/${id}/dupliquer`,
        donnees,
      );
      return data;
    },
    onSuccess: invalider,
  });

  const extourner = useMutation({
    mutationFn: async ({ id, donnees }: { id: string; donnees: EcritureExtourne }) => {
      const { data } = await apiClient.post<EcritureAvecLignes>(
        `${racineCompta(entrepriseId)}/ecritures/${id}/extourner`,
        donnees,
      );
      return data;
    },
    onSuccess: () => {
      invalider();
      invaliderDetail();
    },
  });

  const importer = useMutation({
    mutationFn: async (fichier: File) => {
      const formulaire = new FormData();
      formulaire.append("fichier", fichier);
      const { data } = await apiClient.post<EcritureImportResultat>(
        `${racineCompta(entrepriseId)}/ecritures/importer`,
        formulaire,
      );
      return data;
    },
    onSuccess: invalider,
  });

  return { creer, modifier, supprimer, valider, dupliquer, extourner, importer };
}

// --- Lettrage manuel (comptes généraux / tiers) -----------------------------

export interface FiltresLignesLettrage {
  tiersId?: string | null;
  // undefined = toutes, true = seulement lettrées, false = seulement non
  // lettrées — voir ServiceComptabilite.lister_lignes_lettrage.
  lettrees?: boolean;
}

export function useLignesLettrage(
  entrepriseId: Ref<string | null | undefined>,
  compteId: Ref<string | null>,
  filtres: Ref<FiltresLignesLettrage>,
) {
  return useQuery({
    queryKey: computed(() => ["lignes-lettrage", entrepriseId.value, compteId.value, filtres.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<LigneLettrage[]>(
        `${racineCompta(entrepriseId)}/comptes/${compteId.value}/lignes-lettrage`,
        {
          params: {
            tiers_id: filtres.value.tiersId || undefined,
            lettrees: filtres.value.lettrees,
          },
        },
      );
      return data;
    },
    enabled: () => !!entrepriseId.value && !!compteId.value,
  });
}

/** V7 : lettre automatique proposée pour le prochain lettrage de ce compte. */
export function useProchaineLettre(
  entrepriseId: Ref<string | null | undefined>,
  compteId: Ref<string | null>,
) {
  return useQuery({
    queryKey: computed(() => ["lignes-lettrage-prochaine-lettre", entrepriseId.value, compteId.value]),
    queryFn: async () => {
      const { data } = await apiClient.get<{ lettre: string }>(
        `${racineCompta(entrepriseId)}/comptes/${compteId.value}/prochaine-lettre`,
      );
      return data.lettre;
    },
    enabled: () => !!entrepriseId.value && !!compteId.value,
  });
}

export function useMutationsLettrage(entrepriseId: Ref<string | null | undefined>) {
  const queryClient = useQueryClient();
  const invalider = () => queryClient.invalidateQueries({ queryKey: ["lignes-lettrage"] });

  const lettrer = useMutation({
    // `code_lettrage` (V7) : lettre choisie ; absent = lettre automatique.
    mutationFn: async (donnees: LettrageDemande & { code_lettrage?: string }) => {
      const { data } = await apiClient.post<LettrageReponse>(
        `${racineCompta(entrepriseId)}/lettrages`,
        donnees,
      );
      return data;
    },
    onSuccess: invalider,
  });

  const delettrer = useMutation({
    // Une lettre n'est unique que par compte : on envoie aussi le compte.
    mutationFn: async ({ codeLettrage, compteId }: { codeLettrage: string; compteId: string }) => {
      await apiClient.post(`${racineCompta(entrepriseId)}/lettrages/annuler`, {
        code_lettrage: codeLettrage,
        compte_id: compteId,
      });
    },
    onSuccess: invalider,
  });

  // Lettrage automatique prudent : paires débit/crédit de même montant,
  // de journaux différents.
  const lettrerAutomatiquement = useMutation({
    mutationFn: async ({ compteId, tiersId }: { compteId: string; tiersId: string | null }) => {
      const { data } = await apiClient.post<{ lettrages_crees: number; codes: string[] }>(
        `${racineCompta(entrepriseId)}/comptes/${compteId}/lettrage-automatique`,
        { tiers_id: tiersId },
      );
      return data;
    },
    onSuccess: invalider,
  });

  return { lettrer, delettrer, lettrerAutomatiquement };
}

// --- Exports Excel -------------------------------------------------------------

export interface FiltresExportEcritures {
  journalId?: string | null;
  exerciceId?: string | null;
  dateDebut?: string | null;
  dateFin?: string | null;
  statut?: string | null;
}

export function exporterJournalEcritures(
  entrepriseId: Ref<string | null | undefined>,
  f: FiltresExportEcritures,
): Promise<void> {
  return telechargerFichier(
    `${racineCompta(entrepriseId)}/export/journal-ecritures`,
    { journal_id: f.journalId, exercice_id: f.exerciceId, date_debut: f.dateDebut, date_fin: f.dateFin, statut: f.statut },
    "journal_ecritures.xlsx",
  );
}

export function exporterPlanComptable(entrepriseId: Ref<string | null | undefined>): Promise<void> {
  return telechargerFichier(`${racineCompta(entrepriseId)}/export/plan-comptable`, {}, "plan_comptable.xlsx");
}

export function exporterLettrage(
  entrepriseId: Ref<string | null | undefined>,
  compteId: string,
  tiersId: string | null,
): Promise<void> {
  return telechargerFichier(
    `${racineCompta(entrepriseId)}/comptes/${compteId}/lettrage/export`,
    { tiers_id: tiersId },
    "lettrage.xlsx",
  );
}