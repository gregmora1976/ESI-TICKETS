# Service qualité — pilote sans IA

## Mise en service (après validation de la branche)
1. Exécuter `qualite_litiges_install.sql` dans le SQL Editor Supabase. Migration additive, aucune modification des tickets existants.
2. Sur un environnement de test Render, vérifier `ESI_AUTH_ENABLED=1` et ajouter `ESI_LITIGES_IMPORT_TOKEN` : secret aléatoire dédié de 32 caractères minimum, jamais commité. Générer localement avec un gestionnaire de mots de passe. Ne pas partager dans le chat.
3. Déployer la branche pilote. Seul un compte ADMIN peut ouvrir /litiges depuis l'accueil. Les tables Supabase sont fermées aux rôles anon/authenticated et utilisées par le backend avec service_role.
4. Installer le collecteur V1.2 sur le PC Outlook classique. Il reste local au démarrage. Sélectionner la boîte personnelle professionnelle de test et la période. Dans « Configurer la transmission », saisir l'origine HTTPS exacte du serveur de test et le jeton dédié. Activer uniquement avec validation ESI.
5. Envoyer un mail fictif à soi-même, objet TR: LITIGE 123456, puis vérifier sa réception dans ESI TICKETS. Vérifier aussi un objet non conforme et les doublons en relançant la surveillance. Créer un litige, puis y rattacher un deuxième mail de test.
6. Arrêter/désactiver la transmission après le test. En cas de suspension côté serveur, retirer le jeton Render.

## Périmètre
- Un mail par identifiant technique stable ; deux transferts différents restent deux mails distincts.
- Qualification manuelle, regroupement des échanges, état ouvert/en cours/clôturé.
- Les suggestions dossier/article ne sont pas des rapprochements vérifiés ; catégorie choisie par l'administrateur.
- Seuls le texte, l'expéditeur et les métadonnées des pièces jointes sont transférés. Les binaires restent sur le PC. Pas de stockage OneDrive ni d'IA.
- Pas de rapprochement automatique, pas de réponse automatique ni de suppression de mail.
- Pas de politique de conservation/durée préconfigurée : à définir avec le service qualité et le SI avant production.
- Le collecteur est un script PowerShell pour Outlook classique, à faire approuver par le SI ; le PC doit rester connecté et le programme ouvert.
- Le jeton d'import est limité à la route POST d'import ; il n'ouvre pas les pages de consultation.
- La migration et le test Windows/Render/Supabase sont nécessaires avant la mise en production.

## Tests
`python -m unittest discover -s tests -p test_esi_litiges.py` (Flask installé).
