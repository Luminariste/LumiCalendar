# LumiCalendar v2

Planning et pilotage d'un **MiniMad Light** (garageCube) depuis un Raspberry Pi, pour les œuvres lumière et son de Luminariste.

- **Mémoires** : une mémoire = une séquence du MiniMad + un niveau audio. Plusieurs mémoires peuvent pointer vers la même séquence (ex. « Oiseaux fort » de 20 h à 21 h, puis « Oiseaux doux » à 70 %).
- Plages par jour ou par date : heure de début, mémoire (séquence, volume, mode de lecture du MiniMad), nombre de boucles, pause entre boucles. L'heure de fin prévue est calculée et affichée. Chaque plage s'active ou se désactive d'un geste sur la page Planning.
- **Ne coupe jamais une boucle** : après la dernière boucle, il met le MiniMad en Stop (retour au début de la séquence, qui est noir, puis pause).
- Commande manuelle simple : **Play, Pause, Stop** et volume. Play joue la mémoire choisie en boucle jusqu'au Stop, avant le planning.
- Le volume de la mémoire est envoyé une seule fois au lancement, seulement s'il change. La luminosité n'est jamais touchée (toujours à fond).
- L'écran d'état affiche la boucle en cours, le nombre de boucles restantes et la fin prévue.
- Page web pour smartphone, sans internet, sur le wifi de l'installation. En français ou en anglais (Réglages → Affichage).
- Tient l'heure sans internet (module RTC), redémarre seul en cas de plantage ou de coupure de courant.

## Essayer l'interface sans Raspberry

- **Sur téléphone ou Mac** : ouvre la démonstration en ligne (https://claude.ai/artifact/7J4FLG9DaDECf1wz2pLT3n, réservée à ton compte Claude). Le MiniMad y est simulé, rien n'est envoyé.
- **Fichier hors ligne** : télécharge [`demo/lumicalendar-demo.html`](demo/lumicalendar-demo.html) (bouton « Download raw file » sur GitHub) et ouvre-le avec Safari ou Chrome.
- **Sur Mac avec le vrai moteur** (optionnel) : `python3 outils/demo_locale.py`, puis http://localhost:8080. Les messages OSC que recevrait le MiniMad s'affichent dans le Terminal.

## Faire tourner LumiCalendar sur un Mac (sans Raspberry)

L'application **LumiCalendar.app** remplace le Raspberry : même planning, même interface, le Mac pilote le MiniMad.

1. Télécharge `LumiCalendar-mac.zip`, double-clique dessus, range `LumiCalendar.app` dans Applications.
2. Premier lancement : clic droit sur l'app, **Ouvrir**, puis **Ouvrir** (l'app n'est pas signée par Apple). Sur macOS 15 : Réglages Système, Confidentialité et sécurité, **Ouvrir quand même**. Accepte l'accès au réseau local.
3. Réglages, carte Raspberry : **Récupérer son planning** copie tout depuis le Raspberry (ou saisis-le à la main).
4. Réglages, Accès SSH au MiniMad : **Autoriser ce Mac** (une seule fois).

- L'heure est celle du Mac. Le Mac ne se met pas en veille tant que l'app est ouverte (écran rabattu, il s'endort quand même).
- Depuis le téléphone, sur le même wifi : l'adresse est dans le titre de la fenêtre (ex. `http://192.168.0.20:8080`).
- Quitter l'app arrête le planning : la boucle en cours finit, le MiniMad passe au noir.
- Un seul des deux pilote le MiniMad. Si le Raspberry tourne, le Mac attend : État, **Prendre la main**. Le Raspberry se tait, la boucle en cours continue. Il reprend seul si le Mac est quitté, s'endort ou quitte le wifi (20 s), sans couper de boucle. Sur le Raspberry, **Reprendre la main** fait l'inverse. Il faut la 2.6.0 sur les deux.
- Réglages et journal : `~/Library/Application Support/LumiCalendar`.
- Construire l'app soi-même : `mac/construire.sh` sur un Mac (GitHub le fait à chaque modification, onglet Actions).

## Installer sur le Raspberry (une seule fois, chez toi, avec internet)

Compte 30 minutes. Tu n'écris aucun code : tu copies trois commandes.

### 1. Préparer la carte SD

1. Installe **Raspberry Pi Imager** depuis raspberrypi.com/software.
2. Appareil : « Raspberry Pi 3 ». Système : « Raspberry Pi OS Lite (64-bit) ». Choisis la carte SD (une carte de qualité : SanDisk Industrial ou Samsung PRO Endurance).
3. Dans la personnalisation :
   - nom d'hôte : `lumicalendar`
   - utilisateur : `lumi`, avec un mot de passe que tu notes
   - fuseau horaire : `Europe/Paris`, clavier : `fr`
   - onglet Services : **activer SSH** avec mot de passe
   - ne configure pas de wifi
4. Écris la carte et mets-la dans le Raspberry.

### 2. Brancher

1. Module RTC sur les broches 1, 3, 5, 7 et 9 (rangée intérieure, au bout du connecteur opposé aux ports USB ; vérifie sur pinout.xyz).
2. Câble Ethernet entre le Raspberry et ta box internet (ou le routeur de l'armoire branché sur ta box).
3. Alimentation officielle. Attends 2 minutes.

### 3. Installer LumiCalendar

Sur Mac, ouvre l'application **Terminal** et tape :

```
ssh lumi@lumicalendar.local
```

Réponds `yes`, puis ton mot de passe (rien ne s'affiche pendant la frappe, c'est normal). Puis colle cette ligne :

```
curl -sSL https://raw.githubusercontent.com/Luminariste/LumiCalendar/main/installer.sh | sudo bash
```

Le script installe tout : le programme, le module RTC, le chien de garde, le démarrage automatique. Quand il a fini :

```
sudo reboot
```

Une minute plus tard, ouvre **http://lumicalendar.local** dans ton navigateur : l'interface est là.

> Tu préfères ne pas taper ces commandes ? Branche le Raspberry sur ta box, laisse ton Mac allumé sur le même réseau, et demande à Claude dans le projet : il peut faire l'installation depuis ton Mac.

### 4. Avant de partir sur site

Si le MiniMad est branché sur le même réseau, autorise le Raspberry à le redémarrer (mot de passe du MiniMad : `raspberry` par défaut) :

```
sudo lumi cle-minimad 192.168.0.200
```

Puis, en tout dernier, passe le Raspberry à son adresse fixe d'installation (la connexion SSH se coupe, c'est normal) :

```
sudo lumi ip-fixe 192.168.0.150
```

Enfin, éteins (`sudo poweroff`) et clone la carte SD (ApplePi-Baker sur Mac) pour avoir une carte de secours.

Sur site, l'interface est à **http://192.168.0.150** depuis le wifi de l'installation.

## Mettre à jour

- **Sur site, sans internet** : sur ton téléphone (en 4G), ouvre la page GitHub du dépôt, bouton vert « Code » puis « Download ZIP ». Connecte-toi au wifi de l'installation, ouvre l'interface, onglet **Réglages → Mise à jour sans internet**, choisis le fichier .zip. Le planning et les réglages sont conservés, et une boucle en cours n'est pas coupée.
- **Avec internet** (chez toi) : `sudo lumi mettre-a-jour`.

## Côté MiniMad et MadMapper

- Chaque séquence commence et finit par du noir, avec ses fondus intégrés (lumière et son). Pas besoin de séquence noire à part.
- **Stop** = `/replay` puis `/pause` : le MiniMad revient sur le noir du début et attend. Le Play suivant (`/play`) repart proprement, au bon moment.
- Mesure la durée exacte de chaque séquence et saisis-la dans **Mémoires → Séquences du MiniMad** : elle sert à compter les boucles et à calculer la fin.
- LumiCalendar n'envoie pas de rampes OSC : chaque changement de volume ou de mode écrit sur la carte SD du MiniMad. Il n'envoie donc un volume que s'il change. Le mode de lecture, lui, part avant chaque lancement.

### Modes de lecture

Ce sont les 5 modes « Playback mode » de MadMapper, dans l'ordre de la liste (`/playback_mode/N`) :

| N° | Mode |
|---|---|
| 0 | Play media in loop |
| 1 | Repeat media list |
| 2 | Repeat media list randomly |
| 3 | Play media once and blackout |
| 4 | Play media once and freeze |

Chaque mémoire a son mode de lecture. LumiCalendar l'envoie au MiniMad avant chaque lancement. Dans État, la carte Commande reprend le mode de la mémoire choisie, modifiable avant Play : Play lance la mémoire en boucle jusqu'au Stop (modes 0, 1, 2) ou une seule fois puis Stop (modes 3, 4). Pour le comptage, LumiCalendar relance chaque boucle (`/replay`) en modes 3 et 4, et laisse le MiniMad enchaîner seul en modes 0, 1 et 2 ; en modes 1 et 2, une boucle = toute la liste.

### Heures de départ des boucles

Les boucles d'une plage partent toujours sur une grille fixe : début + n × (durée + pause). Exemple : début 20:30, boucle de 6 min, pas de pause → 20:30, 20:36, 20:42…

- Après un Stop pendant une plage, deux choix :
  - **Reprendre à l'heure prévue** : le MiniMad reste en Stop (noir) jusqu'à la prochaine heure de la grille. La fin prévue ne bouge pas.
  - **Lancer maintenant** : la boucle part tout de suite et la grille avance d'autant. Même nombre de boucles, donc la plage finit plus tôt. Ce bouton apparaît aussi pendant une attente de boucle.
- Même règle après une coupure de courant générale ou un redémarrage du MiniMad : Stop d'abord (l'état du MiniMad est inconnu), puis départ à la prochaine heure prévue.
- **Raspberry seul redémarré** (débranché, plantage) pendant que le MiniMad joue : le Raspberry note chaque boucle sur sa carte SD et, au redémarrage, demande au MiniMad depuis quand il est allumé (par SSH, clé `lumi cle-minimad`). S'il n'a pas redémarré, la boucle continue sans être coupée et le planning reprend son compte. Sinon, ou si le MiniMad ne répond pas en 35 s : Stop comme ci-dessus.
- **Play** lance tout de suite (commande manuelle).
- **Pause** puis Play pendant une plage décale la grille de la durée de la pause. Si la dernière boucle ne tient plus avant la fin prévue, elle n'est pas jouée.
- Une boucle peut partir jusqu'à 5 s après son heure (le temps de réaction du moteur) ; au-delà, on attend la suivante.

## Mémoires et volume

Dans l'onglet **Mémoires** : les séquences du MiniMad (numéro, nom, durée) et les mémoires (nom, séquence, volume). Les plages et le Play pointent vers une mémoire.

Pour trouver le bon volume, dans **État**, carte Commande :

1. Choisis la mémoire, **Play**.
2. Ajuste le volume (curseur ou boutons −5 / +1…). Le volume part quand tu lâches le curseur.
3. **Garder ce volume dans la mémoire**.

## Arrêter à la fin de la boucle

Dans **État**, pendant une boucle : **Arrêter à la fin de la boucle**. La séquence va jusqu'au bout (noir), puis Stop, comme le bouton Stop. Pendant une plage, elle reste suspendue jusqu'à sa fin (« Reprendre » pour relancer). **Annuler l'arrêt prévu** ou **Play** annule.

## Mode régisseur (code)

Dans **Réglages**, carte « Mode régisseur » : entre un code (4 caractères minimum) puis **Enregistrer**.

- Sans le code, chaque téléphone ou ordinateur ne voit que **État** et **Planning**. Le cadenas en haut demande le code et ouvre tout le reste sur cet appareil (12 h, ou jusqu'à **Verrouiller**).
- « Le régisseur peut modifier le planning » : décoché, il le consulte seulement.
- Le régisseur peut aussi « Garder ce volume dans la mémoire » (seulement le volume, rien d'autre des mémoires).
- Le serveur vérifie aussi : sans le code, il refuse tout ce qui n'est pas dans État ou Planning.
- Code oublié : `sudo lumi effacer-code` sur le Raspberry. Sur le Mac : supprimer `acces.json` dans `~/Library/Application Support/LumiCalendar`.
- Mac → Raspberry verrouillé : remplir « Code du Raspberry » dans la carte Raspberry avant « Lui envoyer ce planning ».

## Travailler sur Mac avec MadMapper (mode Mac)

Quand MadMapper envoie de l'Art-Net depuis le Mac, le MiniMad en envoie aussi et les lumières clignotent. Dans **Réglages**, carte « Travail sur Mac (MadMapper) » :

1. **Couper l'Art-Net du MiniMad** : Stop (noir), planning suspendu, puis le Raspberry bloque par SSH les paquets Art-Net qui sortent du MiniMad (pare-feu `iptables`, port UDP 6454). Le MiniMad reste allumé et joignable. Si une boucle est en cours, l'interface demande confirmation.
2. Tu travailles depuis le Mac.
3. **Rendre la main au MiniMad** : l'Art-Net est rétabli, Stop, puis la plage reprend à sa prochaine boucle prévue (ou « Lancer maintenant »).

- Fin automatique au bout de 4 h, si on oublie (« Prolonger de 4 h » pour continuer).
- Si le MiniMad redémarre pendant le mode Mac, le Raspberry recoupe son Art-Net dans les 20 s et le remet en Stop.
- Le blocage n'est pas gardé par le MiniMad : le débrancher puis le rebrancher rétablit toujours l'Art-Net.
- Il faut la clé SSH (`sudo lumi cle-minimad`) et `iptables` sur le MiniMad. Sinon, la carte affiche la raison.

## Ce que nous apprend le modèle TouchOSC

Les modèles TouchOSC du MiniMad (`MiniMad_4` et ta version `CYMO`) utilisent ces adresses :

| Adresse | Effet | Dans LumiCalendar |
|---|---|---|
| `/refresh_feedback` | Bouton SYNC : le MiniMad renvoie son état | Bouton « Demander l'état (SYNC) » dans État ; les réponses s'affichent |
| `/playing` 0 ou 1 | Pause ou lecture (et l'état renvoyé) | Lu dans le retour d'état |
| `/media_index/N` | Choisir la séquence N | Utilisé |
| `/replay` | Repartir au début | Utilisé (boucles et Stop) |
| `/master_audio_level` | Volume | Utilisé |
| `/master_luminosity/all`, `/shutdown/all` | Luminosité ou arrêt de tous les MiniMad du groupe | Non utilisé |
| `/red_button`, `/yellow_button`, `/blue_button`, `/up_button`, `/down_button`, `/left_button`, `/right_button` | Les 7 boutons physiques (1 appuyé, 0 relâché) | Page **Boutons** : émulation du boîtier et raccourcis (blackout, luminosité, recommencer, extinction) |

LumiCalendar envoie ses messages depuis le port 9000, comme TouchOSC, pour que le MiniMad puisse y renvoyer son état. Ce retour n'est pas documenté par garageCube : s'il arrive, on pourra s'en servir pour vérifier que le MiniMad joue vraiment.

## Ce qui reste à vérifier sur ton MiniMad

Tout ce qui en dépend se règle dans l'interface, sans toucher au code :

| Test | Réglage concerné |
|---|---|
| `/media_index` lance-t-il la lecture tout de suite ? `/replay` relance-t-il après la fin ? | Réglages → « Recharger la séquence à chaque boucle », ou Avancé |
| `/playback_mode/N` suit-il bien l'ordre de la liste MadMapper ? | Mémoire → mode de lecture |
| Combien de temps met le MiniMad à démarrer ? | Réglages → Attente au démarrage (90 s par défaut) |
| La fin de boucle laisse-t-elle un trou ou se chevauche-t-elle ? | Mémoires → durée de la séquence, plage → pause entre boucles |
| `/replay` puis `/pause` donne-t-il bien un noir propre ? | Réglages → Avancé (commande « stop ») |
| Le bouton SYNC de LumiCalendar reçoit-il un retour ? Lequel ? | Rien à régler : dis-moi ce qui s'affiche |
| Mode Mac : les lumières arrêtent-elles de clignoter ? MadMapper voit-il le MiniMad pour l'export pendant le mode Mac ? | Sinon : « Rendre la main » avant d'exporter |

Pour tester à la main depuis le Raspberry : `lumi osc /media_index i 1`, `lumi osc /replay`.

## Dépannage sur site

Depuis le wifi de l'installation, l'appli **Termius** (iPhone, Android) ouvre un terminal : `ssh lumi@192.168.0.150`.

| Commande | Effet |
|---|---|
| `lumi etat` | Mode, boucle en cours, appareils joignables, derniers événements |
| `lumi journal` | Journal détaillé |
| `lumi sante` | Température, alimentation, heure système et module RTC |
| `sudo lumi redemarrer` | Redémarre le moteur et la page |
| `sudo lumi partage-4g "Nom" "motdepasse"` | Enregistre le partage de connexion de ton téléphone pour une aide à distance |

Si la page web tombe, le spectacle continue : le moteur est un programme séparé.

## Pour qui voudrait lire le code

- `lumicalendar/moteur.py` : moteur de planning, seul à parler au MiniMad (OSC UDP 1111). Service `lumi-moteur`, en administrateur.
- `lumicalendar/web.py` + `static/index.html` : interface. Service `lumi-web`, utilisateur sans droits. Écrit `/var/lib/lumicalendar/reglages.json` (écriture atomique) et transmet les ordres au moteur sur `127.0.0.1:9100`.
- État du moteur dans `/run/lumicalendar/etat.json` (en mémoire, pas sur la carte SD).
- Python 3 seul, aucune bibliothèque à installer : l'installation et les mises à jour marchent sans internet.
- Tests : `python3 -m unittest discover tests`. Démo : `python3 demo/construire_demo.py` régénère `demo/lumicalendar-demo.html`.
