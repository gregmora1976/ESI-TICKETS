# ESI CONSTATS — Annotations sur les photos d’anomalies

Patch de fichiers à remplacer/ajouter, basé sur ESI-TICKETS-main (3)(6).zip.
Conserver tous les autres fichiers et réglages du dépôt.

## Installation
1. Sauvegarder la base ESI TICKETS, puis exécuter `constats_annotations.sql` dans le SQL Editor Supabase (ou DBeaver) de cette base.
2. Copier le reste des fichiers du ZIP dans GitHub en respectant les dossiers `esi_constats/`, `templates/` et `static/`.
3. Déployer sur Render (Pillow >= 10.1 requis ; la version actuelle non épinglée de requirements.txt le permet). Aucun nouveau bucket ni variable d’environnement.
4. Tester sur un constat de test avant utilisation en production.

## Fonctionnement
- Le bouton Annoter apparaît exclusivement sur les photos de catégorie **Anomalies**, immédiatement après l'import ou la capture.
- Flèche, cercle/ellipse, rectangle, dessin, texte ou repère numérique. Sélection, déplacement, changement de couleur/épaisseur, édition de texte, suppression, annuler/rétablir, zoom et déplacement de la vue.
- Enregistrer conserve les repères vectoriels en base ; les photos originales (et leurs empreintes SHA256) ne sont jamais réécrites.
- Galerie, aperçu annoté et PDF présentent les repères. L'original reste accessible. L'espace client interne permet seulement de consulter les deux versions.
- Les droits existants sont conservés ; l'annotation est modifiable par le propriétaire du constat ou un gestionnaire/admin, même si le constat est terminé (confirmation explicite). Les prochains PDF reflètent la dernière version, les PDF déjà téléchargés ne changent pas.
- La date, l'identifiant du dernier éditeur et une version sont enregistrés pour chaque modification ; ce n'est pas un historique exhaustif des versions.

## Tests à faire sur le serveur
- Importer une photo d'état général et une photo d'anomalie : seul le second élément offre Annoter.
- Annoter, enregistrer, recharger, modifier, annuler/rétablir puis effacer et enregistrer.
- Vérifier le PDF, l'espace client et le lien de téléchargement de l'original.
- Tester sur iPhone/Android et ordinateur, ainsi que l'accès depuis un compte non propriétaire.
- Vérifier que les photos des anciens constats se chargent toujours.
