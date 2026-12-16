# ESI TICKETS — Agent PYMO (V1)

Patch basé sur **ESI-TICKETS-main (6)(4).zip** (commit 9253ecdb3c1aa2555a1af52cc221fb1c20093680).
L'archive contient uniquement les fichiers ajoutés/modifiés, à placer à la racine du dépôt en conservant les chemins.

## Installation

1. Sauvegarder la base et la version actuelle du dépôt.
2. Exécuter `agent_pymo_install.sql` dans le SQL Editor de la base Supabase ESI TICKETS (pas dans ESI DEVIS). Il autorise le profil `AGENT_PYMO` sans modifier les profils existants et crée la table de suivi des actions PYMO.
3. Copier les fichiers du patch dans le dépôt GitHub puis lancer le déploiement Render.
4. Dans Administration > Outils d'administration, ouvrir **ESPACE AGENT PYMO** pour tester la page en tant qu'administrateur.
5. Dans Administration > Créer un utilisateur (ou Gérer les utilisateurs), attribuer le profil **AGENT PYMO** à un compte de test. Vérifier la connexion : elle ouvre directement `/agent-pymo`.
6. Ne pas modifier le profil OPERATEUR : il conserve ses routes de scan.

## Fonctionnement

- Les avis d'arrivée et les demandes d'enlèvement PYMO sont lus depuis les tickets existants, triés par date prévue ; les retards, les avis du jour et ceux sans date sont signalés. Les avis annulés ou intégralement réceptionnés ne sont pas proposés parmi les mouvements en attente. Un clic affiche leur détail. Le PDF natif d'avis d'arrivée est accessible.
- Réception : création d'un avis d'arrivée natif, avec de nouvelles lignes ou rattachement d'articles existants, dans un seul dossier PYMO.
- Bon de sortie : création d'un ticket natif de sortie à partir d'éléments du dossier. La validation physique reste au gestionnaire.
- Constat : outil de constat existant, client PYMO prérenseigné et imposé côté serveur ; les constats de l'agent sont accessibles avec leurs droits habituels.
- Emballage/déballage et colisage : création d'une action planifiée associée à des N° ESI, puis statut À faire > En cours > Terminé. Ces actions NE modifient PAS le stock ni les liaisons articles/packings. La mise en caisse physique continue à utiliser le circuit ESI existant.
- Base articles : consultation en lecture seule et recherche paginée. Les prix et les écrans de gestion généraux ne sont pas exposés.
- Les dossiers existants au client ambigu, manquant ou mixte sont refusés pour les créations sensibles ; un gestionnaire doit les contrôler. Les nouveaux avis sans article existant peuvent porter un nouveau dossier.
- Exclusivement sous ESI_AUTH_ENABLED=1, session requise ; l'admin peut également accéder à l'espace.

## Contrôles effectués hors production

- Compilation Python des modules modifiés.
- Tests unitaires de filtrage strict, dates et états du planning : `python -m unittest -v test_agent_pymo_scope`.
- Vérification syntaxique du JavaScript.
- Aucun déploiement ni requête sur la base de production ; la migration n'a pas été exécutée.

## Recette sur Render (sur compte de test avant diffusion)

- Se connecter en AGENT PYMO et vérifier que `/gestionnaire`, `/articles`, `/api/tickets`, `/api/articles`, les prix et les rapports d'administration sont refusés.
- Créer un avis d'arrivée PYMO, en vérifier la présence dans le planning dépôt et dans l'espace. Essayer de renseigner un dossier d'un autre client : l'écriture doit être refusée.
- Créer un bon de sortie PYMO sur un article en stock, vérifier son apparition dans le circuit existant. Ne pas valider physiquement de données réelles pendant le test.
- Ouvrir un constat PYMO ; contrôler le client verrouillé, puis vérifier que les constats d'un autre propriétaire/client ne sont pas accessibles.
- Planifier une intervention puis la prendre en charge et la terminer. Vérifier que le stock et les liens physiques n'ont pas changé.
- Tester la base Articles, l'affichage tablette/smartphone et la stabilité du profil OPERATEUR.
