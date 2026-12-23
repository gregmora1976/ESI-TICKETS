# ESI TICKETS — reprise des constats historiques et corbeille

## Installation (avant déploiement)
1. Faire une sauvegarde de la base ESI TICKETS Supabase.
2. Exécuter **constats_historique_corbeille.sql** dans DBeaver, sur cette base uniquement. Transaction additive ; l’index d’unicité des constats de réception PYMO est adapté à la corbeille. Aucune ligne ni photo n'est supprimée.
3. Vérifier la notification de rechargement du schéma PostgREST et l’existence des nouvelles colonnes. Déployer la branche avec le code correspondant. **Ne pas fusionner/déployer avant la migration** : les recherches utilisent les colonnes ajoutées.
4. Aucune nouvelle variable d'environnement. Les mêmes clés service côté serveur et le bucket privé existant sont utilisés. Vérifier les limites de requêtes et le timeout Gunicorn sur Render (prévoir 120 secondes si nécessaire pour les gros PDF).

## Import
- Administrateur et Gestionnaire : Gestion des constats > Importer des constats.
- PDF multiples ou ZIP classiques (sans chiffrement ni ZIP64, maximum 2 000 entrées par archive). Le ZIP est lu localement dans le navigateur, fichier par fichier, avec vérification CRC. Chrome/Edge récent recommandé. Les limites sont 80 Mio et 250 pages par PDF, 300 images et 48 Mio d'images extraites.
- Chaque document est analysé individuellement. Les champs usuels des anciens modèles sont lus (titre, opérateur, date, lieu, client, inventaire et référence). Une proposition de rapprochement s'appuie sur le N° ESI, la référence et/ou le numéro d'inventaire ; elle n'est jamais publiée sans action de l'utilisateur. En cas d'ambiguïté, choisir le client/dossier et l'Article ou Pre-packing.
- Les images visibles sont rendues à partir des zones photographiques du PDF, avec les marques graphiques visibles dans ces zones ; elles sont limitées à 1 800 px et converties en JPEG. Les petites images décoratives sont ignorées. Les catégories non identifiables sont « Autre » et peuvent être ajustées avant validation. Les scans sans texte nécessitent une saisie manuelle ; pas d'OCR automatique dans cette version. Si nécessaire, examiner le PDF local pour contrôler les textes/annotations hors des zones photographiques.
- Le PDF d'origine n’est pas écrit dans Supabase/Storage. Seuls les champs, l'empreinte SHA-256, le manifeste de photos et les JPEG/miniatures/versions PDF optimisées sont conservés. Le PDF généré par ESI est une reconstitution, pas une copie fidèle octet pour octet. **Ne pas effacer les archives locales.**
- Le document n’est visible dans les listes, l'historique Article, l'espace client et les réceptions qu'après confirmation de toutes les photos. Réimporter le même fichier pour reprendre un lot interrompu : les photos déjà stockées sont ignorées. Le même SHA est refusé pour un constat déjà terminé ou dans la corbeille. Un constat préexistant sur le même élément à la même date produit une alerte de doublon possible, à confirmer manuellement.
- Les imports incomplets sont indiqués sur la page d'import. Ils restent invisibles côté client, et un administrateur peut les placer dans la corbeille. La liste de gestion est paginée (100 éléments/page) et la recherche par bouton/Entrée porte sur tout l'historique.

## Corbeille
- Seul ADMIN peut supprimer ou restaurer, avec vérification serveur de la session/du profil et CSRF. Aucun DELETE des rapports ou des fichiers ; une date et l'identifiant de l'administrateur marquent la suppression.
- La corbeille conserve photos, rattachements, statut, dates et observations. Les URL directes, exports, photos et historiques ne sont plus accessibles après suppression. Une restauration rétablit les droits d'accès d'origine.
- Si un constat actif a été créé entre-temps pour la même réception et le même élément, l'index refuse une restauration conflictuelle (HTTP 409) : un administrateur doit résoudre le conflit.
- Aucune purge définitive n'est prévue.

## Recette
1. Exécuter `python -m unittest -v test_constats_historical test_constats_capture test_pymo_constats` et `node --test test_constats_historical_zip.js test_constats_capture.js`.
2. Sur un environnement de recette ou un dossier de test, importer deux PDF (dont un dans un ZIP). Contrôler date, client, rattachement, images, annotations visibles et PDF régénéré. Interrompre un upload après une photo ; recharger et resélectionner le même PDF. Vérifier le refus du doublon.
3. En ADMIN, placer un constat terminé puis un brouillon en corbeille ; vérifier l'absence dans Base Articles, Agent PYMO, espaces clients et les URL directes. Tenter les mêmes opérations en GESTIONNAIRE/DEMANDEUR/OPERATEUR/AGENT_PYMO et CLIENT_PYMO. Restaurer et contrôler les photos et liens.
4. Contrôler avec la base réelle l'unicité sur les réceptions (restauration conflictuelle) et le comportement des imports en charge. La migration et la recette Render/Supabase réelles ne sont pas exécutées depuis cette branche.
