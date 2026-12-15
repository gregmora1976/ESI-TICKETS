# ESI-TICKETS — Intégration ESI-CAISSERIE (phase 1)

## Mise à jour

Cette archive est un patch pour `ESI-TICKETS-main (9).zip`. Copier son contenu à la racine du dépôt ESI-TICKETS en conservant exactement les chemins et en remplaçant les trois fichiers existants. Aucun fichier à supprimer. Ne pas remplacer le dépôt par cette archive seule.

Fichiers existants modifiés : `app.py`, `esi_auth.py`, `templates/gestionnaire.html`.
Nouveaux : `esi_caisserie/`, `templates/caisserie_module/`, `static/esi_caisserie/`, ce guide.

## Render — avant le déploiement

Dans le service Render **ESI-TICKETS**, rubrique Environment, ajouter deux variables en recopiant les valeurs du service Render **ESI-CAISSERIE** actuel :

| Variable du service CAISSERIE existant | Nouvelle variable sur ESI-TICKETS |
| --- | --- |
| `SUPABASE_URL` | `ESI_CAISSERIE_SUPABASE_URL` |
| `SUPABASE_SERVICE_KEY` | `ESI_CAISSERIE_SUPABASE_SERVICE_KEY` |

Ne modifier ni `SUPABASE_URL`, ni `SUPABASE_SERVICE_KEY`, ni les variables ESI-DEVIS déjà présentes sur ESI-TICKETS. Ne pas publier les valeurs des clés sur GitHub.

Pour limiter le risque, privilégier un environnement de test / une branche de prévisualisation. Ne pas arrêter le service ESI-CAISSERIE existant avant validation. Les données de fabrication restent dans sa base d'origine pour cette première phase, sans migration ni modification du schéma. Les quatre tables existantes sont `caisses`, `caisse_types`, `caisse_type_lignes`, `caisserie_settings`. Vérifier leurs permissions et leur accessibilité par la clé serveur. Aucun SQL à exécuter pour cette version si la base CAISSERIE existante fonctionne.

## Fonctionnement

Le bouton CAISSERIE existant ouvre `/caisserie` (atelier). Les pages d'origine Devis, Caisserie, Planning, Modèles et Superviseur sont conservées sous des URL dédiées. L'onglet Demandes utilise l'écran de traitement des tickets DÉCO existant, déplacé sous `/caisserie/demandes`, pour ne pas perdre l'attribution des références, les échanges et pièces jointes. Le formulaire de création Emballage indépendant et la création directe depuis un devis sont retirés pour éviter les doubles saisies. Les rôles ADMIN et CAISSERIE ont accès au module ; les autres profils restent exclus.

Créer un ticket CAISSE DÉCO depuis le portail. Dans CAISSERIE > Demandes, attribuer puis enregistrer le numéro Packing (N° dossier + N° caisse) et vérifier les dimensions intérieures. Choisir le modèle de fabrication et cliquer sur Transférer en fabrication. Le transfert est explicite et idempotent : il crée au plus une ligne liée à l'identifiant du ticket, en reprenant le dossier, numéro, client/prêteur, chargé de projet, dimensions, dates et observations. Les coûts estimatifs sont calculés à partir des modèles et tarifs CAISSERIE, sans modifier le prix du ticket. Les caisses MUSÉE ne sont pas transférables. Le transfert refuse un dossier/numéro déjà présent dans l'ancienne base pour ne pas créer un doublon historique.

Le ticket DEM-311 n'est pas migré automatiquement : aucune donnée de production n'a été supprimée. Le ticket de test reste à supprimer via les fonctions admin habituelles si nécessaire.

## Tests à faire avant mise en production

1. Vérifier la connexion ADMIN et CAISSERIE et l'accès refusé aux autres profils.
2. Ouvrir les cinq pages du module et vérifier les modèles et les tarifs existants.
3. Créer un nouveau ticket DÉCO de test, enregistrer son numéro, choisir un modèle et le transférer. Vérifier la ligne, les dimensions intérieures, le débit et les tarifs. Répéter le transfert pour confirmer l'absence de doublon.
4. Tester les temps scieur/barreur, la date prévue, les statuts atelier, le planning et l'export CSV.
5. Vérifier qu'une demande MUSÉE et le circuit Packing habituel fonctionnent sans changement.

Vérifications effectuées localement : compilation Python, analyse syntaxique JavaScript et Jinja, rendu Jinja des cinq écrans, contrôle de non-collision des routes, tests unitaires avec base et contexte Flask simulés (rôles, rejet MUSÉE, référence obligatoire, dimensions, dates, transfert, doublons, tarifs, débit, édition atelier). Flask n'étant pas installé dans l'environnement de travail et les bases réelles n'étant pas utilisées, le démarrage complet du serveur, les tests navigateur et la communication réelle avec Supabase restent à valider.

## Limites de cette phase

Les statuts et dates de production de l'atelier ne sont pas encore synchronisés automatiquement avec le ticket source. La clôture, la notification au chargé de projet et la disponibilité logistique restent dans le circuit ESI-TICKETS existant. Les modifications de la demande après transfert ne sont pas répercutées automatiquement dans l'atelier. La fusion physique des bases, la synchronisation bidirectionnelle et l'évolution ergonomique sont des étapes ultérieures. Aucun changement de données ou de configuration n'a été effectué sur GitHub, Render ou Supabase.
