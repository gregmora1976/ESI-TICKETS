# ESI-TICKETS — Refonte des constats (capture + suivi + consultation)

Base : main 48e8c890a372a7eb4b964bcc602ea36d9cb063b3.
Aucun fichier des modules Trello, PYMO, Articles, Réception ou Devis n'est modifié.
Les pages Constats accessibles depuis ces modules utilisent naturellement la
nouvelle présentation du module.

## Parcours opérateur
- En-tête compact, identification du constat et rappel de l'élément dans le bandeau.
- Caméra en plein écran sur mobile/tablette, validation ou reprise de chaque photo,
  puis nouvelle prise sans fermer la caméra. Import et appareil natif en secours.
- Aperçu local immédiat avec statut individuel d'envoi. Les erreurs peuvent être
  réessayées tant que la page reste ouverte. Les fichiers d'envoi non abouti ne
  sont pas conservés après fermeture/actualisation de la page ; avertissement du navigateur.
- Galerie par type, sélection tactile des images, agrandissement dans le même écran,
  commandes fixes de classement et correction par lot.
- Une anomalie déjà annotée ne peut pas être reclassée dans un autre type avant
  suppression explicite de ses annotations. Les annotations restent possibles uniquement
  pour les anomalies, y compris selon les droits existants sur les constats terminés.
- Les photos ratées peuvent être écartées et restaurées jusqu'à la validation.
  Les originaux ne sont jamais détruits. Les photos écartées sont exclues de la galerie
  finale, des compteurs et des PDF, et inaccessibles via la consultation client.
- Validation bloquée tant qu'il reste des photos non classées ou des envois échoués.

## Consultation et historique
- Recherche et filtres Tous / En cours / Terminés sur les 200 constats récents
  accessibles selon les droits actuels (limite existante conservée).
- Constat terminé : identification, synthèse, observations, galerie regroupée par
  catégorie, visionneuse (photo annotée / originale et zoom) et PDF complet.
  Le PDF de la catégorie filtrée est une action distincte.
- Présentation de consultation harmonisée également dans l'espace client de test.
  Aucun changement des contrôles d'accès, du périmètre client ou des comptes.

## Données et déploiement
Aucune migration prévue selon le SQL d'installation d'origine :
`categorie` est text not null, sans CHECK. Les photos écartées sont marquées
`Écartée : <ancien type>` afin de conserver leur type initial et de permettre
la restauration. Ne pas supprimer leurs fichiers dans le bucket.
Le dépôt principal et Render ne doivent être mis à jour qu'après validation du
correctif. La base Supabase réelle et la caméra physique devront être contrôlées
sur un constat de test. L'ancien code ne filtre pas les photos écartées : en cas
de retour à une version antérieure, celles-ci pourraient réapparaître dans le
constat et dans le PDF. Restaurer les photos écartées avant retour arrière ou
mettre en place un correctif de compatibilité qui conserve le filtrage.

## Tests
- `node test_constats_capture.js` : caméra et API simulées, série, envoi échoué,
  classement, reclassement, retrait/restauration, consultation et PDF complet.
- `python -m unittest test_constats_capture` : tests Flask, nécessite les
  dépendances du projet. Les fonctions serveur ont été testées ici avec
  façade Flask, base et stockage simulés (Flask réel absent de l'environnement).
- Rendu Jinja des états vide, actif, terminé, historique et portail ; syntaxe
  Python et JavaScript : vérifiés.
- Essai réel conseillé sur iPhone/Android/tablette, particulièrement appareil
  photo, import, connexion lente, annotations, historique et PDF.
