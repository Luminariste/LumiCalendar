"""Textes du moteur et des erreurs de réglages, en français et en anglais.

La langue vient des réglages (« langue » : "fr" ou "en"). L'interface a ses propres textes.
"""

TEXTES = {
    # journal du moteur
    "attente_demarrage": ("Démarrage du Raspberry : attente de {s} s que le MiniMad soit prêt.",
                          "Raspberry starting: waiting {s} s for the MiniMad to be ready."),
    "demarre": ("Moteur LumiCalendar {v} démarré.", "LumiCalendar engine {v} started."),
    "demarre_sim": ("Moteur LumiCalendar {v} démarré (simulation).", "LumiCalendar engine {v} started (simulation)."),
    "reprise_coupure": ("Raspberry redémarré, MiniMad resté allumé : « {nom} » continue sans être coupée.",
                        "Raspberry restarted, MiniMad stayed on: “{nom}” keeps playing uncut."),
    "etat_repris": ("État précédent repris : la boucle en cours n'est pas coupée.",
                    "Previous state resumed: the current loop is not cut."),
    "osc_impossible": ("Envoi OSC impossible vers {ip} : {err}", "Cannot send OSC to {ip}: {err}"),
    "reglages_recharges": ("Réglages rechargés. Une boucle en cours n'est pas coupée.",
                           "Settings reloaded. A loop in progress is not cut."),
    "niveaux_impossible": ("Impossible d'enregistrer les niveaux : {err}", "Cannot save levels: {err}"),
    "volume_memoire": ("Volume {pct} % pour « {nom} ».", "Volume {pct}% for “{nom}”."),
    "volume_manuel": ("Volume : {pct} % (manuel).", "Volume: {pct}% (manual)."),
    "mode_envoye": ("Mode de lecture envoyé au MiniMad : {mode}.", "Playback mode sent to the MiniMad: {mode}."),
    "boucle_manuel": ("Play : « {nom} ».", "Play: “{nom}”."),
    "boucle_n": ("Boucle {n} sur {total} : « {nom} ».", "Loop {n} of {total}: “{nom}”."),
    "stop_securite": ("Stop : hors plage au démarrage, par sécurité.", "Stop: outside any time slot at startup, for safety."),
    "stop_fin_plage": ("Stop : fin de la plage « {nom} », dernière boucle terminée.",
                       "Stop: end of time slot “{nom}”, last loop finished."),
    "stop_demarrage": ("Démarrage : MiniMad mis en Stop (noir). La plage reprend à sa prochaine boucle prévue.",
                       "Startup: MiniMad set to Stop (black). The time slot resumes at its next scheduled loop."),
    "stop_attente": ("Stop (noir) en attendant la prochaine boucle prévue.", "Stop (black) while waiting for the next scheduled loop."),
    "attente_grille": ("Prochaine boucle à {h} (boucle {n} sur {total}), à l'heure prévue par le planning.",
                       "Next loop at {h} (loop {n} of {total}), at the time set by the schedule."),
    "fin_plage_stop": ("Fin de la plage « {nom} » : plus de boucle prévue.", "End of time slot “{nom}”: no loop left."),
    "stop_fin": ("Stop : fin de plage, dernière boucle terminée.", "Stop: end of time slot, last loop finished."),
    "stop_interface": ("Stop demandé depuis l'interface.", "Stop requested from the interface."),
    "stop_suspendu": ("Stop demandé depuis l'interface : plage suspendue jusqu'à {h}.",
                      "Stop requested from the interface: time slot suspended until {h}."),
    "reprise_plage": ("Reprise de la plage « {nom} » en cours.", "Resuming time slot “{nom}” in progress."),
    "reprise_pause": ("Play : reprise après la pause.", "Play: resumed after pause."),
    "fin_une_fois": ("Stop : « {nom} » jouée une fois.", "Stop: “{nom}” played once."),
    "continue_manuel": ("Play : la lecture continue jusqu'au Stop.", "Play: playback continues until Stop."),
    "memoire_inconnue": ("Ordre ignoré : mémoire inconnue.", "Order ignored: unknown memory."),
    "pause": ("Pause.", "Pause."),
    "planning_repris": ("Planning repris.", "Schedule resumed."),
    "planning_repris_maintenant": ("Planning repris tout de suite : la plage finira plus tôt.",
                                   "Schedule resumed right away: the slot will end earlier."),
    "sync": ("Demande d'état envoyée au MiniMad (SYNC).", "Status request sent to the MiniMad (SYNC)."),
    "ordre_inconnu": ("Ordre inconnu ignoré : {a}.", "Unknown order ignored: {a}."),
    "ordre_refuse": ("Ordre refusé : {err}", "Order refused: {err}"),
    "bouton": ("Bouton MiniMad : {noms}.", "MiniMad button: {noms}."),
    "bouton_long": ("Bouton MiniMad : {noms} (long).", "MiniMad button: {noms} (long)."),
    "heure_sim": ("(simulation) Heure réglée sur {t}.", "(simulation) Clock set to {t}."),
    "heure_ok": ("Heure réglée depuis le téléphone : {t} (module RTC mis à jour).",
                 "Clock set from the phone: {t} (RTC module updated)."),
    "heure_ko": ("Réglage de l'heure impossible : {err}", "Cannot set the clock: {err}"),
    "redemarrage_sim": ("(simulation) Redémarrage de {nom}.", "(simulation) Restarting {nom}."),
    "redemarre": ("{nom} redémarre.", "{nom} is restarting."),
    "redemarrage_ko": ("Redémarrage de {nom} impossible : {err}", "Cannot restart {nom}: {err}"),
    "extinction": ("Extinction : MiniMad éteint proprement, puis le Raspberry dans 5 s.",
                   "Shutdown: MiniMad shut down cleanly, then the Raspberry in 5 s."),
    "joignable": ("{nom} ({ip}) de nouveau joignable.", "{nom} ({ip}) reachable again."),
    "injoignable": ("{nom} ({ip}) injoignable.", "{nom} ({ip}) unreachable."),
    "premier_retour": ("Premier retour d'état reçu du MiniMad ({hote}).", "First status feedback received from the MiniMad ({hote})."),
    # erreurs de réglages
    "err_nombre": ("{nom} doit être un nombre.", "{nom} must be a number."),
    "err_borne": ("{nom} doit être entre {mini} et {maxi}.", "{nom} must be between {mini} and {maxi}."),
    "err_ip": ("Adresse IP invalide : {ip}.", "Invalid IP address: {ip}."),
    "err_minimad": ("Il faut au moins un MiniMad.", "At least one MiniMad is needed."),
    "err_index_double": ("Deux séquences ont le numéro {i}.", "Two sequences have number {i}."),
    "err_memoire_sequence": ("La mémoire « {nom} » pointe vers une séquence qui n'existe pas.",
                             "Memory “{nom}” points to a sequence that does not exist."),
    "err_heure": ("Heure invalide : {h} (format 17:30).", "Invalid time: {h} (format 17:30)."),
    "err_plage_memoire": ("La plage « {nom} » utilise une mémoire qui n'existe pas.",
                          "Time slot “{nom}” uses a memory that does not exist."),
    "err_plage_mode": ("La plage « {nom} » utilise un mode de lecture qui n'existe pas.",
                       "Time slot “{nom}” uses a playback mode that does not exist."),
    "err_date": ("Date invalide : {d}.", "Invalid date: {d}."),
    "err_jours": ("La plage « {nom} » n'a ni jour ni date.", "Time slot “{nom}” has neither day nor date."),
    "err_langue": ("Langue inconnue.", "Unknown language."),
    # noms des champs dans les erreurs
    "champ_port": ("Le port OSC", "The OSC port"),
    "champ_index": ("Le numéro de séquence", "The sequence number"),
    "champ_duree": ("La durée de « {nom} »", "The duration of “{nom}”"),
    "champ_volume": ("Le volume de « {nom} »", "The volume of “{nom}”"),
    "champ_attente": ("L'attente au démarrage", "The startup wait"),
    "champ_boucles": ("Le nombre de boucles de « {nom} »", "The number of loops of “{nom}”"),
    "champ_pause": ("La pause de « {nom} »", "The pause of “{nom}”"),
}

BOUTONS = {
    "fr": {"red": "Rouge", "yellow": "Jaune", "blue": "Bleu", "up": "Haut", "down": "Bas", "left": "Gauche", "right": "Droite"},
    "en": {"red": "Red", "yellow": "Yellow", "blue": "Blue", "up": "Up", "down": "Down", "left": "Left", "right": "Right"},
}


def t(langue, cle, **valeurs):
    fr, en = TEXTES[cle]
    modele = en if langue == "en" else fr
    try:
        return modele.format(**valeurs)
    except (KeyError, IndexError):
        return modele
