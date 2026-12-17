# ESI TICKETS — Agent PYMO : réception des avis d'arrivée

Correctif incrémental basé sur le patch Agent PYMO « constats-receptions » du 17/12.
Il conserve le parcours Constats précédemment ajouté et le design tablette.

## Installation
1. Le profil Agent PYMO et le précédent correctif Constats doivent être installés.
2. Copier les six fichiers applicatifs du ZIP à leur emplacement dans GitHub.
   Ne pas supprimer les autres fichiers. Les tests et ce document sont facultatifs sur Render.
3. Déployer Render. Aucun nouveau script SQL, aucune modification de app.py ou esi_auth.py.
   Si le précédent correctif Constats n'a pas encore été installé, appliquer aussi son SQL
   et ses fichiers pymo_constats.py / templates/constat_detail.html.

## Usage
- Accueil Agent PYMO > Réception : avis PYMO restant à réceptionner, triés par date.
  Les avis annulés ou entièrement reçus n'apparaissent pas dans cette liste.
- Cliquer sur un avis, indiquer uniquement les quantités reçues (0 par défaut), le projet,
  le nombre de parties éventuel et le lieu de stockage. Le nom de l'agent est prérempli.
- Préparer les Pre-packings : réutilisation des emballages existants, répartition ajustable
  des autres unités, choix du type (Softpack, Carton, Packing bois).
- Confirmer la réception pour lancer le circuit natif ESI : bon de réception, étiquettes,
  enregistrement de l'opération et actualisation des articles.
- Chaque avis est réceptionné séparément ; les réceptions partielles restent à traiter.
  Les avis entièrement réceptionnés quittent la liste principale ; historique/PDF permet
  de retrouver les documents générés. Les constats restent accessibles après réception.
- La création d'un nouvel avis d'arrivée reste disponible en bas de la liste.
- Préparations de 500 unités physiques maximum ; en cas de dossier ou composition
  incohérente, l'agent demande une vérification gestionnaire.

## Sécurité
- Pas d'ouverture des API gestionnaire génériques au rôle Agent PYMO.
- Vérification du client, des dossiers, des ESI rattachés, des quantités, des types et
  de la répartition des unités côté serveur ; CSRF existant.
- L'état de l'avis et la préparation sont relus avant validation. Ce contrôle n'ajoute
  pas de transaction distribuée au circuit natif : éviter les validations simultanées
  d'un même avis depuis le gestionnaire et l'agent.
- Vérification du bon enregistré et de la mise à jour des références de réception
  dans les articles ; si ces dernières sont incertaines, le bon n'est pas réémis.

## Recette
- Avec un compte Agent PYMO, ouvrir la liste, vérifier exclusion d'un avis non PYMO.
- Choisir un avis de trois unités, réceptionner une unité : deux doivent rester.
  Vérifier bon et étiquettes, puis le passage à « Réceptions à constater ».
- Contrôler une réception avec un Pre-packing existant et plusieurs dossiers ;
  le circuit doit réutiliser les existants, séparer les dossiers, refuser une
  répartition incohérente. Tester aussi les parties et un avis déjà réceptionné.
- Vérifier les accès aux autres actions ainsi que le bouton de création d'avis.
- Tests locaux : 19 nouveaux tests (fonctions et adaptateur simulé), 20 tests
  antérieurs, compilation Python, syntaxe JavaScript et rendu Jinja.
  Ni Supabase ni Render ni les PDF réels n'ont été testés en production.
