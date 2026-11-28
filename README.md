# LumiCalendar v2

Planning et pilotage d'un **MiniMad Light** (garageCube) depuis un Raspberry Pi, pour les œuvres lumière et son de Luminariste.

- Démarre et arrête la séquence selon des plages horaires différentes chaque jour (exemple : lundi 17:30 → 23:00).
- **Ne coupe jamais une boucle** : à l'heure de fin, il arrête simplement de relancer. La boucle en cours finit sur son fondu, puis le MiniMad passe au noir tout seul.
- Lecture manuelle prioritaire pour les réglages ou une inauguration (N boucles, jusqu'à une heure, ou en continu).
- **Un niveau de volume et de luminosité par séquence**, envoyé une seule fois au lancement, et un mode « repères » pour les régler à l'oreille sur place.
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

- Mode de lecture à l'export : **« jouer une fois puis blackout »** (libellé exact à vérifier dans ta fenêtre d'export). C'est LumiCalendar qui relance chaque boucle avec `/replay`.
- Fondus d'entrée et de sortie **dans le contenu**, lumière et son ensemble. LumiCalendar n'envoie pas de rampes OSC : chaque changement de volume ou de luminosité écrit sur la carte SD du MiniMad.
- Mesure la durée exacte de chaque séquence et saisis-la dans **Séquences et son**. C'est elle qui dit quand relancer.

### Faut-il une séquence noire ?

**Pas pour la fin de plage** : en mode « une fois puis blackout », le MiniMad passe au noir tout seul quand la dernière boucle se termine.

**Elle reste utile dans deux cas**, d'où le réglage « Arrêt manuel » :

1. **Le bouton Arrêt de l'interface.** La liste OSC officielle du MiniMad Light n'a pas de commande « stop » ni « blackout » (le blackout existe aux boutons et au clavier). Sans séquence noire, l'arrêt met la luminosité et le volume à zéro (deux écritures sur la carte SD, niveaux rétablis au lancement suivant).
2. **Une coupure de courant hors plage.** Au retour du courant, le MiniMad démarre seul sur une séquence. Si c'est une séquence noire, rien ne s'allume. Sinon, LumiCalendar coupe les niveaux dès que le MiniMad est prêt, mais la séquence a pu s'allumer une minute.

Si ton « stop » passe déjà au noir par OSC, dis-le : il suffit de changer la commande dans **Réglages → Avancé**.

## Niveaux audio par séquence

Dans **Séquences et son** :

1. Choisis la séquence, **Lancer en continu**.
2. Ajuste le volume (curseur ou boutons −5 / +1…). Le niveau part quand tu lâches le curseur.
3. **Enregistrer pour cette séquence**, puis **Enregistrer** en bas de l'écran.

À chaque lancement, LumiCalendar envoie le volume de la séquence **seulement s'il est différent** du dernier envoyé. Une installation qui joue toujours la même séquence n'écrit donc jamais sur la carte SD du MiniMad. Laisse le champ vide pour « ne pas toucher ».

## Ce qui reste à vérifier sur ton MiniMad

Tout ce qui en dépend se règle dans l'interface, sans toucher au code :

| Test | Réglage concerné |
|---|---|
| `/media_index` lance-t-il la lecture tout de suite ? `/replay` relance-t-il après la fin ? | Réglages → « Recharger la séquence à chaque boucle », ou Avancé |
| Quelle séquence part seule au démarrage du MiniMad ? | Réglages → Arrêt manuel |
| Combien de temps met le MiniMad à démarrer ? | Réglages → Attente au démarrage (90 s par défaut) |
| La fin de boucle laisse-t-elle un trou ou se chevauche-t-elle ? | Séquences → durée, Réglages → pause entre boucles |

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
