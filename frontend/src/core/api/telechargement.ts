import { apiClient } from "./client";

/**
 * Télécharge un fichier renvoyé par le backend (export Excel) : la requête
 * passe par `apiClient` (jeton d'authentification), puis le navigateur
 * enregistre le contenu sous `nomFichier`.
 */
export async function telechargerFichier(
  url: string,
  params: Record<string, string | undefined | null>,
  nomFichier: string,
): Promise<void> {
  const nettoye = Object.fromEntries(Object.entries(params).filter(([, v]) => v));
  const reponse = await apiClient.get(url, { params: nettoye, responseType: "blob" });
  const lien = window.document.createElement("a");
  const adresse = window.URL.createObjectURL(new Blob([reponse.data]));
  lien.href = adresse;
  lien.download = nomFichier;
  lien.click();
  window.URL.revokeObjectURL(adresse);
}