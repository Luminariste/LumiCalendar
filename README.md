# LumiCalendar v2

Planning et pilotage d'un **MiniMad Light** (garageCube) depuis un Raspberry Pi, pour les œuvres lumière et son de Luminariste.

- Plages par jour ou par date : heure de début, nombre de boucles, pause entre boucles, séquence et mode de lecture du MiniMad. L'heure de fin prévue est calculée et affichée (ou on donne une heure de fin et il calcule le nombre de boucles).
- **Ne coupe jamais une boucle** : après la dernière boucle, il met le MiniMad en Stop (retour au début de la séquence, qui est noir, puis pause).
- Commande manuelle simple : **Play, Pause, Stop** et volume. Play joue en boucle jusqu'au Stop, avant le planning.
- **Un volume par séquence**, envoyé une seule fois au lancement. La luminosité n'est jamais touchée (toujours à fond).
- L'écran d'état affiche la boucle en cours, le nombre de boucles restantes et la fin prévue.
- Page web pour smartphone, sans internet, sur le wifi de l'installation.
- Tient l'heure sans internet (module RTC), redémarre seul en cas de plantage ou de coupure de courant.

## Essayer l'interface sans Raspberry

- **Sur téléphone ou Mac** : ouvre la démonstration en ligne (https://claude.ai/artifact/7J4FLG9DaDECf1wz2pLT3n, réservée à ton compte Claude). Le MiniMad y est simulé, rien n'est envoyé.
- **Fichier hors ligne** : télécharge [`demo/lumicalendar-demo.html`](demo/lumicalendar-demo.html) (bouton « Download raw file » sur GitHub) et ouvre-le avec Safari ou Chrome.
- **Sur Mac avec le vrai moteur** (optionnel) : `python3 outils/demo_locale.py`, puis http://localhost:8080. Les messages OSC que recevrait le MiniMad s'affichent dans le Terminal.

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
- Mesure la durée exacte de chaque séquence et saisis-la dans **Séquences** : elle sert à compter les boucles et à calculer la fin.
- LumiCalendar n'envoie pas de rampes OSC : chaque changement de volume ou de mode écrit sur la carte SD du MiniMad. Il n'envoie donc un volume ou un mode que s'il change.

### Modes de lecture

La fenêtre d'export MadMapper propose 5 modes, dans cet ordre (guide garageCube « My first MiniMad video export » ; le guide MiniMad confirme `/playback_mode/1` = répéter la liste) :

| N° | MadMapper | Ce que fait LumiCalendar |
|---|---|---|
| 0 | Play media in loop | Le MiniMad répète la séquence seul. LumiCalendar compte les boucles et fait Stop à la fin. |
| 1 | Repeat media list | Toute la liste en boucle. Une boucle = toute la liste (somme des durées). |
| 2 | Repeat media list randomly | Pareil, dans le désordre. |
| 3 | Play media once and blackout | LumiCalendar relance chaque boucle (`/replay`). |
| 4 | Play media once and freeze | Pareil ; l'image figée est noire si la séquence finit au noir. |

Dans **Séquences**, indique le mode choisi à l'export. Chaque plage peut garder ce mode ou en imposer un autre à son début (`/playback_mode/N`, envoyé seulement s'il change car il écrit sur la carte SD). Décoche « Start with last played media » à l'export.

## Volume par séquence

Dans l'onglet **État**, carte Commande :

1. Choisis la séquence, **Play**.
2. Ajuste le volume (curseur ou boutons −5 / +1…). Le volume part quand tu lâches le curseur.
3. **Garder ce volume pour la séquence**.

À chaque lancement, LumiCalendar envoie le volume de la séquence **seulement s'il est différent** du dernier envoyé. Laisse le volume vide dans **Séquences** pour ne pas y toucher.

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
| `/playback_mode/N` suit-il bien l'ordre de la liste MadMapper ? | Séquences → mode de l'export, plage → mode |
| Combien de temps met le MiniMad à démarrer ? | Réglages → Attente au démarrage (90 s par défaut) |
| La fin de boucle laisse-t-elle un trou ou se chevauche-t-elle ? | Séquences → durée, plage → pause entre boucles |
| `/replay` puis `/pause` donne-t-il bien un noir propre ? | Réglages → Avancé (commande « stop ») |
| Le bouton SYNC de LumiCalendar reçoit-il un retour ? Lequel ? | Rien à régler : dis-moi ce qui s'affiche |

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
