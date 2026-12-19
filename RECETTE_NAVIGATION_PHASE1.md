# Recette complémentaire — navigation phase 1

Aucun accès aux comptes, données clients, Supabase ou Render de production.

## Correctifs suite à la recette
- Les requêtes API PYMO et Devis renvoient le statut 401 attendu en cas de perte de session au lieu d'une page HTML de connexion. La barre signale aussi les redirections vers la connexion des appels AJAX historiques.
- Un retour arrière depuis l'historique du navigateur après déconnexion demande une nouvelle page au serveur ; l'instantané mis en cache est masqué entre-temps. Ce mécanisme concerne les pages avec barre commune.
- Une réponse article tardive ne peut pas écraser la fiche suivante ou une fiche fermée. L'édition de la fiche article est protégée contre un abandon involontaire, y compris pendant l'enregistrement.
- Une actualisation Gestionnaire déjà lancée ne réécrit pas le formulaire si l'utilisateur passe en édition pendant la requête.
- L'expiration de session et la durée de connexion historique (10 heures) ne sont pas modifiées. La fermeture d'un onglet n'est pas assimilée à une déconnexion, car le navigateur ne garantit pas l'envoi d'une requête à la fermeture.

## Résultats locaux
- 11 tests Python réussis (3 tests d'intégration Flask non exécutés localement).
- 19 contrôles de navigation JS et 12 contrôles d'abandon/concurrence : réussis.
- 18 rendus de gabarits Jinja, 36 scripts contrôlés : réussis ; les six profils sont couverts par des identités fictives.

## Recette reproductible
```
python -m pip install Flask playwright
python -m playwright install chromium
python -m unittest -v test_esi_navigation
node test_esi_shell.js
node test_navigation_races.js
python test_navigation_browser.py
```
Le dernier script utilise Chromium et intercepte toutes les requêtes. Il ne contacte jamais Supabase ou ESI en production. Il contrôle la navigation dans les gabarits réels aux tailles PC, tablette et smartphone ; il relève les débordements horizontaux sans les assimiler automatiquement à une anomalie (tableaux larges notamment).

**La validation finale reste conditionnée à la recette sur une instance Render de test et aux comptes réels de chaque profil.**
