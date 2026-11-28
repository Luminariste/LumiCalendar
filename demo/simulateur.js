// Moteur LumiCalendar simulé dans le navigateur, pour la démonstration sans Raspberry.
// Il reprend la logique du moteur Python (lumicalendar/moteur.py) en version simplifiée.
(function () {
  "use strict";
  const maintenant = () => new Date();
  const pad = n => String(n).padStart(2, "0");
  const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  const isoDate = d => iso(d).slice(0, 10);
  const hm = d => `${pad(d.getHours())}:${pad(d.getMinutes())}`;

  const debutDemo = new Date(Date.now() - 20 * 60000);
  const finDemo = new Date(Date.now() + 75 * 60000);
  let R = {
    nom_installation: "Un oiseau de passage (démo)",
    minimads: [{ nom: "MiniMad", ip: "192.168.0.200" }],
    port_osc: 1111,
    pixlites: [{ nom: "PixLite A à H", ip: "192.168.0.50" }, { nom: "PixLite I à P", ip: "192.168.0.51" }],
    sequences: [
      { index: 1, nom: "Oiseaux, version soir", duree: 418.1, volume: 0.8, luminosite: null },
      { index: 2, nom: "Oiseaux, version douce", duree: 240, volume: 0.55, luminosite: 0.7 },
    ],
    methode_arret: "sequence_noire", sequence_noire: 0, pause_entre_boucles: 0.5,
    attente_demarrage_minimad: 90, envoyer_niveaux: true, charger_a_chaque_boucle: false,
    commandes: {
      charger: [["/media_index", "{index}"]], lancer: [["/replay"]],
      volume: [["/master_audio_level", "{valeur}"]], luminosite: [["/master_luminosity", "{valeur}"]],
      pause: [["/pause"]], eteindre: [["/shutdown", 1]],
    },
    ssh_minimad: "pi",
    plages: [
      { id: "demo", nom: "Démo en cours", jours: [0, 1, 2, 3, 4, 5, 6], date: null, debut: hm(debutDemo), fin: hm(finDemo), sequence: 1, fin_mode: "terminer", active: true, eteint: false },
      { id: "semaine", nom: "Soirée", jours: [0, 1, 2, 3], date: null, debut: "17:30", fin: "23:00", sequence: 1, fin_mode: "terminer", active: true, eteint: false },
      { id: "we", nom: "Week-end", jours: [4, 5], date: null, debut: "18:00", fin: "00:30", sequence: 1, fin_mode: "heure", active: true, eteint: false },
      { id: "noel", nom: "Noël", jours: [], date: `${new Date().getFullYear()}-12-24`, debut: "17:30", fin: "23:00", sequence: 1, fin_mode: "terminer", active: true, eteint: true },
    ],
  };
  const clone = o => JSON.parse(JSON.stringify(o));
  const evenements = [];
  const noter = (texte, alerte) => { evenements.push({ t: iso(maintenant()), texte, alerte: !!alerte }); if (evenements.length > 60) evenements.shift(); };
  const osc = (adresse, ...args) => console.log("MiniMad simulé reçoit :", adresse, ...args);
  let boucle = null, manuel = null, suspendu = null, chargee = null, fenetreLancee = null;
  const niveaux = {};

  function fenetres(jour) {
    const plages = R.plages.filter(p => p.active !== false);
    const datees = plages.filter(p => p.date === isoDate(jour));
    const retenues = datees.length ? datees : plages.filter(p => !p.date && p.jours.includes((jour.getDay() + 6) % 7));
    return retenues.filter(p => !p.eteint).map(p => {
      const [h1, m1] = p.debut.split(":").map(Number), [h2, m2] = p.fin.split(":").map(Number);
      const debut = new Date(jour.getFullYear(), jour.getMonth(), jour.getDate(), h1, m1);
      let fin = new Date(jour.getFullYear(), jour.getMonth(), jour.getDate(), h2, m2);
      if (fin <= debut) fin = new Date(fin.getTime() + 864e5);
      return { debut, fin, plage: p };
    }).sort((a, b) => a.debut - b.debut);
  }
  const jourDecale = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
  function fenetreActive(t) {
    for (const j of [jourDecale(t, -1), jourDecale(t, 0)]) for (const f of fenetres(j)) if (f.debut <= t && t < f.fin) return f;
    return null;
  }
  function prochaine(t) {
    for (let n = 0; n <= 14; n++) for (const f of fenetres(jourDecale(t, n))) if (f.debut > t) return f;
    return null;
  }
  const seq = i => R.sequences.find(s => s.index === i);

  function lancer(s, origine) {
    if (R.envoyer_niveaux) for (const cle of ["volume", "luminosite"]) {
      if (s[cle] != null && niveaux[cle] !== s[cle]) {
        osc(cle === "volume" ? "/master_audio_level" : "/master_luminosity", s[cle]); niveaux[cle] = s[cle];
        noter(`${cle === "volume" ? "Volume" : "Luminosité"} réglé à ${Math.round(s[cle] * 100)} % pour « ${s.nom} ».`);
      }
    }
    if (chargee !== s.index) { osc("/media_index", s.index); chargee = s.index; }
    osc("/replay");
    const t = Date.now() / 1000;
    boucle = { sequence: s.index, nom: s.nom, debut: t, fin: t + s.duree, origine };
    if (origine === "manuel" && manuel && manuel.boucles != null) manuel.boucles -= 1;
    noter(`Boucle lancée : « ${s.nom} » (${origine}).`);
  }
  function arreter(raison) {
    if (R.methode_arret === "sequence_noire") { osc("/media_index", R.sequence_noire); osc("/replay"); chargee = R.sequence_noire; }
    else if (R.methode_arret === "niveaux_a_zero") { osc("/master_luminosity", 0); osc("/master_audio_level", 0); niveaux.volume = 0; niveaux.luminosite = 0; }
    else osc("/pause");
    boucle = null; noter(`Arrêt : ${raison}.`);
  }
  function tic() {
    const t = maintenant(), ts = t.getTime() / 1000;
    if (suspendu && ts >= suspendu) suspendu = null;
    if (boucle && ts < boucle.fin + R.pause_entre_boucles) return;
    boucle = null;
    let cible = null;
    if (manuel) {
      if (manuel.boucles === 0 || (manuel.jusqua && ts >= manuel.jusqua)) { manuel = null; noter("Lecture manuelle terminée : retour au planning."); }
      else cible = { s: manuel.sequence, mode: manuel.jusqua ? "terminer" : "terminer", fin: manuel.jusqua ? new Date(manuel.jusqua * 1000) : null, origine: "manuel" };
    }
    if (!cible) {
      const f = fenetreActive(t);
      if (f && !suspendu) cible = { s: f.plage.sequence, mode: f.plage.fin_mode, fin: f.fin, origine: "planning" };
    }
    if (!cible) { if (fenetreLancee) { fenetreLancee = null; noter("Fin de plage : la dernière boucle est allée au bout."); } return; }
    const s = seq(cible.s); if (!s) return;
    if (cible.mode === "heure" && cible.fin && t.getTime() + s.duree * 1000 > cible.fin.getTime()) return;
    if (cible.origine === "planning" && !fenetreLancee) { fenetreLancee = cible.fin; chargee = null; }
    lancer(s, cible.origine);
  }

  function etat() {
    const t = maintenant(), ts = t.getTime() / 1000, f = fenetreActive(t), p = prochaine(t);
    const plage = x => x && { debut: iso(x.debut), fin: iso(x.fin), nom: x.plage.nom, sequence: x.plage.sequence };
    const mode = manuel ? "manuel" : suspendu ? "suspendu" : (boucle || f) ? "planning" : "repos";
    return {
      version: "2.0.0 (démo)", simulation: true, moteur_actif: true, horodatage: ts, maintenant: iso(t), mode, pret_dans: 0,
      boucle: boucle && { ...boucle, en_cours: ts < boucle.fin }, manuel: manuel && { ...manuel }, suspendu_jusqua: suspendu,
      fenetre: plage(f), prochaine: plage(p),
      appareils: [...R.minimads.map(a => ({ ...a, genre: "MiniMad", joignable: true })), ...R.pixlites.map(a => ({ ...a, genre: "PixLite", joignable: true }))],
      systeme: { temperature: 41.2, alimentation: "0x0", uptime: 86400 }, niveaux: { ...niveaux }, evenements: evenements.slice(-40),
    };
  }

  function ordre(o) {
    const t = maintenant();
    switch (o.action) {
      case "jouer": {
        let jusqua = null;
        if (o.jusqua) { const [h, m] = o.jusqua.split(":").map(Number); let d = new Date(t.getFullYear(), t.getMonth(), t.getDate(), h, m); if (d <= t) d = new Date(d.getTime() + 864e5); jusqua = d.getTime() / 1000; }
        manuel = { sequence: o.sequence, boucles: o.boucles ? +o.boucles : null, jusqua, fin_mode: "terminer" };
        suspendu = null; chargee = null; boucle = null;
        noter("Lecture manuelle demandée : " + (o.boucles ? `${o.boucles} boucle(s)` : o.jusqua ? `jusqu'à ${o.jusqua}` : "en continu") + ".");
        break;
      }
      case "arret": { const f = fenetreActive(t); manuel = null; if (f) suspendu = f.fin.getTime() / 1000; arreter("demandé depuis l'interface" + (f ? `, planning suspendu jusqu'à ${hm(f.fin)}` : "")); break; }
      case "reprendre": suspendu = null; noter("Planning repris."); break;
      case "volume": case "luminosite":
        osc(o.action === "volume" ? "/master_audio_level" : "/master_luminosity", o.valeur); niveaux[o.action] = o.valeur;
        noter(`${o.action === "volume" ? "Volume" : "Luminosité"} : ${Math.round(o.valeur * 100)} % (manuel).`); break;
      case "osc": osc(o.adresse); noter(`Commande manuelle ${o.adresse}.`); break;
      case "regler_heure": noter(`(démo) Heure réglée sur ${new Date(o.timestamp * 1000).toLocaleString("fr-FR")}.`); break;
      case "redemarrer_minimad": noter("(démo) Redémarrage du MiniMad."); break;
      case "eteindre": noter("(démo) Extinction : MiniMad puis Raspberry."); break;
    }
    tic();
  }

  noter("Moteur LumiCalendar démarré (démonstration dans le navigateur).");
  tic();
  setInterval(tic, 500);

  const pause = () => new Promise(r => setTimeout(r, 120));
  window.LUMI_API = {
    async get(chemin) {
      await pause();
      if (chemin === "/api/etat") return etat();
      if (chemin === "/api/reglages") return clone(R);
      if (chemin === "/api/maj") return { ok: true, message: "(démo) La mise à jour s'installerait ici.", fin: Date.now() / 1000 };
      throw new Error("Page introuvable.");
    },
    async envoyer(methode, chemin, corps) {
      await pause();
      if (chemin === "/api/commande") { ordre(corps); return { ok: true }; }
      if (chemin === "/api/reglages") {
        for (const p of corps.plages) if (!p.eteint && !R.sequences.concat(corps.sequences).some(s => s.index === p.sequence)) throw new Error(`La plage « ${p.nom} » utilise une séquence qui n'existe pas.`);
        R = clone(corps); noter("Réglages rechargés. Une boucle en cours n'est pas coupée."); return clone(R);
      }
      if (chemin === "/api/maj") return { ok: true };
      throw new Error("Page introuvable.");
    },
  };
})();
