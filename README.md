# OpenOrbit Client

Le client pour jouer sur un serveur **OpenOrbit** (fork [BKNadir/openorbit-patch](https://github.com/BKNadir/openorbit-patch))
depuis un autre ordinateur. Le serveur garde les sauvegardes ; le client choisit une sauvegarde du serveur et lance le jeu.

## Ce qu'il fait
- **Serveur par adresse** : une IP ou un nom de domaine (DuckDNS…), **sans port** : toujours en HTTPS (port 443).
  Pour un test ou un réseau local, `http://hôte:port` marche aussi.
- **Sauvegardes du serveur** : pas encore de comptes, toutes les sauvegardes du serveur sont affichées.
- **Plusieurs versions du client DarkOrbit** côte à côte (`data/clients/DarkOrbit_Version<x.y.z>/`) : la version
  demandée par le serveur est choisie, et téléchargée depuis le CDN officiel si elle manque (une seule connexion).
- **Patch** : BepInEx et le plugin **du serveur** (récupéré une fois par empreinte SHA-256) sont installés dans le
  dossier du client.
- **Relais** : le jeu parle à `127.0.0.1` comme avec un serveur local ; le client fait passer la connexion web
  (8090, 80) en HTTPS et le jeu (8081) et le tchat (7771) dans des WebSockets sécurisés vers le serveur.
- **Barre latérale « En jeu »** : Jouer (serveur, sauvegardes, réglages), puis la Boutique, le Hangar, le Skylab et
  les Enchères de la sauvegarde jouée, affichés dans la page pendant une partie (les pages du panneau OpenOrbit,
  servies par le serveur et passées par `127.0.0.1:8079` ; les icônes viennent du client du jeu installé).
- **Connexion Discord** : si le serveur l'a activée, le joueur se connecte avec Discord (dans le navigateur) et ne
  voit que ses sauvegardes, qu'il peut jouer, renommer ou supprimer (corbeille du serveur). Le jeton reste dans
  `data/config.json` ; le serveur ne garde que le lien sauvegarde ↔ ID Discord fait par son administrateur.

## Lancer
Python 3.10 ou plus récent, sans dépendance : double-cliquer `OpenOrbit Client.pyw` (Windows) ou
`python -I "OpenOrbit Client.pyw"`. La fenêtre s'ouvre dans Edge ou Chrome (mode application).
Ne pas lancer en même temps le panneau OpenOrbit sur ce PC : ils utilisent les mêmes ports locaux.

## Côté serveur
Dans le panneau OpenOrbit du serveur : **Client > Accès à distance** (port 8443 par défaut, nom, mot de passe
facultatif). Mettre devant un proxy inverse HTTPS (SWAG, Caddy, nginx) avec WebSocket autorisé, qui renvoie le
domaine vers ce port. Le serveur démarre alors en mode multi-session.

## Dossiers
- `app/` : le code. `client.py`, `client_download.py`, `client_patch.py`, `client_runner.py`, `wine_engine.py`,
  `lang.py` et `websocket.py` viennent du panneau et du serveur OpenOrbit (adaptés) ; `remote.py`, `relay.py`,
  `play.py`, `menus.py`, `main.py`, `config.py` sont propres au client.
- `data/` (non versionné) : réglages, clients installés, plugins, journaux, préfixes Wine.
- `tests/` : `python -I -m unittest discover -s tests` (relais, API du serveur, réglages, versions installées, une partie de bout en bout).

## Licence
Le code repris d'OpenOrbit garde sa licence MIT (`LICENSE`, © Kaan UMAY).
