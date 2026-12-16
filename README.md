# Application web d'édition PDF

Interface française sans marque ni nom commercial. Lecture, modification/suppression de texte, police, taille, gras, italique, couleur, alignement, interligne, annotations, gestion des pages et export. Le PDF est envoyé au serveur que vous hébergez ; ce n'est pas un traitement exclusivement dans le navigateur.

## Démarrage derrière un reverse proxy

Pré-requis : Docker Engine et Docker Compose v2, Linux recommandé. Le proxy externe termine TLS. L'application ne gère ni certificat, ni HTTPS interne, ni redirection TLS.

```sh
cp .env.example .env
# Modifier PUBLIC_ORIGIN : origine publique exacte (sans slash final, ni chemin)
docker compose build --pull
docker compose up -d
docker compose ps
curl -fsS http://127.0.0.1:8080/healthz
```

Exemple `.env` : `PUBLIC_ORIGIN=https://pdf.example.org`. La configuration Gunicorn refuse de démarrer en production sans origine HTTPS explicite. L'origine représente l'URL externe, pas la connexion interne. Le proxy doit conserver l'en-tête Host public exact et l'en-tête Origin du navigateur. L'application ne fait confiance à aucun X-Forwarded-* pour les décisions d'autorisation. Le port 8080 est publié sur 127.0.0.1 seulement. Si le proxy est un autre conteneur, supprimer `ports`, connecter les services à un réseau Docker partagé et privé et utiliser `http://pdf:8080`. Ne pas publier le port sur Internet. L'application est conçue pour un sous-domaine/domaine à la racine, pas un sous-chemin URL.

`nginx.example.conf` donne les directives à intégrer dans une configuration HTTPS existante (exemple commenté, à adapter). Si Traefik, Caddy ou HAProxy est utilisé, appliquer les mêmes contraintes : taille de requête 50 Mio, limites de débit et de connexions par client, délai de lecture du backend d'au moins 50 s, pas de cache API, Host préservé, TLS/HSTS au proxy. Activer l'authentification du proxy (SSO, VPN, Basic Auth sur HTTPS) si le site n'est pas destiné à tous. Cette application ne gère pas de comptes. Les jetons isolent les documents, ils ne sont pas un contrôle d'accès au service lui-même.

### Docker sans Compose

```sh
docker build --pull -t pdf-editor .
docker run --rm --init --name pdf-editor \
  -e PUBLIC_ORIGIN=https://pdf.example.org \
  -p 127.0.0.1:8080:8080 \
  --read-only --tmpfs /tmp:rw,noexec,nosuid,nodev,size=96m,mode=1777 \
  --cap-drop ALL --security-opt no-new-privileges:true \
  --memory 1200m --cpus 1.5 --pids-limit 64 \
  pdf-editor
```

### Développement local (Linux/macOS uniquement)

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Ouvrir `http://127.0.0.1:8765`. Le serveur wsgiref est exclusivement destiné au développement, pas à Internet. Le module `resource` utilisé par le moteur n'est pas disponible sous Windows natif ; utiliser Docker ou WSL.

## Sécurité et limites

| Contrôle | Valeur |
|---|---|
| Identifiant de session | 256 bits aléatoires côté serveur ; en-tête X-PDF-Token, jamais dans l'URL ni dans localStorage/cookie |
| Isolation logique | Un document et un historique par jeton ; nouveau jeton à chaque ouverture |
| Expiration | 30 minutes d'inactivité ; nettoyage aux requêtes API et healthchecks périodiques |
| Fermeture | Bouton Fermer : suppression de la session en mémoire |
| Taille du PDF / résultat | 50 Mio |
| Pages | 300 ; dimensions de page bornées |
| Requêtes JSON | 128 Kio |
| Sessions simultanées | 8 maximum, et quota global de 192 Mio de PDF/historiques |
| Historique | 15 étapes maximum, 64 Mio d'historique d'annulation, réduit si quota global atteint |
| Rendu | Environ 8 mégapixels maximum |
| Moteur PDF | Sous-processus jetable par opération, CPU 15 s, arrêt à 22 s, mémoire virtuelle 768 Mio, fichier de sortie borné |
| Serveur | Gunicorn synchrone, un worker ; délai 45 s |
| Conteneur | UID/GID 10001, aucune capability, no-new-privileges, système de fichiers en lecture seule, tmpfs borné (avec Compose) |

Le JavaScript et le CSS sont servis localement, sans CDN ; CSP sans `unsafe-inline` ni `unsafe-eval`, X-Frame-Options, nosniff, Referrer-Policy, Permissions-Policy, CORP, COOP, absence de CORS permissif. Validation Host/Origin, pas de confiance aveugle envers les en-têtes proxy. Les fichiers sont conservés en mémoire côté application ; sortie des sous-processus dans des fichiers temporaires anonymes (tmpfs dans Docker), pas de volume ni base de données. Les téléchargements sont forcés en pièce jointe. Le proxy peut néanmoins tamponner les uploads sur disque ; configurer son stockage temporaire (tmpfs dédié ou stockage chiffré), désactiver les caches et ne pas consigner les jetons ou les corps. Le swap, les dumps et les copies système ne constituent pas un effacement sécurisé ; les documents ne sont pas chiffrés en RAM.

**Ne pas augmenter `workers`/`threads`, ni les réplicas sans refonte des sessions.** Chaque worker HTTP conserve ses sessions localement. Une seule opération à la fois limite la consommation et évite les races. Redémarrage, déploiement ou crash du worker : documents de travail perdus ; exporter régulièrement. À expiration, fermer ou rouvrir le PDF. Pour une forte audience, prévoir un store de sessions partagé avec TTL et un pool de workers PDF isolés séparément.

**Ce n'est pas un bac à sable inviolable ni un antivirus.** Un PDF hostile peut exploiter une faille native du parseur. Les sous-processus ont le même UID que le serveur ; les limites de ressources ne protègent pas contre toutes les formes d'exécution de code ou de fuite. Ne pas monter de secrets, données hôte ni socket Docker ; garder le profil seccomp par défaut, interdire l'egress vers Internet et les réseaux sensibles via le pare-feu/une politique réseau, et préférer un hôte dédié. Pour un service public non authentifié ou des données sensibles, prévoir un audit, une isolation plus forte par document (conteneur dédié ou microVM, sans réseau ni accès aux autres sessions), quotas et protection anti-abus au proxy. Le PDF exporté peut conserver des scripts, liens ou pièces jointes présents dans l'original ; il n'est pas assaini contre les contenus actifs. Le masquage blanc n'est pas du caviardage et le retrait d'un bloc n'est pas une garantie d'effacement de toutes les occurrences/métadonnées. Les polices personnalisées restent approximées, pas d'OCR.

## Build et maintenance

Image Python slim Debian, multi-stage, dépendances Python directes épinglées, wheels uniquement, pas de compilateur ni navigateur dans l'image finale, copie explicite des fichiers et `.dockerignore` restrictif. Le build lance les tests et la vérification de configuration Gunicorn avec les versions réellement installées. La base utilise un tag mutable pour permettre les correctifs avec `--pull` ; en production exigeant une reproductibilité stricte, épingler son digest vérifié et verrouiller les dépendances transitives avec des hashes pour l'architecture cible. Ne pas supposer qu'une version épinglée est toujours sûre : reconstruire périodiquement, vérifier les avis de sécurité et scanner l'image (p. ex. Trivy). Vérifier la licence AGPL/commerciale de PyMuPDF avant mise en ligne ; une mise à disposition réseau d'une application relevant de l'AGPL peut entraîner des obligations de mise à disposition du code source.

```sh
python -m unittest -v
node --check app.js
# Après build :
docker compose logs --tail=50
docker compose exec pdf id
```

Validation dans l'environnement de création : 11 tests Python réussis sur PyMuPDF 1.26.7 (moteur installé), dont isolation, expiration, rotation des jetons, quotas, contrôle d'origine, rendu, édition, suppression, export et historique. Syntaxe JS validée. Les versions de production PyMuPDF 2.2 et Gunicorn 27.0.1 ont été vérifiées sur PyPI mais n'ont pas été installées/testées ici ; Docker et navigateur indisponibles. Les tests bloquent le build si une régression est détectée avec les versions de production. Vérifier également les interactions dans un navigateur via votre proxy avant exposition publique.

## Publication sur GitHub Container Registry (GHCR) et déploiement CapRover

Chaque envoi sur `main` ou création d’un tag de version déclenche le déploiement en production. Le workflow `.github/workflows/caprover.yml` construit et teste l’image Linux AMD64, la publie sur GHCR avec le jeton automatique `GITHUB_TOKEN` puis la déploie sur CapRover. Sur `main`, le tag Docker est `ci-<SHA du commit>`. Le tag Git `v1.0.3` donne le tag Docker `1.0.3`.

1. Dans [CapRover](https://caprover.com/docs/get-started.html), créer une application avec une seule instance, définir le port HTTP du conteneur à `8080`, activer HTTPS et définir `PUBLIC_ORIGIN=https://pdf.example.org` avec le domaine public réel, sans barre finale.
2. GHCR publie les nouveaux paquets en mode privé par défaut. Dans CapRover, ajouter le registre `ghcr.io` avec le nom d’utilisateur GitHub et un jeton personnel classique disposant de `read:packages` et d’un accès au paquet. Pour une image publique, rendre le paquet public après la première publication puis relancer le déploiement si nécessaire.
3. Dans Settings → Environments → `production`, définir les variables `CAPROVER_URL` (ex. `https://captain.example.org`, URL du tableau de bord) et `CAPROVER_APP` (nom de l’application). Ajouter le secret `CAPROVER_APP_TOKEN` généré dans l’onglet Deployment de cette application.
4. Une fois le workflow intégré à `main`, créer un nouveau tag sur le commit à publier. Exemple pour publier `ghcr.io/shyndard/pdf-editor:1.0.3` et déployer cette image sur CapRover.

```sh
git tag v1.0.3
git push origin v1.0.3
```

Suivre le déploiement dans Actions puis vérifier `/healthz` sur le domaine public. Le redémarrage efface les sessions PDF en mémoire.

### Durcissement CapRover avant mise en ligne

Le workflow livre une image. Les limites de `compose.yaml` restent propres à Compose.

1. Activer **Force HTTPS**, conserver le port interne 8080 sans publication de port hôte. Pour un usage privé, activer l’authentification sur le proxy pour tout le domaine, API comprise. Vérifier en navigation privée que la page et l’API exigent une connexion.
2. Dans **App Configs → Service Update Override**, intégrer [caprover.override.yml](caprover.override.yml) au contenu existant. Prévu pour un service sans volume persistant. Vérifier les montages existants avant de remplacer la liste. Le profil demande une racine en lecture seule, un /tmp en mémoire de 96 Mio, aucune capacité Linux, 1 200 Mio de RAM, 1,5 CPU et 64 tâches. Vérifier la prise en charge par la version Docker du serveur.
3. Après déploiement, relever le nom via `docker service ls` puis contrôler les limites et les montages avec les commandes ci-dessous. Vérifier aussi l’ouverture, la modification puis l’export d’un PDF de test.

```sh
service=srv-captain--pdf # adapter au nom réel
docker service inspect "$service" --format '{{json .Spec.TaskTemplate.Resources.Limits}}'
docker service inspect "$service" --format '{{with .Spec.TaskTemplate.ContainerSpec}}{{.ReadOnly}} {{json .CapabilityDrop}} {{json .Mounts}}{{end}}'
```

4. Appliquer les limites par IP du proxy décrites plus haut. Le serveur accepte au maximum 20 envois PDF par minute pour toute l’instance, fichiers invalides compris. Au-delà, il répond 429 avec Retry-After. Un seul client peut épuiser ce quota. Les sessions déjà ouvertes restent utilisables.
5. Réserver le tableau de bord CapRover et SSH aux administrateurs, surveiller les erreurs 429/503 et les redémarrages. Examiner les mises à jour Dependabot et reconstruire régulièrement l’image avec une base à jour.

Sous Linux, installer `libseccomp2` pour une exécution hors Docker. Avant de lire le document, le processus PDF active une liste restreinte d’appels système. Si le filtre échoue, le traitement s’arrête. Certains PDF qui nécessitent des ressources externes peuvent avoir un rendu différent. Sous macOS en développement, le filtre et la limite d’espace mémoire virtuel sont absents. Utiliser Docker pour vérifier le confinement.
