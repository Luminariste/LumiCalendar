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
  let R = {
    nom_installation: "Un oiseau de passage (démo)",
    minimads: [{ nom: "MiniMad", ip: "192.168.0.200" }],
    port_osc: 1111, port_retour: 9000,
    pixlites: [{ nom: "PixLite A à H", ip: "192.168.0.50" }, { nom: "PixLite I à P", ip: "192.168.0.51" }],
    sequences: [
      { index: 0, nom: "Oiseaux, version soir", duree: 418.1, volume: 0.8 },
      { index: 1, nom: "Oiseaux, version douce", duree: 240, volume: 0.55 },
    ],
    mode_export: 3,
    attente_demarrage_minimad: 90, envoyer_volume: true, charger_a_chaque_boucle: false,
    commandes: {
      charger: [["/media_index", "{index}"]], lancer: [["/replay"]], play: [["/play"]], pause: [["/pause"]],
      stop: [["/replay"], ["/pause"]], volume: [["/master_audio_level", "{valeur}"]],
      mode_lecture: [["/playback_mode/{index}"]], eteindre: [["/shutdown", 1]], etat_minimad: [["/refresh_feedback", 1.0]],
    },
    ssh_minimad: "pi",
    plages: [
      { id: "demo", nom: "Démo en cours", jours: [0, 1, 2, 3, 4, 5, 6], date: null, debut: hm(debutDemo), boucles: 12, pause: 0, sequence: 0, mode_lecture: null, active: true, eteint: false },
      { id: "semaine", nom: "Soirée", jours: [0, 1, 2, 3], date: null, debut: "17:30", boucles: 47, pause: 0, sequence: 0, mode_lecture: null, active: true, eteint: false },
      { id: "we", nom: "Week-end", jours: [4, 5], date: null, debut: "18:00", boucles: 12, pause: 0, sequence: 0, mode_lecture: 1, active: true, eteint: false },
      { id: "noel", nom: "Noël", jours: [], date: `${new Date().getFullYear()}-12-24`, debut: "17:30", boucles: 1, pause: 0, sequence: 0, mode_lecture: null, active: true, eteint: true },
    ],
  };
  const evenements = [];
  const noter = (texte, alerte) => { evenements.push({ t: iso(new Date()), texte, alerte: !!alerte }); if (evenements.length > 60) evenements.shift(); };
  const osc = (adresse, ...args) => console.log("MiniMad simulé reçoit :", adresse, ...args);
  let boucle = null, pauseDepuis = null, manuel = null, suspendu = null, plageEnCours = null, chargee = null, stoppe = false;
  const niveaux = {};
  let retour = {};
  const seq = i => R.sequences.find(s => s.index === i);
  const MODES = { 0: { nom: "Séquence en boucle", seul: true, liste: false }, 1: { nom: "Liste en boucle", seul: true, liste: true },
    2: { nom: "Liste en boucle, ordre aléatoire", seul: true, liste: true }, 3: { nom: "Une fois puis noir", seul: false, liste: false },
    4: { nom: "Une fois puis image figée", seul: false, liste: false } };
  const modePlage = p => MODES[p.mode_lecture ?? R.mode_export ?? 3];
  const dureeBoucle = p => modePlage(p).liste ? R.sequences.reduce((t, x) => t + x.duree, 0) : (seq(p.sequence) || { duree: 0 }).duree;

  function fenetres(jour) {
    const plages = R.plages.filter(p => p.active !== false);
    const datees = plages.filter(p => p.date === isoDate(jour));
    const retenues = datees.length ? datees : plages.filter(p => !p.date && p.jours.includes((jour.getDay() + 6) % 7));
    return retenues.filter(p => !p.eteint).map(p => {
      const [h1, m1] = p.debut.split(":").map(Number), n = p.boucles;
      const debut = new Date(jour.getFullYear(), jour.getMonth(), jour.getDate(), h1, m1);
      const fin = new Date(debut.getTime() + (dureeBoucle(p) * n + (n - 1) * (p.pause || 0)) * 1000);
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

  function lancer(s, origine, pause = 0, numero = null, total = null, auto = false, duree = null) {
    if (!auto) {
      if (R.envoyer_volume && s.volume != null && niveaux.volume !== s.volume) {
        osc("/master_audio_level", s.volume); niveaux.volume = s.volume;
        noter(`Volume réglé à ${Math.round(s.volume * 100)} % pour « ${s.nom} ».`);
      }
      if (chargee !== s.index) { osc("/media_index", s.index); chargee = s.index; }
      osc("/replay");
      if (stoppe) { osc("/play"); stoppe = false; }
    }
    pauseDepuis = null;
    const t = Date.now() / 1000;
    boucle = { sequence: s.index, nom: s.nom, debut: t, fin: t + (duree || s.duree), pause, origine, numero, total };
    noter(origine === "manuel" ? `Boucle lancée : « ${s.nom} » (manuel, en continu).` : `Boucle ${numero} sur ${total} : « ${s.nom} ».`);
  }
  function arreter(raison) {
    osc("/replay"); osc("/pause");
    if (plageEnCours) plageEnCours.lancee = false;
    boucle = null; pauseDepuis = null; stoppe = true; noter(`Stop : ${raison}.`);
  }
  function tic() {
    const t = new Date(), ts = t.getTime() / 1000;
    if (suspendu && ts >= suspendu) suspendu = null;
    if (pauseDepuis) return;
    if (boucle && ts < boucle.fin + (boucle.pause || 0)) return;
    boucle = null;
    if (manuel) { const s = seq(manuel.sequence); if (s) return lancer(s, "manuel"); manuel = null; }
    let f = fenetreActive(t);
    if (f && suspendu) return;
    if (f) {
      const p = f.plage, s = seq(p.sequence), cle = iso(f.debut);
      if (!s) return;
      if (!plageEnCours || plageEnCours.cle !== cle) {
        const cycle = dureeBoucle(p) + (p.pause || 0);
        const deja = Math.floor((t - f.debut) / 1000 / cycle);
        plageEnCours = { cle, boucles: p.boucles, jouees: Math.min(deja, p.boucles), terminee: false, lancee: false };
        chargee = null;
        if (p.mode_lecture != null && niveaux.mode_lecture !== p.mode_lecture) {
          osc(`/playback_mode/${p.mode_lecture}`); niveaux.mode_lecture = p.mode_lecture;
          noter(`Mode de lecture du MiniMad : ${MODES[p.mode_lecture].nom}.`);
        }
        if (deja) noter(`Reprise de la plage « ${p.nom} » en cours.`);
      }
      const pc = plageEnCours;
      pc.boucles = p.boucles;
      if (pc.terminee) return;
      if (pc.jouees < pc.boucles && t < f.fin) {
        const auto = modePlage(p).seul && pc.lancee;
        pc.jouees += 1; pc.lancee = true;
        return lancer(s, "planning", p.pause || 0, pc.jouees, pc.boucles, auto, dureeBoucle(p));
      }
      pc.terminee = true;
      return arreter(`fin de la plage « ${p.nom} », dernière boucle terminée`);
    }
    if (plageEnCours) { const pc = plageEnCours; plageEnCours = null; if (!pc.terminee) arreter("fin de plage, dernière boucle terminée"); }
  }

  function etat() {
    const t = new Date(), ts = t.getTime() / 1000, f = fenetreActive(t), p = prochaine(t), pc = plageEnCours;
    const plage = x => x && { debut: iso(x.debut), fin: iso(x.fin), nom: x.plage.nom, sequence: x.plage.sequence, boucles: x.plage.boucles };
    const modeEtat = pauseDepuis ? "pause" : manuel ? "manuel" : suspendu ? "suspendu" : (boucle || (pc && !pc.terminee && f)) ? "planning" : "repos";
    const ref = pauseDepuis || ts;
    return {
      version: "2.2.0 (démo)", simulation: true, moteur_actif: true, horodatage: ts, maintenant: iso(t), mode: modeEtat, pret_dans: 0,
      boucle: boucle && { ...boucle, en_cours: ref < boucle.fin, ecoule: ref - boucle.debut }, pause_depuis: pauseDepuis,
      manuel: manuel && { ...manuel }, suspendu_jusqua: suspendu, plage_en_cours: pc && { ...pc },
      boucles_restantes: pc && !pc.terminee ? Math.max(0, pc.boucles - pc.jouees) : null, stoppe, sequence_chargee: chargee,
      fenetre: plage(f), prochaine: plage(p),
      appareils: [...R.minimads.map(a => ({ ...a, genre: "MiniMad", joignable: true })), ...R.pixlites.map(a => ({ ...a, genre: "PixLite", joignable: true }))],
      systeme: { temperature: 41.2, alimentation: "0x0", uptime: 86400 }, niveaux: { volume: niveaux.volume ?? null },
      evenements: evenements.slice(-40),
      retour_minimad: Object.keys(retour).sort().map(a => ({ adresse: a, ...retour[a] })),
    };
  }

  function ordre(o) {
    const t = new Date(), ts = t.getTime() / 1000;
    switch (o.action) {
      case "play": {
        if (pauseDepuis && boucle && (o.sequence == null || o.sequence === boucle.sequence)) {
          osc("/play"); boucle.fin += ts - pauseDepuis; pauseDepuis = null; noter("Play : reprise après la pause."); break;
        }
        const s = seq(o.sequence); if (!s) break;
        if (boucle && boucle.sequence === s.index && !pauseDepuis) {
          if (boucle.origine === "planning") { manuel = { sequence: s.index }; boucle.origine = "manuel"; noter("Play : la lecture continue en manuel, jusqu'au Stop."); }
          break;
        }
        manuel = { sequence: s.index }; suspendu = null; lancer(s, "manuel"); break;
      }
      case "pause": if (boucle && !pauseDepuis) { osc("/pause"); pauseDepuis = ts; noter("Pause."); } break;
      case "stop": { const f = fenetreActive(t); manuel = null; if (f) suspendu = f.fin.getTime() / 1000; arreter("demandé depuis l'interface" + (f ? `, plage suspendue jusqu'à ${hm(f.fin)}` : "")); break; }
      case "reprendre": suspendu = null; noter("Planning repris."); break;
      case "volume": osc("/master_audio_level", o.valeur); niveaux.volume = o.valeur; noter(`Volume : ${Math.round(o.valeur * 100)} % (manuel).`); break;
      case "boutons": {
        const noms = { red: "Rouge", yellow: "Jaune", blue: "Bleu", up: "Haut", down: "Bas", left: "Gauche", right: "Droite" };
        o.appuis.forEach(b => osc(`/${b}_button`, 1)); o.appuis.slice().reverse().forEach(b => osc(`/${b}_button`, 0));
        noter("Bouton MiniMad : " + o.appuis.map(b => noms[b]).join(" + ") + (o.duree >= 1 ? " (long)" : "") + ".");
        break;
      }
      case "etat_minimad": {
        osc("/refresh_feedback", 1);
        const tt = iso(new Date()), val = v => ({ valeurs: [v], t: tt });
        retour = { "/master_audio_level": val(niveaux.volume ?? 0.8), "/master_luminosity/all": val(1), "/playing": val(boucle && !pauseDepuis ? 1 : 0) };
        if (chargee != null) retour[`/media_index/${chargee}`] = val(1);
        noter("Demande d'état envoyée au MiniMad (SYNC).");
        break;
      }
      case "regler_heure": noter(`(démo) Heure réglée sur ${new Date(o.timestamp * 1000).toLocaleString("fr-FR")}.`); break;
      case "redemarrer_minimad": noter("(démo) Redémarrage du MiniMad."); break;
      case "eteindre": noter("(démo) Extinction : MiniMad puis Raspberry."); break;
    }
    tic();
  }

  noter("Moteur LumiCalendar démarré (démonstration dans le navigateur).");
  tic();
  setInterval(tic, 500);

  const attendre = () => new Promise(r => setTimeout(r, 120));
  window.LUMI_API = {
    async get(chemin) {
      await attendre();
      if (chemin === "/api/etat") return etat();
      if (chemin === "/api/reglages") return clone(R);
      if (chemin === "/api/maj") return { ok: true, message: "(démo) La mise à jour s'installerait ici.", fin: Date.now() / 1000 };
      throw new Error("Page introuvable.");
    },
    async envoyer(methode, chemin, corps) {
      await attendre();
      if (chemin === "/api/commande") { ordre(corps); return { ok: true }; }
      if (chemin === "/api/reglages") {
        for (const p of corps.plages) if (!p.eteint && !corps.sequences.some(s => s.index === p.sequence)) throw new Error(`La plage « ${p.nom} » utilise une séquence qui n'existe pas.`);
        R = clone(corps); noter("Réglages rechargés. Une boucle en cours n'est pas coupée."); return clone(R);
      }
      if (chemin === "/api/maj") return { ok: true };
      throw new Error("Page introuvable.");
    },
  };
})();
