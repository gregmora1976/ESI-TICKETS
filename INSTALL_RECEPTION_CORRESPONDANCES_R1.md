# ESI-TICKETS — Contrôle des correspondances Articles R1

Base de travail : branche main, commit ad3a562 (Réception commune ESI — phases 2 et 3).
Livraison : fichiers nouveaux et modifiés seulement. Aucun changement de données, aucun SQL, aucune publication.

## Installation

1. Sauvegarder la version en service et créer une branche de test.
2. Extraire cette archive à la racine du dépôt, en conservant exactement l'arborescence.
3. Vérifier les modifications et exécuter les tests ci-dessous. Déployer la branche sur un environnement de recette Render.
4. Après recette, intégrer les fichiers et redéployer normalement. Si main a évolué depuis ad3a562, fusionner les changements plutôt que remplacer les fichiers à l'aveugle.

Fichiers applicatifs :
- app.py
- agent_pymo.py
- reception_avis_common.py
- article_duplicate_detection.py (nouveau)
- static/agent-pymo-reception.js
- static/reception-avis-commun.js
- static/reception-correspondances.js (nouveau)
- static/reception-correspondances.css (nouveau)
- templates/agent_pymo.html
- templates/agent_pymo_reception.html
- templates/reception_avis_commun.html

Tests : test_article_duplicate_detection.py (nouveau) et test_pymo_reception_adapter.py (fixtures de tests anciennes adaptées).

## Comportement

- À l'avis d'arrivée : recherche des références saisies dans les références article, œuvre, inventaire et N° ESI du client ; affichage du dossier, projet, désignation, statut et lieu. L'utilisateur peut utiliser l'article existant (quantité 1 par ESI), même dans un dossier différent du même client, ou confirmer que les objets sont distincts.
- À la réception physique : recherche sur les références, inventaire, artiste + titre, artiste + dimensions complètes article ou œuvre. Les identifiants déjà prévus dans le même avis et leurs parties sont exclus des rapprochements pour éviter des alertes dues à la quantité. L'ESI affecté à la réception est lui-même contrôlé : un statut autre que Créé/Attendu/Prévu/À recevoir/Sorti déclenche une alerte.
- Les champs vides ou génériques ne déclenchent pas de rapprochement. Les catégories PACKING et PRE-PACKING, les articles annulés et les autres clients sont exclus.
- Vérification serveur à chaque validation : si les candidats, leurs statuts ou les valeurs changent, l'utilisateur doit vérifier de nouveau. La recherche est paginée. Les routes communes restent soumises aux rôles et au contrôle CSRF existants.
- Les anciens points d'entrée de création/réception d'avis renvoient une erreur 409 et invitent à employer le formulaire commun. Les autres types de tickets restent inchangés.

## Limite importante (R1)

Le moteur ESI-TICKETS attribue un N° ESI au moment de créer un avis. Lorsqu'une correspondance avec un autre N° ESI est découverte après cette attribution, cette version ne fusionne ni ne réaffecte automatiquement les fiches à la réception physique. Si c'est réellement la même marchandise, l'agent doit interrompre la validation et faire vérifier/corriger l'avis par le gestionnaire. Cela évite de supprimer un ESI, des constats, des rattachements ou un historique. Une réaffectation sûre exige un développement complémentaire, avec vérification des relations et garantie transactionnelle des écritures.

Le contrôle est une aide à la décision, pas une contrainte unique globale Supabase. Des références peuvent légitimement être partagées. Il ne couvre pas encore les imports Excel, la création manuelle d'articles ou les autres modules. Sur de grandes bases, mesurer la latence des lectures paginées avant généralisation.

## Tests

Exécuter :
```bash
python -m unittest test_article_duplicate_detection test_pymo_reception test_pymo_reception_adapter test_agent_pymo_scope -q
python -m py_compile app.py agent_pymo.py reception_avis_common.py article_duplicate_detection.py
node --check static/reception-correspondances.js
node --check static/reception-avis-commun.js
node --check static/agent-pymo-reception.js
```

Résultat local : 40 tests réussis, y compris les routes HTTP simulées (clients, CSRF, rôles, confirmation, conservation du N° ESI). Syntaxes Python et JavaScript vérifiées. Le test navigation préexistant test_home échoue indépendamment de ce correctif (attend /demandeur, réalité /accueil).

## Recette sur Render (base de test uniquement)

- Créer un avis pour un client donné, saisir une référence déjà présente dans un autre dossier de ce client. Vérifier l'alerte et choisir l'article existant ; contrôler que son N° ESI est conservé.
- Saisir une référence identique appartenant uniquement à un autre client : aucune information de l'autre client ne doit apparaître.
- Saisir / ou une référence vide : aucune alerte de doublon.
- Préparer la réception d'un avis puis renseigner un N° inventaire ou une référence œuvre correspondant à un autre ESI du client. Vérifier que la fiche affiche les candidats, avec statut et dossier.
- Vérifier le retour d'un ESI sorti, et l'alerte si l'ESI est déjà réceptionné/en stock.
- Fermer l'alerte ou annuler la confirmation : aucun bon ne doit être créé. Si les marchandises sont réellement distinctes, confirmer puis vérifier bon, étiquettes, photos, Pre-packings et historique.
- Tester réception partielle, plusieurs parties et plusieurs dossiers, puis vérifier les performances avec la volumétrie réelle.
- Ne pas tester sur des dossiers de production sans accord et sauvegarde.
