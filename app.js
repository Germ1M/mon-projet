
"use strict";

// ------------------------------------------------------------------
// Utilitaires
// ------------------------------------------------------------------

const STORE_KEY = "nazisme-tutor-v2";
const SELF_LABELS = ["😕 Non su", "🤔 Approximatif", "😃 Acquis"];
const SELF_COLORS = ["#dc2626", "#f59e0b", "#16a34a"];

function $(sel, root) { return (root || document).querySelector(sel); }
function esc(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }

function loadStore() {
  try { const raw = localStorage.getItem(STORE_KEY); if (raw) return JSON.parse(raw); } catch (e) {}
  return { sessions: [], sujets: [] };
}
function saveStore() { try { localStorage.setItem(STORE_KEY, JSON.stringify(state.store)); } catch (e) {} }

function dayKey(d) { const x = d || new Date(); return x.getFullYear() + "-" + String(x.getMonth() + 1).padStart(2, "0") + "-" + String(x.getDate()).padStart(2, "0"); }

// PRNG déterministe par date : la sélection du jour change chaque jour
function seedFromDate(d) {
  const s = dayKey(d);
  let h = 1779033703;
  for (let i = 0; i < s.length; i++) { h = Math.imul(h ^ s.charCodeAt(i), 3432918353); h = (h << 13) | (h >>> 19); }
  return h >>> 0;
}
function mulberry32(a) {
  return function () {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ------------------------------------------------------------------
// État global
// ------------------------------------------------------------------

const state = {
  store: loadStore(),
  tab: "quiz",
  quiz: null,      // session en cours { queue, idx, results, mode, theme, kind, done }
  sujetId: null,   // sujet sélectionné
};

// ------------------------------------------------------------------
// Sélection du jour (varie chaque jour, tient compte des erreurs passées)
// ------------------------------------------------------------------

function missCount(qid) {
  let n = 0;
  state.store.sessions.forEach(s => (s.results || []).forEach(r => { if (r.qid === qid && r.correct === false) n++; }));
  return n;
}

function dailySelection(d) {
  const rnd = mulberry32(seedFromDate(d));
  const qs = BANK.questions.slice();
  // pondération : les questions déjà manquées passent devant, puis tirage
  const weighted = [];
  qs.forEach(q => { const m = missCount(q.id); const w = 1 + m * 2; for (let i = 0; i < w; i++) weighted.push(q); });
  const picked = [];
  const seen = {};
  let guard = 0;
  while (picked.length < Math.min(8, qs.length) && guard < 500) {
    guard++;
    const q = weighted[Math.floor(rnd() * weighted.length)];
    if (!seen[q.id]) { seen[q.id] = true; picked.push(q); }
  }
  // ordre : tirage déterministe du jour
  const ordered = picked.slice().sort((a, b) => rnd() - rnd());
  const sujet = BANK.sujets[Math.floor(rnd() * BANK.sujets.length)];
  return { questions: ordered, sujetId: sujet.id };
}

// ------------------------------------------------------------------
// Onglet Interrogation
// ------------------------------------------------------------------

function startQuiz(questions, mode, theme, kind) {
  state.quiz = { queue: questions, idx: 0, results: [], mode: mode, theme: theme, kind: kind, picked: null, revealed: false };
  renderQuiz();
}

function startDaily() {
  const d = dailySelection(new Date());
  startQuiz(d.questions, "DAILY", "ALL", "MIX");
}

function quizPickThemeQuestions(theme, kind, count) {
  let pool = BANK.questions.filter(q => (theme === "ALL" || q.theme === theme) && (kind === "ALL" || q.kind === kind));
  pool = pool.slice().sort(() => Math.random() - 0.5);
  return pool.slice(0, Math.min(count, pool.length));
}

function answerQCM(i) {
  const qz = state.quiz; if (!qz || qz.revealed) return;
  const q = qz.queue[qz.idx];
  qz.picked = i;
  qz.revealed = true;
  qz.results.push({ qid: q.id, correct: i === q.answer, picked: q.options[i], self: null });
  renderQuiz();
}

function revealOpen() {
  const qz = state.quiz; if (!qz || qz.revealed) return;
  qz.revealed = true;
  const typed = ($("#open-answer") && $("#open-answer").value) || "";
  qz.results.push({ qid: qz.queue[qz.idx].id, correct: null, self: null, answer: typed.trim() });
  renderQuiz();
}

function selfEval(v) {
  const qz = state.quiz; if (!qz) return;
  const last = qz.results[qz.results.length - 1];
  if (last) { last.correct = v === 2; last.self = v; }
  nextQuestion();
}

function nextQuestion() {
  const qz = state.quiz; if (!qz) return;
  qz.picked = null; qz.revealed = false;
  if (qz.idx + 1 >= qz.queue.length) {
    const score = qz.results.filter(r => r.correct === true).length;
    state.store.sessions.push({
      id: "s" + Date.now() + Math.floor(Math.random() * 9999),
      dateISO: new Date().toISOString(),
      mode: qz.mode, theme: qz.theme, kind: qz.kind,
      results: qz.results, score: score, total: qz.queue.length,
    });
    saveStore();
    qz.done = true;
  } else {
    qz.idx++;
  }
  renderQuiz();
}

function encouragingMsg(pct) {
  if (pct >= 90) return "🌟 Excellent ! Tu maîtrises cette série. On peut monter en difficulté avec les sujets de réflexion.";
  if (pct >= 75) return "💪 Très bon score. Consolidation ciblée sur les chapitres en orange et ce sera parfait.";
  if (pct >= 50) return "📈 Des progrès nets mais des dates encore fragiles : refais cette série dans 2 jours.";
  return "🎯 Premier passage : les erreurs sont normales, elles ciblent tes révisions. Relis la fiche puis recommence !";
}

function renderQuizSetup() {
  const d = dailySelection(new Date());
  const today = new Date().toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" });
  const doneToday = state.store.sessions.some(s => s.mode === "DAILY" && s.dateISO.slice(0, 10) === dayKey());
  let html = `
    <div class="card highlight">
      <div class="card-title">🌟 Sélection du jour — ${esc(today)}</div>
      <p class="muted">8 questions et un sujet de réflexion renouvelés chaque jour, choisis dans la banque en tenant compte de tes erreurs passées.</p>
      <p class="muted">✍️ Sujet du jour : ${esc(BANK.sujets.find(s => s.id === d.sujetId).emoji + " " + BANK.sujets.find(s => s.id === d.sujetId).title)}</p>
      <button class="btn primary" data-act="daily">${doneToday ? "🔁 Refaire la sélection du jour" : "🚀 Commencer la sélection du jour"}</button>
      ${doneToday ? '<p class="muted small">✅ Sélection du jour déjà validée, bravo !</p>' : ""}
    </div>
    <div class="card">
      <div class="card-title">🎛️ Mode libre</div>
      <div class="field"><label>📗 Chapitre</label>
        <div class="chips" id="theme-chips">
          <button class="chip active" data-type="theme" data-val="ALL">Tout le cours</button>
          ${Object.keys(BANK.themes).map(k => `<button class="chip" data-type="theme" data-val="${k}">${BANK.themes[k].short}</button>`).join("")}
        </div>
      </div>
      <div class="field"><label>🎲 Type de questions</label>
        <div class="chips" id="kind-chips">
          <button class="chip active" data-type="kind" data-val="ALL">Mélange</button>
          <button class="chip" data-type="kind" data-val="date">🗓️ Dates</button>
          <button class="chip" data-type="kind" data-val="citation">💬 Citations</button>
          <button class="chip" data-type="kind" data-val="notion">🧠 Notions</button>
        </div>
      </div>
      <div class="field"><label>#️⃣ Nombre de questions</label>
        <div class="chips">
          ${[5, 8, 12, 32].map(n => `<button class="chip" data-type="count" data-val="${n}">${n === 32 ? "Tout (32)" : n}</button>`).join("")}
        </div>
      </div>
      <button class="btn primary" data-act="free">🎲 Lancer l'interrogation</button>
    </div>`;
  $("#view").innerHTML = html;
  state.freeSel = state.freeSel || { theme: "ALL", kind: "ALL", count: 8 };
  // re-synchroniser les chips actives
  $("#view").querySelectorAll(".chip").forEach(c => {
    const t = c.dataset.type;
    if (t && state.freeSel[t] !== undefined) {
      const isCount = t === "count";
      c.classList.toggle("active", isCount ? +c.dataset.val === state.freeSel.count : c.dataset.val === state.freeSel[t]);
    }
  });
}

function renderQuizRun() {
  const qz = state.quiz;
  const q = qz.queue[qz.idx];
  const t = BANK.themes[q.theme];
  if (qz.done) { renderQuizDone(); return; }
  let body = `
    <div class="row between"><span class="muted">Question ${qz.idx + 1} / ${qz.queue.length}</span>
      <span class="badge" style="background:${t.color}22;color:${t.color}">${t.short} · ${q.kind}</span></div>
    <div class="progress"><div class="progress-bar" style="width:${(qz.idx / qz.queue.length) * 100}%"></div></div>
    <div class="card"><div class="q-text">${esc(q.question)}</div>`;
  if (q.type === "qcm") {
    body += `<div class="options">` + q.options.map((o, i) => {
      let cls = "opt";
      if (qz.revealed) {
        if (i === q.answer) cls += " good";
        else if (i === qz.picked) cls += " bad";
      }
      return `<button class="${cls}" data-opt="${i}" ${qz.revealed ? "disabled" : ""}>${esc(o)}</button>`;
    }).join("") + `</div>`;
  } else {
    body += `<textarea id="open-answer" rows="4" placeholder="✍️ Réponds ici en quelques lignes (écrire avant de vérifier, c'est 2 fois plus efficace pour mémoriser…)"></textarea>`;
    if (!qz.revealed) body += `<button class="btn" data-act="reveal">👀 Voir le corrigé</button>`;
  }
  if (qz.revealed) {
    const verdict = q.type === "qcm" ? (qz.picked === q.answer ? "✅ Juste !" : "❌ Faux") : "📘 Corrigé";
    body += `<div class="correction"><div class="correction-title">${verdict}</div>
      <div>${esc(q.type === "qcm" ? q.explanation : q.corrige)}</div>`;
    if (q.type === "open") {
      body += `<div class="keywords">` + q.keywords.map(k => `<span class="kw">${esc(k)}</span>`).join("") + `</div>`;
    }
    body += `</div>`;
    if (q.type === "qcm") {
      body += `<button class="btn primary" data-act="next">${qz.idx + 1 >= qz.queue.length ? "🏁 Terminer" : "➡️ Suivante"}</button>`;
    } else {
      body += `<div class="selfbox"><span class="muted">Auto-évalue ta réponse :</span><div class="chips">` +
        SELF_LABELS.map((l, v) => `<button class="chip" style="border-color:${SELF_COLORS[v]};color:${SELF_COLORS[v]}" data-self="${v}">${l}</button>`).join("") + `</div></div>`;
    }
  }
  body += `</div>`;
  $("#view").innerHTML = body;
}

function renderQuizDone() {
  const qz = state.quiz;
  const score = qz.results.filter(r => r.correct === true).length;
  const pct = qz.results.length ? Math.round((score / qz.results.length) * 100) : 0;
  const byTheme = {};
  qz.results.forEach(r => {
    const q = BANK.questions.find(x => x.id === r.qid);
    if (!q) return;
    byTheme[q.theme] = byTheme[q.theme] || { ok: 0, tot: 0 };
    byTheme[q.theme].tot++; if (r.correct) byTheme[q.theme].ok++;
  });
  let html = `
    <div class="card">
      <div class="bigscore">${pct >= 80 ? "🏆" : pct >= 50 ? "💪" : "🌱"} ${pct}%</div>
      <div class="muted center">${score} / ${qz.results.length} réponses justes</div>
      <div class="progress big"><div class="progress-bar" style="width:${pct}%"></div></div>
      <div class="encourage">${encouragingMsg(pct)}</div>
      <div class="chips">` + Object.keys(byTheme).map(k => {
        const d = byTheme[k];
        const col = d.ok === d.tot ? "#16a34a" : d.ok === 0 ? "#dc2626" : "#f59e0b";
        return `<span class="chip" style="border-color:${col};color:${col}">${BANK.themes[k].short} : ${d.ok}/${d.tot}</span>`;
      }).join("") + `</div>
      <div class="muted small">📌 Les questions manquées reviendront en priorité dans les sélections à venir.</div>
      <div class="row"><button class="btn primary" data-act="back-setup">🔄 Nouvelle interrogation</button>
      <button class="btn" data-act="goto-stats">📈 Voir mes progrès</button></div>
    </div>`;
  $("#view").innerHTML = html;
}

function renderQuiz() {
  if (!state.quiz) renderQuizSetup();
  else renderQuizRun();
}

// ------------------------------------------------------------------
// Onglet Sujets
// ------------------------------------------------------------------

function renderSujets() {
  const d = dailySelection(new Date());
  const sujet = BANK.sujets.find(s => s.id === state.sujetId);
  if (!sujet) {
    $("#view").innerHTML = `
      <div class="muted" style="margin-bottom:12px">✍️ Choisis un sujet. Rédige d'abord une problématique et un plan, puis compare avec la proposition du professeur.</div>
      <div class="card highlight"><div class="card-title">🌟 Sujet du jour</div>
        <div>${BANK.sujets.find(s => s.id === d.sujetId).emoji} ${esc(BANK.sujets.find(s => s.id === d.sujetId).title)}</div>
        <button class="btn primary" style="margin-top:10px" data-sujet="${d.sujetId}">✍️ Traiter ce sujet</button></div>
      <div style="margin-top:12px">` + BANK.sujets.map(s => {
        const n = state.store.sujets.filter(a => a.sujetId === s.id).length;
        return `<div class="card clickable" data-sujet="${s.id}">
          <div class="card-title">${s.emoji} ${esc(s.title)}</div>
          <div class="muted small">${esc(BANK.themes[s.theme].label)}${n ? " · ✅ " + n + " essai" + (n > 1 ? "s" : "") : ""}</div>
        </div>`;
      }).join("") + `</div>`;
    return;
  }
  const attempts = state.store.sujets.filter(a => a.sujetId === sujet.id);
  const last = attempts[attempts.length - 1];
  $("#view").innerHTML = `
    <button class="btn ghost" data-act="sujets-back">← Retour aux sujets</button>
    <div class="card">
      <div class="card-title">${sujet.emoji} ${esc(sujet.title)}</div>
      <div class="hint">💡 Indice : ${esc(sujet.hint)}</div>
      <div class="field"><label>🎯 Ta problématique</label>
        <textarea id="pb" rows="3" placeholder="Une bonne problématique pose une tension, pas une simple question de fait…">${last ? esc(last.problematique) : ""}</textarea></div>
      <div class="field"><label>🗺️ Ton plan (I. II. III. avec sous-arguments)</label>
        <textarea id="pl" rows="7" placeholder="I. …&#10;II. …&#10;III. …">${last ? esc(last.plan) : ""}</textarea></div>
      <button class="btn primary" data-act="sujet-reveal">🎓 Voir la proposition du professeur</button>
      <div id="sujet-corrige"></div>
    </div>`;
}

function revealSujet() {
  const sujet = BANK.sujets.find(s => s.id === state.sujetId);
  const pb = $("#pb").value, pl = $("#pl").value;
  state.store.sujets.push({ id: "a" + Date.now(), dateISO: new Date().toISOString(), sujetId: sujet.id, problematique: pb, plan: pl, self: null });
  saveStore();
  $("#sujet-corrige").innerHTML = `
    <div class="correction">
      <div class="correction-title">🧪 Proposition du professeur</div>
      <div class="sub-title">Problématique proposée</div><p>${esc(sujet.problematique)}</p>
      <div class="sub-title">Plan proposé</div>
      <ul>${sujet.plan.map(p => `<li>${esc(p)}</li>`).join("")}</ul>
      <p class="muted small">Compare : ta problématique dit-elle la même tension ? Ton plan suit-il une progression logique ? Les faits et dates que tu cites sont-ils dans les fiches ? Note tes écarts, c'est là que se joue la progression. 💪</p>
    </div>`;
  document.querySelector('[data-act="sujet-reveal"]').style.display = "none";
}

// ------------------------------------------------------------------
// Envoi du rapport au professeur
// ------------------------------------------------------------------

const REPORT_EMAIL = "germainmillischer@gmail.com";

function buildReport() {
  const lines = [];
  lines.push("RAPPORT RÉVISIONS NAZISME – Clotilde");
  lines.push("Généré le " + new Date().toLocaleString("fr-FR"));
  lines.push("");
  const sessions = state.store.sessions || [];
  lines.push("=== INTERROGATIONS (" + sessions.length + ") ===");
  sessions.forEach((s, i) => {
    lines.push("");
    lines.push("--- Session " + (i + 1) + " : " + new Date(s.dateISO).toLocaleString("fr-FR") + " | " + (s.theme === "ALL" ? "tous chapitres" : (BANK.themes[s.theme] ? BANK.themes[s.theme].short : s.theme)) + " | " + (s.mode === "DAILY" ? "sélection du jour" : "mode libre") + " | score " + s.score + "/" + s.total);
    (s.results || []).forEach(r => {
      const q = BANK.questions.find(x => x.id === r.qid);
      if (!q) return;
      const th = BANK.themes[q.theme] ? BANK.themes[q.theme].short : q.theme;
      lines.push("[" + th + " | " + q.kind + "] " + q.question);
      if (r.picked !== undefined) lines.push("  Sa réponse : " + r.picked + (r.correct === true ? " (juste)" : " (faux, bonne réponse : " + q.options[q.answer] + ")"));
      if (r.answer) lines.push("  Sa réponse rédigée : " + r.answer.replace(/\s*\n\s*/g, " / "));
      if (r.self !== null && r.self !== undefined) lines.push("  Auto-évaluation : " + SELF_LABELS[r.self]);
    });
  });
  const sujets = state.store.sujets || [];
  lines.push("");
  lines.push("=== SUJETS DE RÉFLEXION (" + sujets.length + ") ===");
  sujets.forEach((a, i) => {
    const su = BANK.sujets.find(x => x.id === a.sujetId);
    lines.push("");
    lines.push("--- Sujet " + (i + 1) + " : " + (su ? su.title : a.sujetId) + " | " + new Date(a.dateISO).toLocaleString("fr-FR"));
    lines.push("Problématique : " + (a.problematique || "(vide)"));
    lines.push("Plan : " + (a.plan || "(vide)").replace(/\s*\n\s*/g, " / "));
  });
  return lines.join("\n");
}

function sendReport() {
  const report = buildReport();
  const truncated = report.length > 12000;
  const body = truncated ? report.slice(0, 12000) + "\n… (tronqué : version complète copiée dans le presse-papiers)" : report;
  const subject = "Révisions Nazisme – rapport de Clotilde – " + dayKey();
  try { if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(report); } catch (e) {}
  location.href = "mailto:" + REPORT_EMAIL + "?subject=" + encodeURIComponent(subject) + "&body=" + encodeURIComponent(body);
  const st = $("#report-status");
  if (st) st.innerHTML = "📬 Email pré-rempli ouvert vers le professeur. Le rapport complet est aussi copié dans le presse-papiers : colle-le dans l'email si le corps est vide ou tronqué.";
}

// ------------------------------------------------------------------
// Onglet Progrès & assiduité
// ------------------------------------------------------------------

function renderStats() {
  const sessions = state.store.sessions;
  const all = sessions.flatMap(s => s.results || []);
  const accuracy = all.length ? Math.round((all.filter(r => r.correct).length / all.length) * 100) : null;

  const perTheme = Object.keys(BANK.themes).map(k => {
    const rs = all.filter(r => { const q = BANK.questions.find(x => x.id === r.qid); return q && q.theme === k; });
    const ok = rs.filter(r => r.correct).length;
    return { key: k, short: BANK.themes[k].short, color: BANK.themes[k].color, n: rs.length, pct: rs.length ? Math.round((ok / rs.length) * 100) : 0 };
  });

  const chartData = sessions.map((s, i) => ({ name: "S" + (i + 1), score: Math.round((s.score / Math.max(1, s.total)) * 100), date: s.dateISO.slice(5, 10) }));

  const activeDays = new Set([...sessions.map(s => s.dateISO.slice(0, 10)), ...state.store.sujets.map(a => a.dateISO.slice(0, 10))]);
  const today = new Date();
  const days = [];
  for (let i = 55; i >= 0; i--) { const dt = new Date(today); dt.setDate(dt.getDate() - i); const k = dayKey(dt); days.push({ key: k, active: activeDays.has(k) }); }
  let streak = 0;
  for (let i = days.length - 1; i >= 0; i--) {
    if (days[i].active) streak++;
    else if (i === days.length - 1) continue;
    else break;
  }

  const misses = {};
  all.forEach(r => { if (r.correct === false) misses[r.qid] = (misses[r.qid] || 0) + 1; });
  const worst = Object.entries(misses).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([qid, n]) => ({ q: BANK.questions.find(x => x.id === qid), n }));
  const weak = perTheme.filter(t => t.n >= 2 && t.pct < 70).sort((a, b) => a.pct - b.pct);
  const selfStats = { 2: all.filter(r => r.self === 2).length, 1: all.filter(r => r.self === 1).length, 0: all.filter(r => r.self === 0).length };

  // mini line chart SVG
  let lineSvg = '<div class="muted small">Lance des interrogations pour voir la courbe apparaître. 📈</div>';
  if (chartData.length >= 1) {
    const w = 560, h = 160, pad = 30;
    const pts = chartData.map((d, i) => {
      const x = pad + (chartData.length === 1 ? (w - 2 * pad) / 2 : i * ((w - 2 * pad) / (chartData.length - 1)));
      const y = h - pad - (d.score / 100) * (h - 2 * pad);
      return x.toFixed(1) + "," + y.toFixed(1);
    }).join(" ");
    lineSvg = `<svg viewBox="0 0 ${w} ${h}" class="chart">
      <line x1="${pad}" y1="${h - pad}" x2="${w - pad}" y2="${h - pad}" stroke="#cbd5e1"/>
      <line x1="${pad}" y1="${pad}" x2="${pad}" y2="${h - pad}" stroke="#cbd5e1"/>
      <text x="${pad - 6}" y="${pad + 4}" text-anchor="end" font-size="10" fill="#94a3b8">100</text>
      <text x="${pad - 6}" y="${h - pad}" text-anchor="end" font-size="10" fill="#94a3b8">0</text>
      <polyline points="${pts}" fill="none" stroke="#7c3aed" stroke-width="2.5"/>
      ${chartData.map((d, i) => { const x = pad + (chartData.length === 1 ? (w - 2 * pad) / 2 : i * ((w - 2 * pad) / (chartData.length - 1))); const y = h - pad - (d.score / 100) * (h - 2 * pad); return `<circle cx="${x}" cy="${y}" r="4" fill="#7c3aed"><title>${d.name} · ${d.date} · ${d.score}%</title></circle>`; }).join("")}
      ${chartData.length <= 12 ? chartData.map((d, i) => { const x = pad + (chartData.length === 1 ? (w - 2 * pad) / 2 : i * ((w - 2 * pad) / (chartData.length - 1))); return `<text x="${x}" y="${h - 8}" text-anchor="middle" font-size="9" fill="#94a3b8">${d.name}</text>`; }).join("") : ""}
    </svg>`;
  }

  // bar chart per theme
  const barMaxW = 460;
  const bars = perTheme.map(t => `
    <div class="barrow"><span class="barlabel">${t.short}</span>
      <div class="bartrack"><div class="barfill" style="width:${t.n ? (t.pct / 100) * barMaxW : 0}px;background:${t.color}"></div>
      <span class="barval">${t.n ? t.pct + "% (" + t.n + " q.)" : "–"}</span></div></div>`).join("");

  $("#view").innerHTML = `
    <div class="card highlight"><div class="card-title">📤 Envoyer mes réponses au professeur</div>
      <p class="muted small">Compile tes interrogations et tes sujets dans un email pré-rempli vers le professeur, pour un retour personnalisé.</p>
      <button class="btn primary" data-act="send-report">📤 Envoyer mes réponses</button>
      <div id="report-status" class="muted small" style="margin-top:8px"></div></div>
    <div class="stats-grid">
      <div class="stat"><div class="stat-label">🎯 Interrogations</div><div class="stat-value">${sessions.length}</div><div class="stat-sub">${state.store.sujets.length} sujet(s) rédigé(s) ✍️</div></div>
      <div class="stat"><div class="stat-label">✅ Réponses justes</div><div class="stat-value" style="color:#16a34a">${accuracy === null ? "–" : accuracy + "%"}</div><div class="stat-sub">toutes sessions</div></div>
      <div class="stat"><div class="stat-label">🗓️ Jours travaillés</div><div class="stat-value" style="color:#7c3aed">${activeDays.size}</div><div class="stat-sub">assiduité</div></div>
      <div class="stat"><div class="stat-label">🔥 Série en cours</div><div class="stat-value" style="color:#ea580c">${streak}</div><div class="stat-sub">jours consécutifs</div></div>
    </div>
    <div class="card"><div class="card-title">🗓️ Assiduité (8 dernières semaines)</div>
      <div class="cal">${days.map(dd => `<div class="cell${dd.active ? " on" : ""}" title="${dd.key}"></div>`).join("")}</div>
      <div class="muted small">Un carré violet = un jour avec au moins une interrogation ou un sujet rédigé. 🟪</div></div>
    <div class="card"><div class="card-title">📈 Scores par interrogation</div>${lineSvg}</div>
    <div class="card"><div class="card-title">📗 Maîtrise par chapitre</div>${bars}</div>
    ${(selfStats[0] + selfStats[1] + selfStats[2]) > 0 ? `<div class="card"><div class="card-title">🧠 Auto-évaluation des questions ouvertes</div>
      <div class="chips">
        <span class="chip" style="border-color:${SELF_COLORS[2]};color:${SELF_COLORS[2]}">😃 ${selfStats[2]} acquis</span>
        <span class="chip" style="border-color:${SELF_COLORS[1]};color:${SELF_COLORS[1]}">🤔 ${selfStats[1]} approximatifs</span>
        <span class="chip" style="border-color:${SELF_COLORS[0]};color:${SELF_COLORS[0]}">😕 ${selfStats[0]} non sus</span>
      </div></div>` : ""}
    <div class="card"><div class="card-title">🧭 Orientation des révisions</div>
      ${weak.length ? `<div class="warn">📌 Priorités : ${weak.map(t => t.short + " (" + t.pct + "%)").join(", ")}. Programme une interrogation ciblée sur ces chapitres.</div>`
        : sessions.length === 0 ? '<div class="muted small">Lance ta première interrogation : les recommandations apparaîtront ici. 🚀</div>'
        : '<div class="ok">🌟 Aucun chapitre sous les 70 % : entretiens tes acquis et passe aux sujets de réflexion.</div>'}
      ${worst.length ? `<div class="sub-title">Questions à revoir en priorité 🔍</div>` +
        worst.map(w => `<div class="worst"><span class="badge" style="background:${BANK.themes[w.q.theme].color}22;color:${BANK.themes[w.q.theme].color}">${BANK.themes[w.q.theme].short}</span> ${esc(w.q.question.replace(/^\S+\s/, ""))} <span class="misscount">❌ ${w.n}</span></div>`).join("") : ""}
    </div>
    ${sessions.length ? `<div class="card"><div class="card-title">📜 Historique</div>` +
      sessions.slice().reverse().slice(0, 12).map(s =>
        `<div class="hist"><span>${new Date(s.dateISO).toLocaleDateString("fr-FR")} · ${s.theme === "ALL" ? "🌍 Tous chapitres" : BANK.themes[s.theme].short} · ${s.mode === "DAILY" ? "🌟 Jour" : "🎲 Libre"}</span><span class="badge histb">${s.score}/${s.total}</span></div>`).join("") + `</div>` : ""}`;
}

// ------------------------------------------------------------------
// Rendu principal
// ------------------------------------------------------------------

function render() {
  if (state.tab === "quiz") renderQuiz();
  else if (state.tab === "sujets") renderSujets();
  else renderStats();
}

function switchTab(tab) {
  state.tab = tab;
  state.quiz = null;
  state.sujetId = null;
  document.querySelectorAll(".tab").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  render();
}

// ------------------------------------------------------------------
// Événements
// ------------------------------------------------------------------

document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-tab], [data-act], [data-opt], [data-self], [data-sujet], .chip[data-type]");
  if (!el) return;
  if (el.dataset.tab) { switchTab(el.dataset.tab); return; }
  if (el.dataset.opt !== undefined && el.dataset.opt !== "") { answerQCM(+el.dataset.opt); return; }
  if (el.dataset.self !== undefined && el.dataset.self !== "") { selfEval(+el.dataset.self); return; }
  if (el.dataset.sujet) { state.sujetId = el.dataset.sujet; renderSujets(); return; }
  if (el.classList.contains("chip") && el.dataset.type) {
    const t = el.dataset.type, v = el.dataset.val;
    state.freeSel = state.freeSel || { theme: "ALL", kind: "ALL", count: 8 };
    if (t === "count") state.freeSel.count = +v; else state.freeSel[t] = v;
    el.parentElement.querySelectorAll(".chip").forEach(c => c.classList.remove("active"));
    el.classList.add("active");
    return;
  }
  switch (el.dataset.act) {
    case "daily": startDaily(); break;
    case "free": {
      const s = state.freeSel;
      const qs = quizPickThemeQuestions(s.theme, s.kind, s.count);
      if (qs.length) startQuiz(qs, "FREE", s.theme, s.kind);
      break;
    }
    case "reveal": revealOpen(); break;
    case "next": nextQuestion(); break;
    case "back-setup": state.quiz = null; renderQuiz(); break;
    case "goto-stats": state.quiz = null; switchTab("stats"); break;
    case "sujets-back": state.sujetId = null; renderSujets(); break;
    case "sujet-reveal": revealSujet(); break;
    case "send-report": sendReport(); break;
  }
});

document.addEventListener("DOMContentLoaded", () => { render(); });

