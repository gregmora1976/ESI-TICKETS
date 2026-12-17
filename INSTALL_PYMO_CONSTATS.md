# ESI TICKETS — Agent PYMO : constats depuis une réception

Base : dernier patch Agent PYMO pour tablettes du 16/12, déjà installé (V1 + correctif détail).
Ce complément ne modifie ni app.py, ni esi_auth.py, ni les écrans de gestion des réceptions.

## Installation
1. Sauvegarder la base ESI TICKETS et le dépôt.
2. DBeaver, connexion ESI TICKETS (Supabase) : exécuter agent_pymo_constats_install.sql.
   Cette installation ajoute deux colonnes facultatives aux constats et un index unique.
   Vérifier que les commandes sont passées sans erreur. Aucune ligne historique n'est réécrite.
3. Copier les fichiers Python, HTML et CSS du ZIP vers leurs chemins respectifs dans GitHub.
   Le fichier de test et ce document sont facultatifs pour Render.
4. Redéployer Render. Aucune nouvelle variable d'environnement.

## Fonctionnement
- Agent PYMO > Constat d'état : liste des réceptions effectives (RAR et BLR), pas des avis prévus ou annulés.
- Les réceptions partielles ne présentent que les numéros ESI effectivement reçus.
- Une réception contenant un seul élément à constater ouvre directement le formulaire.
  Si plusieurs éléments ont été réceptionnés, choisir celui à constater.
- Le formulaire reprend le client, le dossier de l'élément, son N° ESI, sa référence et sa désignation,
  le projet, le lieu et l'opérateur. Le titre et le lieu sont modifiables ; le rattachement est verrouillé.
- Commencer le constat ouvre l'écran existant, avec caméra, photos, anomalies, annotations et PDF.
- L'association ticket + bon + ESI est persistée. L'index empêche deux créations simultanées
  pour un même rattachement avec ce circuit. Les anciens constats sans lien sont rapprochés
  du même ESI (ou de ses membres enregistrés) et du même dossier, à la dernière réception
  antérieure à la création du constat. Une date ambiguë n'est pas attribuée arbitrairement.
- Les constats en cours sont indiqués ; le propriétaire ou un administrateur peut les reprendre.
  Une réception disparaît de la liste quand tous ses éléments sont couverts par un constat terminé.
- Les éléments indisponibles (hors stock, nouvel avis de réception, dossier modifié, non retrouvés)
  restent signalés à vérifier. Pas de création sur ces éléments.
- Les anciennes réceptions sans identifiants ESI enregistrés ou sans date exploitable ne sont pas
  intégrées automatiquement. Les constats libres et historiques restent disponibles via le lien dédié.
- Un constat par Article/élément réceptionné ; un constat sur Pre-packing existant peut couvrir
  ses articles membres enregistrés. Cette évolution ne propose pas de création d'un constat collectif
  pour toute une réception multi-articles.

## Recette
- Avec un compte Agent PYMO, choisir une réception à un seul élément ; contrôler le préremplissage.
- Avec une réception à deux éléments, créer et valider le constat du premier ; vérifier le compteur,
  puis effectuer le second ; vérifier la disparition de la réception.
- Réception partielle : seuls les éléments reçus sont proposés, pas ceux attendus.
- Reprendre un constat en cours, tester un compte distinct (pas d'accès à un brouillon tiers).
- Réception annulée et client non PYMO : ne doivent pas apparaître.
- Vérifier l'accès aux anciens constats et l'écran photos/annotations existant.
- Tests locaux : python -m unittest -v test_pymo_constats (11 cas).
  Syntaxe Python et JavaScript vérifiées, gabarits Jinja rendus avec données fictives.
  Pas de test sur la base de production, pas de déploiement effectué.
