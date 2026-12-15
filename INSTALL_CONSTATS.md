# ESI CONSTATS - premiere version interne
Base : ESI-TICKETS-main (3).zip (commit 13b25321).
1. Sauvegarder la base puis executer constats_install.sql dans DBeaver, sur la base Supabase ESI TICKETS (pas DEVIS ou CAISSERIE).
2. Copier les fichiers du ZIP dans le depot GitHub en respectant les chemins. Aucun fichier a supprimer. Deployer sur Render.
3. Demandeur > OUTILS > CONSTATS. Operateur > CONSTATS en bas de la page scan.
4. Tester avec un dossier fictif : creation, photos JPEG, changement de categorie, galerie, original, filtre, PDF, validation. Tester aussi un autre compte demandeur (acces interdit au constat du premier). Gestionnaire/admin voient les constats internes.

Stockage prive dedie; originaux importes conserves octet pour octet, empreinte SHA256, miniatures 400px, PDF 1000px JPEG qualite 60. Camera navigateur : resolution fournie par le navigateur, pas necessairement la resolution native du capteur; utiliser la capture native pour une meilleure resolution. Formats JPEG/PNG/WebP; HEIC non gere directement. Pas de nouvelle variable Render.

Limites V1 : connexion necessaire; aucun acces client externe, aucune publication, pas de personnalisation de categories, annotations, rattachement automatique au dossier ou synchronisation hors ligne. Liste limitee aux 200 derniers constats accessibles. Les fichiers d'un envoi partiellement echoue peuvent rester dans le bucket; ne pas supprimer manuellement sans verification. PDF genere a la demande; tester le temps d'export sur les gros constats et la configuration timeout Gunicorn. Tests reels Supabase et mobiles non effectues ici. Ne pas exposer le bucket publiquement. Les comptes OPERATEUR partages voient les constats de leur compte commun.
