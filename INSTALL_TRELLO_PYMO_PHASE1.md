# ESI-TICKETS — Trello PYMO — phase 1 (diagnostic)

## Périmètre

- Point d'entrée **Espace PYMO → Diagnostic Trello**, réservé au profil ADMIN.
- Les requêtes d'observation sont manuelles, protégées par le contrôle de rôle et le CSRF existants, sans stockage de données Trello ni écriture de ticket/stock. Ce diagnostic fonctionne même si `TRELLO_ENABLED=false` : cette variable restera le coupe-circuit de la future intégration opérationnelle.
- L'API est interrogée uniquement avec GET et les identifiants sont lus dans Render. Ni token ni contenu brut d'erreur n'est renvoyé au navigateur. Les cartes des colonnes « Manutentions : terminées », « Consignes générales » et de toute colonne inconnue ne sont jamais demandées. Seuls les noms des colonnes ouvertes sont lus pour établir les correspondances.
- Une erreur sur une colonne entraîne un diagnostic partiel. Une mauvaise identité de tableau bloque avant de lire les cartes. La lecture est limitée à 50 cartes affichées par colonne, avec le nombre réel de cartes lues et une mention si tronqué. Les échéances sont uniquement celles renseignées dans Trello et converties en heure de Paris ; les références USA/DIV/SPF repérées sont indicatives.
- Aucune migration Supabase. Aucun webhook. Aucune importation historique. Aucun fichier joint téléchargé. Aucun changement de statut dans Trello ou ESI.

## Installation/essai

Variables déjà préparées dans Render (ne pas les copier dans GitHub ni en captures d'écran) :
- `TRELLO_API_KEY`
- `TRELLO_API_TOKEN` (lié à un compte administrateur autorisé)
- `TRELLO_API_SECRET` (prévu pour le futur webhook, inutile au diagnostic)
- `TRELLO_BOARD_ID` (identifiant court ou ID complet du tableau existant PYMO)
- `TRELLO_ENABLED=false` (conserver désactivé)

Appliquer seulement les fichiers du patch à la dernière version de main après vérification des éventuels travaux d'audit utilisateur en parallèle. Déployer d'abord en environnement de test si disponible ; sinon, ce patch peut être déployé sur la production avec la fonctionnalité opérationnelle toujours désactivée. Le diagnostic ne s'exécute que sur action explicite d'un administrateur.

1. Ouvrir ESI-TICKETS avec le profil ADMIN.
2. Ouvrir Espace PYMO, puis Diagnostic Trello.
3. Vérifier la présence des variables Render, sans valeurs, puis cliquer « Tester la connexion et lire les demandes ».
4. Vérifier les noms des colonnes, l'exclusion de l'historique et des consignes, et les aperçus des demandes actives. En cas d'erreur, vérifier auprès de Render les variables et les autorisations; ne pas communiquer les secrets.
5. Confirmer les types métier et références réelles avant de développer la phase 2 (conversion de cartes, contrôle des données, idempotence, journal des traitements et remontée des statuts depuis ESI uniquement).

## Tests

`python -m unittest test_trello_pymo test_agent_pymo_scope test_pymo_reception test_pymo_constats test_pymo_reception_adapter` (avec les fichiers de test du dépôt).
Les tests de diagnostic utilisent uniquement des réponses simulées; la connexion avec les véritables secrets doit être validée sur Render par un administrateur.

## Base vérifiée

Les fichiers existants `agent_pymo.py` et `templates/agent_pymo.html` ont été comparés sur la tête GitHub `main` 6377caada029e08e2628c39f6b8b8add2acaa51c au moment de la livraison : leur contenu est identique à la base de départ utilisée pour ce patch. Si une nouvelle modification d'audit touche l'un de ces deux fichiers avant l'installation, fusionner uniquement les ajouts indiqués dans le fichier diff fourni, au lieu de remplacer l'ensemble du fichier.

48 tests unitaires (diagnostic et parcours PYMO existants) ont réussi localement. Le rendu Jinja du diagnostic a été contrôlé avec une carte contenant du HTML : le contenu est échappé. Le test d'intégration Flask complet n'a pas été effectué localement, Flask n'étant pas installé dans cet environnement; aucun appel au vrai tableau ni à la production n'a été exécuté.
