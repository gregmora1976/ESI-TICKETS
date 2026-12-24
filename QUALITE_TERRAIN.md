# ESI QUALITÉ — signalement terrain

## Installation / recette

- Déployer la branche de test sur Render. Ne pas fusionner avant recette.
- Aucun changement des tables ni SQL à exécuter : les signalements terrain utilisent la file existante `qualite_mails` (métadonnées JSONB) et le RPC de qualification déjà en place. Le collecteur Outlook reste inchangé.
- Pour les **photos**, créer dans Supabase Storage (projet principal ESI-TICKETS) un bucket **privé** nommé exactement `qualite-terrain`, type MIME autorisé `image/jpeg`, limite 8 Mo, sans politique donnant accès aux rôles anon/authenticated (vérifier aussi les politiques globales). Les photos passent uniquement par Render/service role. Le serveur refuse le stockage si le bucket est public ou absent. Aucun nouveau secret Render.
- Après connexion OPERATEUR, l’accueil `/operateur/accueil` propose exclusivement Scan, Constats et Litige ; les anciens QR et liens directs `/operateur?packing=...` ouvrent toujours le scanner. ADMIN peut également ouvrir cet accueil pour recette. Le bouton Litige mène à `/qualite-terrain`, réservée à OPERATEUR et ADMIN. Le bouton « Signaler un incident qualité » apparaît aussi dans le scanner, avec préremplissage si un contenant vient d'être identifié. L'entrée admin est visible dans Litiges.
- Installer le raccourci vers l’accueil opérateur depuis le navigateur (Ajouter à l'écran d'accueil sur iPhone, option équivalente Android). Le manifeste ne met pas de données authentifiées en cache ; pas de fonctionnement garanti hors connexion.
- Les sept natures terrain sont CAISSE, DOCUMENTS, MATERIEL, CAMION, SECURITE, OEUVRE, AUTRE. Les neuf activités restent facultatives. La classification qualité détaillée reste inchangée pour la qualification et le reporting. Nature obligatoire, activités/texte/photos facultatifs. Dossier obligatoire dans le formulaire sauf la case « Incident sans dossier ».
- Dans Litiges, la file « Signalements à qualifier » distingue Terrain / Outlook. Les natures et activités déclarées préremplissent la fiche de qualification, mais ne deviennent un litige ni une statistique qu'après validation. Le client unique est proposé via le mécanisme de recherche dossier existant ; aucune attribution en cas d'ambiguïté.
- La confirmation d'envoi contient une référence unique (12 caractères affichés). Une nouvelle tentative du même brouillon utilise le même identifiant (clé issue de l'utilisateur et d'un UUID). Un brouillon texte est gardé dans l'onglet sur coupure réseau ; les photos restent sélectionnées tant que la page n'est pas rechargée.
- La dictée Web Speech dépend du système et du navigateur ; le micro du clavier peut servir de solution de secours. Aucun enregistrement audio conservé par ESI. Vérifier conditions de confidentialité/autorisation avant activation sur les téléphones. Le bloc Packing / Pre-packing est facultatif et modifiable ; l’ouverture depuis le scanner préremplit le dossier et la référence du contenant. Aucun bloc Article. La zone de texte reste visible sous le bouton de dictée.
- Trois emplacements de prise de vue : une photo du bon et deux photos du litige, toutes facultatives. Les types sont conservés dans les pièces jointes. Les images sont réencodées en JPEG, 1800 px maximum, sans EXIF. Les liens ne sont accessibles qu'aux administrateurs et ne sont pas publiés. Les photos associées à des signalements en corbeille restent conservées pour restauration. Un upload interrompu avant la création du signalement peut laisser une photo orpheline dans le bucket privé ; prévoir une purge administrative après une durée de rétention définie, pas de suppression automatique ici.
- Aucune notification e-mail ou push ajoutée dans cette V1 : remontée directe et visible dans la file Litiges (actualiser).
- Périmètre pilote : OPERATEUR et ADMIN uniquement. Pas d'accès client externe ni Agent PYMO sans extension de droits.

## Identité de l’opérateur

Un compte générique peut être partagé : après connexion, l’accueil (ou l’accès direct Qualité) demande prénom et nom. Les champs sont préremplis depuis la mémoire du scanner sur ce téléphone, par compte connecté ; l’opérateur confirme en appuyant sur Continuer. La session commune du scanner est utilisée, et le constat préremplit ce même nom. Changer d’opérateur efface la mémoire de l'appareil et demande la nouvelle identité. Le service qualité reçoit ce nom déclaré et conserve l’identifiant du compte connecté séparément. Un ancien formulaire ouvert avant le changement d’opérateur ne peut pas être envoyé sous un autre nom.

## Tests

`python -m unittest discover -s tests -p 'test_esi_litiges*.py'`

`python -m unittest discover -s tests -p 'test_esi_qualite_terrain.py'`

`node --check static/qualite-terrain.js`

Recette manuelle sur iPhone/Android : compte opérateur, catégorie seule, sans dossier, sélection multiple, dictée, client unique/ambigu, photo, perte réseau puis retry, contrôle de l'arrivée côté admin, qualification et reporting, refus d'accès externe aux photos.
