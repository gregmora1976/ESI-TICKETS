# ESI-TICKETS — Capture des constats en série

Correctif ciblé sur le commit main d518d4813332e3f8ab38c8977568296fc4887abd.
Aucun fichier PYMO ou Trello n'est modifié.

## Installation
Remplacer les fichiers présents et ajouter les nouveaux fichiers en respectant
les chemins dans le ZIP. Déployer sur Render après intégration dans GitHub.
Les tests sont facultatifs pour le démarrage du serveur.

Le SQL d'installation original (constats_install.sql, 15/12/2026) déclare
esi_constat_photos.categorie comme text not null, sans CHECK ; le nouveau
libellé « À classer » ne demande donc pas de migration selon ce schéma.
La connexion directe à la base ESI TICKETS était indisponible pendant le
développement. Vérifier la première capture sur un constat de test avant
utilisation opérationnelle. Ne pas modifier les droits d'accès ni le bucket.

## Parcours
1. Ouvrir la caméra depuis « État à photographier ».
2. Prendre une photo, la reprendre si nécessaire ou la valider.
3. Après validation, la vidéo reste active et permet la capture suivante.
   L'enregistrement de la photo originale s'effectue en arrière-plan.
4. Appuyer sur « Fin de la prise de photos ».
5. Sélectionner une ou plusieurs photos à classer et choisir leur type.
   « Objet / État général » utilise la catégorie existante « État général ».
6. Annoter uniquement les photos classées en « Anomalies ».
7. Terminer lorsque toutes les photos sont enregistrées et classées.

Une catégorie déjà attribuée ne peut pas être changée dans ce correctif.
Les fichiers natifs ou importés suivent le même classement différé.
La capture native de secours reste limitée au fonctionnement de l'application
photo du téléphone : la série continue se fait avec la caméra intégrée.
Une photo validée et reçue par le serveur est récupérable après rechargement.
Les envois échoués sont conservés dans la mémoire de cette page pour réessai :
ne pas quitter/recharger tant qu'un envoi n'a pas réussi.

## Vérifications
- Syntaxe Python et JavaScript, rendu Jinja des états vide, à reprendre,
  terminé : OK.
- Tests locaux du comportement des fonctions avec stockage et base simulés
  : OK. Tests du JavaScript avec interface/caméra et API simulées : OK.
- Test Flask complet (test_constats_capture.py) à exécuter avec les
  dépendances du projet : python -m unittest test_constats_capture.
- Test navigateur sur tablette/iPhone/Android et base Supabase réelle
  non exécuté dans cet environnement. Vérifier la caméra, l'envoi simultané,
  le retour au constat, les annotations et le PDF avant la mise en service.
