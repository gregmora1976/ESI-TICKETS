# Audit utilisateur — phase 1 : navigation et session

Branche de validation, basée sur `3e15b068` (17 décembre 2026). Aucun changement de schéma Supabase, de logique métier ou d'intégration Trello.

## Changements
- Barre commune sur les écrans métier internes : accueil du profil, retour contextuel, profil connecté, déconnexion.
- Conservation des filtres dans l'onglet et la session en cours : demandeur, gestionnaire, base articles, plannings réception. Aucun brouillon, fichier ou jeton stocké dans ce mécanisme.
- Ouverture des principaux raccourcis internes dans le même onglet ; PDF et parcours QR spécifiques conservés.
- Fermeture des fiches et nettoyage du paramètre de sélection ; confirmation avant abandon d'une édition.
- Signalement d'une session expirée (401), sans nouvelle soumission automatique.
- Accueil propre aux profils terrain ; accès à la propre identité pour l'opérateur. Les droits métier restent applicables côté serveur.

## Vérification hors production
- `node test_esi_shell.js` : 9 contrôles OK.
- `python -m unittest -q test_esi_navigation` : 7 OK ; 3 tests Flask à exécuter dans l'environnement applicatif (Flask absent lors du test local).
- 54 rendus Jinja et 114 scripts JavaScript contrôlés sans erreur de syntaxe.

## Recette avant fusion
1. Se connecter successivement en Demandeur, Gestionnaire, Admin, Opérateur, Caisserie et Agent PYMO : accueil, retour et déconnexion.
2. Rechercher un ticket/article, ouvrir un détail et revenir ; contrôler filtre, tri et position ; fermer le détail puis actualiser.
3. Commencer une édition, changer de page/ticket et vérifier la confirmation ; enregistrer puis quitter sans confirmation inutile.
4. Tester liens QR (authentifiés et publics), accès client, scanner iPhone, PDF et impression ; vérifier qu'aucune donnée ne s'affiche après déconnexion.
5. Simuler l'expiration de session, contrôler le message de reconnexion et l'absence de duplication d'action.
6. Contrôler le bandeau et les modales sur PC, tablette et smartphone, notamment la base articles avec en-têtes fixes.

**Limites** : aucune recette graphique dans un navigateur connecté ni avec Supabase réel n'a été effectuée. Ne pas fusionner avant validation sur une instance de test.
