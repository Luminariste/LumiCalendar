// Moteur LumiCalendar simulé dans le navigateur, pour la démonstration sans Raspberry.
// Il reprend la logique du moteur Python (lumicalendar/moteur.py) en version simplifiée.
(function () {
  "use strict";
  const pad = n => String(n).padStart(2, "0");
  const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  const isoDate = d => iso(d).slice(0, 10);
  const hm = d => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  const clone = o => JSON.parse(JSON.stringify(o));

  const debutDemo = new Date(Date.now() - 16 * 60000);
  let langueNav = "fr";
  try { langueNav = localStorage.getItem("lumi-langue") || ((navigator.language || "fr").startsWith("fr") ? "fr" : "en"); } catch (e) { /* stockage indisponible */ }
  let R = {
    langue: langueNav === "en" ? "en" : "fr",
    nom_installation: "Un oiseau de passage (démo)",
    minimads: [{ nom: "MiniMad", ip: "192.168.0.200" }],
    port_osc: 1111, port_retour: 9000,
    pixlites: [{ nom: "PixLite A à H", ip: "192.168.0.50" }, { nom: "PixLite I à P", ip: "192.168.0.51" }],
    sequences: [
      { index: 0, nom: "Oiseaux", duree: 418.1 },
      { index: 1, nom: "Oiseaux, version douce", duree: 240 },
    ],
    memoires: [
      { id: "fort", nom: "Oiseaux fort", sequence: 0, volume: 1, mode_lecture: 3 },
      { id: "doux", nom: "Oiseaux plus doux", sequence: 0, volume: 0.7, mode_lecture: 3 },
      { id: "nuit", nom: "Version de nuit", sequence: 1, volume: 0.5, mode_lecture: 0 },
    ],
    attente_demarrage_minimad: 90, charger_a_chaque_boucle: false,
    commandes: {
      charger: [["/media_index", "{index}"]], lancer: [["/replay"]], play: [["/play"]], pause: [["/pause"]],
      stop: [["/replay"], ["/pause"]], volume: [["/master_audio_level", "{valeur}"]],
      mode_lecture: [["/playback_mode/{index}"]], eteindre: [["/shutdown", 1]], etat_minimad: [["/refresh_feedback", 1.0]],
    },
    ssh_minimad: "pi",
    plages: [
      { id: "demo", nom: "Démo en cours", jours: [0, 1, 2, 3, 4, 5, 6], date: null, debut: hm(debutDemo), boucles: 12, pause: 0, memoire: "fort", active: true, eteint: false },
      { id: "soir", nom: "Début de soirée", jours: [0, 1, 2, 3], date: null, debut: "20:00", boucles: 8, pause: 0, memoire: "fort", active: true, eteint: false },
      { id: "tard", nom: "Après 21 h", jours: [0, 1, 2, 3], date: null, debut: "21:00", boucles: 17, pause: 0, memoire: "doux", active: true, eteint: false },
      { id: "we", nom: "Week-end", jours: [4, 5, 6], date: null, debut: "18:00", boucles: 20, pause: 5, memoire: "nuit", active: false, eteint: false },
      { id: "noel", nom: "Noël", jours: [], date: `${new Date().getFullYear()}-12-24`, debut: "17:30", boucles: 1, pause: 0, memoire: "fort", active: true, eteint: true },
    ],
  };
  const MODES = { 0: { nom: "Play media in loop", seul: true, liste: false }, 1: { nom: "Repeat media list", seul: true, liste: true },
    2: { nom: "Repeat media list randomly", seul: true, liste: true }, 3: { nom: "Play media once and blackout", seul: false, liste: false },
    4: { nom: "Play media once and freeze", seul: false, liste: false } };
  const TXT = {
    demarre: ["Moteur LumiCalendar démarré (démonstration dans le navigateur).", "LumiCalendar engine started (demo in the browser)."],
    volume_memoire: ["Volume {pct} % pour « {nom} ».", "Volume {pct}% for “{nom}”."],
    volume_manuel: ["Volume : {pct} % (manuel).", "Volume: {pct}% (manual)."],
    mode_envoye: ["Mode de lecture envoyé au MiniMad : {mode}.", "Playback mode sent to the MiniMad: {mode}."],
    boucle_manuel: ["Play : « {nom} ».", "Play: “{nom}”."],
    fin_une_fois: ["Stop : « {nom} » jouée une fois.", "Stop: “{nom}” played once."],
    boucle_n: ["Boucle {n} sur {total} : « {nom} ».", "Loop {n} of {total}: “{nom}”."],
    stop_fin_plage: ["Stop : fin de la plage « {nom} », dernière boucle terminée.", "Stop: end of time slot “{nom}”, last loop finished."],
    stop_attente: ["Stop (noir) en attendant la prochaine boucle prévue.", "Stop (black) while waiting for the next scheduled loop."],
    attente_grille: ["Prochaine boucle à {h} (boucle {n} sur {total}), à l'heure prévue par le planning.", "Next loop at {h} (loop {n} of {total}), at the time set by the schedule."],
    fin_plage_stop: ["Fin de la plage « {nom} » : plus de boucle prévue.", "End of time slot “{nom}”: no loop left."],
    stop_fin: ["Stop : fin de plage, dernière boucle terminée.", "Stop: end of time slot, last loop finished."],
    stop_interface: ["Stop demandé depuis l'interface.", "Stop requested from the interface."],
    stop_fin_boucle_prevu: ["Stop prévu à la fin de la boucle « {nom} » ({h}).", "Stop planned at the end of the loop “{nom}” ({h})."],
    stop_fin_boucle_annule: ["Arrêt en fin de boucle annulé.", "Stop at end of loop cancelled."],
    stop_fin_boucle: ["Stop : boucle « {nom} » terminée.", "Stop: loop “{nom}” finished."],
    stop_fin_boucle_suspendu: ["Stop : boucle « {nom} » terminée, plage suspendue jusqu'à {h}.", "Stop: loop “{nom}” finished, time slot suspended until {h}."],
    stop_interface_suspendu: ["Stop demandé depuis l'interface : plage suspendue jusqu'à {h}.", "Stop requested from the interface: time slot suspended until {h}."],
    reprise_plage: ["Reprise de la plage « {nom} » en cours.", "Resuming time slot “{nom}” in progress."],
    reprise_pause: ["Play : reprise après la pause.", "Play: resumed after pause."],
    continue_manuel: ["Play : la lecture continue jusqu'au Stop.", "Play: playback continues until Stop."],
    pause: ["Pause.", "Pause."],
    planning_repris: ["Planning repris.", "Schedule resumed."],
    planning_repris_maintenant: ["Planning repris tout de suite : la plage finira plus tôt.", "Schedule resumed right away: the slot will end earlier."],
    sync: ["Demande d'état envoyée au MiniMad (SYNC).", "Status request sent to the MiniMad (SYNC)."],
    bouton: ["Bouton MiniMad : {noms}.", "MiniMad button: {noms}."],
    bouton_long: ["Bouton MiniMad : {noms} (long).", "MiniMad button: {noms} (long)."],
    heure: ["(démo) Heure réglée sur {t}.", "(demo) Clock set to {t}."],
    redemarrage: ["(démo) Redémarrage du MiniMad.", "(demo) Restarting the MiniMad."],
    extinction: ["(démo) Extinction : MiniMad puis Raspberry.", "(demo) Shutdown: MiniMad then Raspberry."],
    reglages_recharges: ["Réglages rechargés. Une boucle en cours n'est pas coupée.", "Settings reloaded. A loop in progress is not cut."],
    mac_debut: ["Mode Mac : planning suspendu, MiniMad en Stop, coupure de son Art-Net…", "Mac mode: schedule suspended, MiniMad stopped, cutting its Art-Net…"],
    mac_coupe: ["(démo) Art-Net de {nom} coupé : seul le Mac pilote les lumières.", "(demo) {nom} Art-Net cut: only the Mac drives the lights."],
    mac_rendu: ["(démo) Art-Net de {nom} rétabli.", "(demo) {nom} Art-Net restored."],
    mac_fin: ["Fin du mode Mac : Stop (noir), puis le planning reprend à sa prochaine boucle prévue.", "Mac mode over: Stop (black), then the schedule resumes at its next scheduled loop."],
    mac_prolonge: ["Mode Mac prolongé jusqu'à {h}.", "Mac mode extended until {h}."],
    mac_ignore: ["Mode Mac en cours : ordre ignoré. Rends d'abord la main au MiniMad.", "Mac mode on: order ignored. Hand back to the MiniMad first."],
    stop_demarrage: ["Stop (noir). La plage reprend à sa prochaine boucle prévue.", "Stop (black). The time slot resumes at its next scheduled loop."],
    err_memoire: ["La plage « {nom} » utilise une mémoire qui n'existe pas.", "Time slot “{nom}” uses a memory that does not exist."],
  };
  const BOUTONS = { fr: { red: "Rouge", yellow: "Jaune", blue: "Bleu", up: "Haut", down: "Bas", left: "Gauche", right: "Droite" },
    en: { red: "Red", yellow: "Yellow", blue: "Blue", up: "Up", down: "Down", left: "Left", right: "Right" } };
  const tx = (cle, p = {}) => { let s = TXT[cle][R.langue === "en" ? 1 : 0]; for (const k in p) s = s.split("{" + k + "}").join(p[k]); return s; };
  const TOLERANCE = 5;
  const evenements = [];
  const noter = (cle, p, alerte) => { evenements.push({ t: iso(new Date()), texte: tx(cle, p), alerte: !!alerte }); if (evenements.length > 60) evenements.shift(); };
  const osc = (adresse, ...args) => console.log("MiniMad simulé reçoit :", adresse, ...args);
  let boucle = null, pauseDepuis = null, manuel = null, suspendu = null, plageEnCours = null, chargee = null, stoppe = false;
  let toutDeSuite = false;
  let modeMac = null; // { depuis, jusqua, minimads, fin_en_cours }
  const DUREE_MAC = 4 * 3600;
  const niveaux = { mode_lecture: 3, volume: 1 };
  let retour = {};
  const seq = i => R.sequences.find(s => s.index === i);
  const mem = id => R.memoires.find(m => m.id === id);
  const modeDe = p => (mem(p.memoire) || {}).mode_lecture ?? 3;
  const dureeBoucle = (memId, mode) => MODES[mode]?.liste ? R.sequences.reduce((t, x) => t + x.duree, 0) : (seq((mem(memId) || {}).sequence) || { duree: 0 }).duree;

  function fenetres(jour) {
    const plages = R.plages.filter(p => p.active !== false);
    const datees = plages.filter(p => p.date === isoDate(jour));
    const retenues = datees.length ? datees : plages.filter(p => !p.date && p.jours.includes((jour.getDay() + 6) % 7));
    return retenues.filter(p => !p.eteint).map(p => {
      const [h1, m1] = p.debut.split(":").map(Number), n = p.boucles;
      const debut = new Date(jour.getFullYear(), jour.getMonth(), jour.getDate(), h1, m1);
      const fin = new Date(debut.getTime() + (dureeBoucle(p.memoire, modeDe(p)) * n + (n - 1) * (p.pause || 0)) * 1000);
      return { debut, fin, plage: p };
    }).sort((a, b) => a.debut - b.debut);
  }
  const jourDecale = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
  function fenetreActive(t) {
    for (const j of [-2, -1, 0]) for (const f of fenetres(jourDecale(t, j))) if (f.debut <= t && t < f.fin) return f;
    return null;
  }
  function prochaine(t) {
    for (let n = 0; n <= 14; n++) for (const f of fenetres(jourDecale(t, n))) if (f.debut > t) return f;
    return null;
  }
  function appliquerMode(i) {
    if (i == null || niveaux.mode_lecture === i) return;
    osc(`/playback_mode/${i}`); niveaux.mode_lecture = i; noter("mode_envoye", { mode: `${i} · ${MODES[i].nom}` });
  }

  function lancer(m, origine, pause = 0, numero = null, total = null, auto = false, duree = null) {
    const s = seq(m.sequence);
    if (!auto) {
      if (m.volume != null && niveaux.volume !== m.volume) {
        osc("/master_audio_level", m.volume); niveaux.volume = m.volume;
        noter("volume_memoire", { pct: Math.round(m.volume * 100), nom: m.nom });
      }
      if (chargee !== s.index) { osc("/media_index", s.index); chargee = s.index; }
      osc("/replay");
      if (stoppe) { osc("/play"); stoppe = false; }
    }
    pauseDepuis = null;
    const t = Date.now() / 1000;
    boucle = { memoire: m.id, sequence: s.index, nom: m.nom, debut: t, fin: t + (duree || s.duree), pause, origine, numero, total };
    noter(origine === "manuel" ? "boucle_manuel" : "boucle_n", { nom: m.nom, n: numero, total });
  }
  function arreter(cle, p) {
    osc("/replay"); osc("/pause");
    if (plageEnCours) plageEnCours.lancee = false;
    boucle = null; pauseDepuis = null; stoppe = true; noter(cle, p);
  }
  function quitterMac() {
    modeMac.fin_en_cours = true;
    setTimeout(() => {
      R.minimads.forEach(m => noter("mac_rendu", { nom: m.nom }));
      modeMac = null; manuel = null; suspendu = null; boucle = null; pauseDepuis = null; chargee = null;
      if (plageEnCours) plageEnCours.attente = null;
      noter("mac_fin"); arreter("stop_demarrage"); tic();
    }, 900);
  }
  function stopComplet(cle, p = {}) {
    const f = fenetreActive(new Date()); manuel = null;
    if (f) { suspendu = f.fin.getTime() / 1000; arreter(cle + "_suspendu", { ...p, h: hm(f.fin) }); } else arreter(cle, p);
  }
  function tic() {
    const t = new Date(), ts = t.getTime() / 1000;
    if (suspendu && ts >= suspendu) suspendu = null;
    if (modeMac) { if (ts >= modeMac.jusqua && !modeMac.fin_en_cours) quitterMac(); return; }
    if (pauseDepuis) return;
    if (boucle && boucle.stop_apres && ts >= boucle.fin) return stopComplet("stop_fin_boucle", { nom: boucle.nom });
    if (boucle && ts < boucle.fin + (boucle.pause || 0)) return;
    boucle = null;
    if (manuel) {
      const m = mem(manuel.memoire);
      if (m && seq(m.sequence)) {
        const md = MODES[niveaux.mode_lecture];
        if (manuel.lance && md && !md.seul) { manuel = null; return arreter("fin_une_fois", { nom: m.nom }); }
        const auto = md?.seul && manuel.lance && MODES[manuel.mode_lance]?.seul; manuel.lance = true; manuel.mode_lance = niveaux.mode_lecture;
        return lancer(m, "manuel", 0, null, null, auto, dureeBoucle(m.id, niveaux.mode_lecture));
      }
      manuel = null;
    }
    const f = fenetreActive(t);
    if (f && suspendu) return;
    if (f) {
      const p = f.plage, m = mem(p.memoire), cle = iso(f.debut);
      if (!m || !seq(m.sequence)) return;
      if (!plageEnCours || plageEnCours.cle !== cle) {
        plageEnCours = { cle, boucles: p.boucles, jouees: 0, terminee: false, lancee: false, origine: f.debut.getTime() / 1000, attente: null };
        chargee = null;
        appliquerMode(modeDe(p));
        if (ts - plageEnCours.origine > TOLERANCE) noter("reprise_plage", { nom: p.nom });
      }
      const pc = plageEnCours;
      pc.boucles = p.boucles;
      if (pc.terminee) return;
      // Grille fixe : les boucles partent à début + n × (durée + pause), jamais entre deux.
      const duree = dureeBoucle(p.memoire, modeDe(p)), cycle = duree + (p.pause || 0), ecoule = ts - pc.origine;
      let n = cycle > 0 ? Math.floor(ecoule / cycle) : 0;
      if (ecoule - n * cycle > TOLERANCE) n += 1;
      if (n >= pc.boucles) { pc.terminee = true; pc.attente = null; return stoppe ? noter("fin_plage_stop", { nom: p.nom }) : arreter("stop_fin_plage", { nom: p.nom }); }
      let depart = pc.origine + n * cycle;
      if (toutDeSuite) { toutDeSuite = false; if (ts < depart) { pc.origine -= depart - ts; depart = ts; } }
      if (ts < depart) {
        if (pc.attente !== n) {
          pc.attente = n;
          if (!stoppe) arreter("stop_attente");
          noter("attente_grille", { h: new Date(depart * 1000).toLocaleTimeString(R.langue === "en" ? "en-GB" : "fr-FR"), n: n + 1, total: pc.boucles });
        }
        pc.depart_prevu = depart; return;
      }
      const auto = MODES[modeDe(p)].seul && pc.lancee && pc.derniere === n - 1;
      appliquerMode(modeDe(p));
      Object.assign(pc, { jouees: n + 1, lancee: true, derniere: n, attente: null, depart_prevu: null });
      return lancer(m, "planning", p.pause || 0, n + 1, pc.boucles, auto, duree);
    }
    if (plageEnCours) { const pc = plageEnCours; plageEnCours = null; if (!pc.terminee) arreter("stop_fin"); }
  }

  function prochainDepart(f, ts) {
    const p = f.plage, pc = plageEnCours && plageEnCours.cle === iso(f.debut) ? plageEnCours : null;
    const origine = pc ? pc.origine : f.debut.getTime() / 1000, cycle = dureeBoucle(p.memoire, modeDe(p)) + (p.pause || 0);
    if (cycle <= 0) return null;
    const ecoule = ts - origine; let n = Math.floor(ecoule / cycle); if (ecoule - n * cycle > TOLERANCE) n += 1;
    return n >= p.boucles ? null : { n: n + 1, total: p.boucles, depart: origine + n * cycle };
  }
  function etat() {
    const t = new Date(), ts = t.getTime() / 1000, f = fenetreActive(t), p = prochaine(t), pc = plageEnCours;
    const plage = x => x && { debut: iso(x.debut), fin: iso(x.fin), nom: x.plage.nom, memoire: x.plage.memoire,
      nom_memoire: (mem(x.plage.memoire) || {}).nom, mode_lecture: modeDe(x.plage), boucles: x.plage.boucles };
    const modeEtat = modeMac ? "mode_mac" : pauseDepuis ? "pause" : manuel ? "manuel" : suspendu ? "suspendu" : (!boucle && pc && !pc.terminee && f && pc.attente != null) ? "attente_boucle" : (boucle || (pc && !pc.terminee && f)) ? "planning" : "repos";
    const ref = pauseDepuis || ts;
    return {
      acces: { verrou: !!acces, ouvert: !acces || ouvert, planning_modifiable: acces ? acces.planning_modifiable : true },
      version: "2.8.1 (démo)", simulation: true, moteur_actif: true, horodatage: ts, maintenant: iso(t), mode: modeEtat, pret_dans: 0,
      boucle: boucle && { ...boucle, en_cours: ref < boucle.fin, ecoule: ref - boucle.debut }, pause_depuis: pauseDepuis,
      manuel: manuel && { ...manuel }, suspendu_jusqua: suspendu, plage_en_cours: pc && { ...pc },
      mode_mac: modeMac && { ...modeMac, minimads: modeMac.minimads.slice() },
      boucles_restantes: pc && !pc.terminee ? Math.max(0, pc.boucles - pc.jouees) : null, stoppe, sequence_chargee: chargee,
      fenetre: plage(f), prochaine: plage(p), reprise_prevue: (f && modeEtat === "suspendu") ? prochainDepart(f, ts) : null,
      appareils: [...R.minimads.map(a => ({ ...a, genre: "MiniMad", joignable: true })), ...R.pixlites.map(a => ({ ...a, genre: "PixLite", joignable: true }))],
      systeme: { temperature: 41.2, alimentation: "0x0", uptime: 86400 }, niveaux: { volume: niveaux.volume ?? null, mode_lecture: niveaux.mode_lecture ?? null },
      evenements: evenements.slice(-40),
      retour_minimad: Object.keys(retour).sort().map(a => ({ adresse: a, ...retour[a] })),
    };
  }

  function ordre(o) {
    const t = new Date(), ts = t.getTime() / 1000;
    if (modeMac && ["play", "pause", "stop", "stop_fin_boucle", "reprendre", "boutons", "redemarrer_minimad"].includes(o.action)) { noter("mac_ignore", {}, true); return; }
    switch (o.action) {
      case "mode_mac": {
        if (modeMac) break;
        manuel = null; arreter("mac_debut");
        modeMac = { depuis: ts, jusqua: ts + DUREE_MAC, minimads: [], fin_en_cours: false };
        setTimeout(() => { if (!modeMac) return; modeMac.minimads = R.minimads.map(m => ({ nom: m.nom, ok: true, erreur: null })); R.minimads.forEach(m => noter("mac_coupe", { nom: m.nom })); }, 900);
        break;
      }
      case "mode_mac_prolonger": if (modeMac) { modeMac.jusqua = ts + DUREE_MAC; noter("mac_prolonge", { h: hm(new Date(modeMac.jusqua * 1000)) }); } break;
      case "mode_mac_fin": if (modeMac && !modeMac.fin_en_cours) quitterMac(); break;
      case "play": {
        if (boucle) delete boucle.stop_apres;
        if (pauseDepuis && boucle && (o.memoire == null || o.memoire === boucle.memoire)) {
          osc("/play"); boucle.fin += ts - pauseDepuis; if (plageEnCours && boucle.origine === "planning") plageEnCours.origine += ts - pauseDepuis; pauseDepuis = null; noter("reprise_pause"); break;
        }
        const m = mem(o.memoire); if (!m) break;
        const mode = MODES[o.mode] ? o.mode : null;
        if (boucle && boucle.memoire === m.id && !pauseDepuis) {
          const avant = niveaux.mode_lecture; appliquerMode(mode);
          if (boucle.origine === "planning") { manuel = { memoire: m.id, lance: true, mode_lance: avant }; boucle.origine = "manuel"; noter("continue_manuel"); }
          break;
        }
        appliquerMode(mode);
        manuel = { memoire: m.id, lance: false }; suspendu = null; boucle = null; pauseDepuis = null; break;
      }
      case "pause": if (boucle && !pauseDepuis) { osc("/pause"); pauseDepuis = ts; noter("pause"); } break;
      case "stop": stopComplet("stop_interface"); break;
      case "stop_fin_boucle": {
        if (!boucle) break;
        if (o.annuler) { if (boucle.stop_apres) { delete boucle.stop_apres; noter("stop_fin_boucle_annule"); } break; }
        if (!boucle.stop_apres) { boucle.stop_apres = true; noter("stop_fin_boucle_prevu", { nom: boucle.nom, h: new Date(boucle.fin * 1000).toLocaleTimeString(R.langue === "en" ? "en-GB" : "fr-FR") }); }
        break;
      }
      case "reprendre": suspendu = null; toutDeSuite = !!o.maintenant; noter(toutDeSuite ? "planning_repris_maintenant" : "planning_repris"); break;
      case "volume": osc("/master_audio_level", o.valeur); niveaux.volume = o.valeur; noter("volume_manuel", { pct: Math.round(o.valeur * 100) }); break;
      case "boutons": {
        const noms = BOUTONS[R.langue] || BOUTONS.fr;
        o.appuis.forEach(b => osc(`/${b}_button`, 1)); o.appuis.slice().reverse().forEach(b => osc(`/${b}_button`, 0));
        noter(o.duree >= 1 ? "bouton_long" : "bouton", { noms: o.appuis.map(b => noms[b]).join(" + ") });
        break;
      }
      case "etat_minimad": {
        osc("/refresh_feedback", 1);
        const tt = iso(new Date()), val = v => ({ valeurs: [v], t: tt });
        retour = { "/master_audio_level": val(niveaux.volume ?? 0.8), "/master_luminosity/all": val(1), "/playing": val(boucle && !pauseDepuis ? 1 : 0) };
        if (chargee != null) retour[`/media_index/${chargee}`] = val(1);
        noter("sync");
        break;
      }
      case "regler_heure": noter("heure", { t: new Date(o.timestamp * 1000).toLocaleString(R.langue === "en" ? "en-GB" : "fr-FR") }); break;
      case "redemarrer_minimad": noter("redemarrage"); break;
      case "eteindre": noter("extinction"); break;
    }
    tic();
  }

  // Démo : on fait comme si le moteur tournait déjà, avec la boucle en cours sur la grille de la plage.
  tic();
  (function amorcer() {
    const f = fenetreActive(new Date()), pc = plageEnCours;
    evenements.length = 0; noter("demarre");
    if (!f || !pc || pc.attente == null || pc.attente < 1) return;
    const p = f.plage, n = pc.attente - 1, duree = dureeBoucle(p.memoire, modeDe(p)), d = pc.origine + n * (duree + (p.pause || 0));
    stoppe = false;
    lancer(mem(p.memoire), "planning", p.pause || 0, n + 1, pc.boucles, false, duree);
    boucle.debut = d; boucle.fin = d + duree;
    Object.assign(pc, { jouees: n + 1, lancee: true, derniere: n, attente: null, depart_prevu: null });
  })();
  setInterval(tic, 500);

  // Mode régisseur simulé : un seul appareil, le code reste dans la page.
  let acces = null, ouvert = false;
  const refus = (cle) => { const e = new Error(R.langue === "en" ? (cle === "faux" ? "Wrong code." : "Locked: enter the code.") : (cle === "faux" ? "Code incorrect." : "Verrouillé : entre le code.")); return e; };
  const attendre = () => new Promise(r => setTimeout(r, 120));
  window.LUMI_API = {
    async get(chemin) {
      await attendre();
      if (chemin === "/api/etat") return etat();
      if (chemin === "/api/reglages") return clone(R);
      if (chemin === "/api/maj") return { ok: true, message: R.langue === "en" ? "(demo) The update would be installed here." : "(démo) La mise à jour s'installerait ici.", fin: Date.now() / 1000 };
      throw new Error("Page introuvable.");
    },
    async envoyer(methode, chemin, corps) {
      await attendre();
      if (chemin === "/api/deverrouiller") { if (acces && corps.code !== acces.code) throw refus("faux"); ouvert = true; return { jeton: "demo" }; }
      if (chemin === "/api/verrouiller") { ouvert = false; return { ok: true }; }
      if (chemin === "/api/code") {
        if (acces && !ouvert) throw refus();
        if (corps.code == null) { if (acces) acces.planning_modifiable = corps.planning_modifiable !== false; return { ok: true }; }
        acces = corps.code ? { code: corps.code, planning_modifiable: corps.planning_modifiable !== false } : null; ouvert = !!acces;
        return { ok: true, jeton: acces ? "demo" : null };
      }
      const regisseur = acces && !ouvert;
      if (chemin === "/api/commande") {
        if (regisseur && !["play", "pause", "stop", "stop_fin_boucle", "reprendre", "volume", "etat_minimad"].includes(corps.action)) throw refus();
        ordre(corps); return { ok: true };
      }
      if (regisseur && chemin !== "/api/reglages") throw refus();
      if (chemin === "/api/reglages") {
        for (const p of corps.plages) if (!p.eteint && !corps.memoires.some(m => m.id === p.memoire)) {
          let s = TXT.err_memoire[corps.langue === "en" ? 1 : 0]; throw new Error(s.split("{nom}").join(p.nom));
        }
        if (regisseur) {
          const vol = {}; corps.memoires.forEach(m => { vol[m.id] = m.volume; });
          R = { ...clone(R), memoires: R.memoires.map(m => ({ ...m, volume: vol[m.id] ?? m.volume })) };
          if (acces.planning_modifiable) R.plages = clone(corps.plages);
        }
        else R = clone(corps);
        noter("reglages_recharges"); return clone(R);
      }
      if (chemin === "/api/maj") return { ok: true };
      throw new Error("Page introuvable.");
    },
  };
})();
