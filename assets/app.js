{
'use strict';
/* ------------------------------------------------------------------ helpers */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const TICK = '<svg class="tick" viewBox="0 0 26 22" aria-hidden="true"><path d="M3 12l6 6L23 3"/></svg>';
const DLICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m0 0l-5-5m5 5l5-5M4 19h16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const mmss = s => `${Math.floor(Math.max(0, s) / 60)}:${String(Math.floor(Math.max(0, s) % 60)).padStart(2, '0')}`;
const fmtNum = (v, dec = 0) => Number(v).toLocaleString('en-US', {minimumFractionDigits: dec, maximumFractionDigits: dec});
const TOPIC = t => t.replace(/_/g, ' ');
let BANK, INTERP, Q = new Map(), FILES;
const main = $('#main');

/* ------------------------------------------------------------------ working papers (localStorage) */
const KEY = 'tieout.v1';
let LOG = {};
try { LOG = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) { LOG = {}; }
function save() { try { localStorage.setItem(KEY, JSON.stringify(LOG)); } catch (e) { /* storage unavailable */ } }
function rec(id) { return LOG[id] || (LOG[id] = {status: 'open', attempts: 0, mistakes: []}); }
function logAttempt(id, ok, mistakeMsgs = []) {
  const r = rec(id);
  r.attempts++; r.last = Date.now();
  if (ok && r.status !== 'revealed') r.status = 'tied';
  else if (!ok && r.status === 'open') r.status = 'tried';
  for (const m of mistakeMsgs) if (!r.mistakes.includes(m)) r.mistakes.push(m);
  save();
}
function statusBadge(id) {
  const r = LOG[id];
  if (!r) return '<span class="status">Not started</span>';
  if (r.status === 'tied') return `<span class="status">${TICK} Tied out</span>`;
  if (r.status === 'revealed') return '<span class="status">Answer viewed</span>';
  if (r.status === 'selfchecked') return `<span class="status">${TICK} Self-checked</span>`;
  return `<span class="status"><span class="cross">✗</span> ${r.attempts} attempt${r.attempts > 1 ? 's' : ''}</span>`;
}

/* ------------------------------------------------------------------ number parsing (US and Danish formats) */
function numCandidates(raw) {
  let s = String(raw).trim().replace(/[\s$€£%]|kr\.?|dkk|usd/gi, '').replace(/^\((.*)\)$/, '-$1').replace(/−/g, '-');
  if (!s) return [];
  const out = new Set();
  const us = s.replace(/,/g, ''), eu = s.replace(/\./g, '').replace(',', '.');
  for (const c of [us, eu, s]) { const n = Number(c); if (c !== '' && Number.isFinite(n)) out.add(n); }
  return [...out];
}
const near = (a, b, tol) => Math.abs(a - b) <= tol + 1e-9;
const normText = s => String(s ?? '').trim().toLowerCase().replace(/\s+/g, ' ');

/* ------------------------------------------------------------------ SQL engine (sql.js, in the browser) */
let SQLP = null; const DBS = {};
async function getDB(key) {
  if (!SQLP) SQLP = initSqlJs({locateFile: f => 'assets/vendor/' + f});
  const SQL = await SQLP;
  if (!DBS[key]) DBS[key] = fetch('datasets/' + FILES[key].file).then(r => { if (!r.ok) throw new Error('Could not load the database file.'); return r.arrayBuffer(); }).then(b => new SQL.Database(new Uint8Array(b)));
  return DBS[key];
}
function cleanSQL(sql) {
  let s = sql.replace(/--[^\n]*/g, ' ').replace(/\/\*[\s\S]*?\*\//g, ' ').trim().replace(/;\s*$/, '');
  if (!s) throw new Error('Type a query first.');
  if (s.includes(';')) throw new Error('Run one statement at a time (remove the extra semicolon).');
  if (!/^(select|with)\b/i.test(s)) throw new Error('Only SELECT queries can be tied out here (start with SELECT or WITH).');
  return s;
}
function runSQL(db, sql) {
  const res = db.exec(sql);
  const last = res[res.length - 1];
  return last ? {cols: last.columns, rows: last.values} : {cols: [], rows: []};
}
const nv = v => v === null || v === undefined ? '∅' : (typeof v === 'number' ? (Math.round(v * 100) / 100).toFixed(2) : String(v).trim());
function cellEq(a, b) {
  if (typeof a === 'number' && typeof b === 'number') return Math.abs(a - b) <= Math.max(0.006, Math.abs(b) * 1e-6);
  if (typeof a === 'number' || typeof b === 'number') {
    const x = Number(a), y = Number(b);
    if (a !== null && b !== null && Number.isFinite(x) && Number.isFinite(y)) return Math.abs(x - y) <= Math.max(0.006, Math.abs(y) * 1e-6);
  }
  return nv(a) === nv(b);
}
function rowsEqual(A, B, permute) {
  const prep = rows => rows.map(r => { const c = permute ? [...r].sort((x, y) => nv(x) < nv(y) ? -1 : nv(x) > nv(y) ? 1 : 0) : r; return {c, k: c.map(nv).join('\u0001')}; }).sort((x, y) => x.k < y.k ? -1 : x.k > y.k ? 1 : 0);
  const a = prep(A), b = prep(B);
  for (let i = 0; i < a.length; i++) for (let j = 0; j < a[i].c.length; j++) if (!cellEq(a[i].c[j], b[i].c[j])) return false;
  return true;
}
function compare(ref, stu, orderedIdx) {
  if (stu.cols.length !== ref.cols.length) return {ok: false, reason: 'cols'};
  if (stu.rows.length !== ref.rows.length) return {ok: false, reason: 'rows'};
  let col = -1;
  if (rowsEqual(ref.rows, stu.rows, false)) col = orderedIdx;
  else if (rowsEqual(ref.rows, stu.rows, true)) {
    if (orderedIdx !== null && orderedIdx !== undefined) {
      const sig = c => ref.rows.map(r => nv(r[c])).sort().join('|');
      const want = sig(orderedIdx);
      col = stu.cols.findIndex((_, j) => stu.rows.map(r => nv(r[j])).sort().join('|') === want);
    }
  } else return {ok: false, reason: 'values'};
  if (orderedIdx !== null && orderedIdx !== undefined) {
    if (col < 0) return {ok: false, reason: 'order'};
    for (let i = 0; i < ref.rows.length; i++) if (!cellEq(stu.rows[i][col], ref.rows[i][orderedIdx])) return {ok: false, reason: 'order'};
  }
  return {ok: true};
}
function gridHTML(res, max = 50) {
  if (!res.cols.length) return '<p>The query returned no columns.</p>';
  return `<div class="resgrid"><table><thead><tr>${res.cols.map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${res.rows.slice(0, max).map(r => `<tr>${r.map(v => `<td>${esc(v === null ? 'NULL' : v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}

/* ------------------------------------------------------------------ drafts kept while navigating */
const DRAFT = {};

/* ------------------------------------------------------------------ the tie-out panel */
function tiePanel(q, onTie) {
  const box = document.createElement('section');
  box.className = 'tie';
  box.setAttribute('aria-label', 'Tie-out check');
  const d = DRAFT[q.id] || (DRAFT[q.id] = {fields: [], sql: ''});
  if (q.subject === 'Excel') {
    box.innerHTML = `<header><h2>Tie out your result</h2><p>Work in Excel, then enter your figures. Each one is checked against the control value computed from the same file.</p></header>
    <div class="body"><table class="ledger"><tbody>${q.checks.map((c, i) => `<tr><td class="lab"><label for="f-${q.id}-${i}">${esc(c.label)}${c.unit ? ` <span class="unit">(${esc(c.unit)})</span>` : ''}</label></td>
      <td><input id="f-${q.id}-${i}" ${c.kind === 'date' ? 'type="date"' : c.kind === 'text' ? 'type="text" autocomplete="off"' : 'type="text" inputmode="decimal" autocomplete="off"'} value="${esc(d.fields[i] || '')}"></td><td class="mark" data-mark="${i}"></td></tr>`).join('')}</tbody></table>
    <div class="row"><button class="btn" data-act="check">Tie out</button><button class="btn ghost" data-act="reveal" hidden>Show control values</button></div>
    <div data-out aria-live="polite"></div></div>`;
    $$('input', box).forEach((inp, i) => inp.addEventListener('input', () => { d.fields[i] = inp.value; }));
    $$('input', box).forEach(inp => inp.addEventListener('keydown', e => { if (e.key === 'Enter') $('[data-act=check]', box).click(); }));
    $('[data-act=check]', box).addEventListener('click', () => {
      const vals = $$('input', box).map(x => x.value);
      if (vals.every(v => !v.trim())) { $('[data-out]', box).innerHTML = '<div class="verdict info">Enter at least one figure.</div>'; return; }
      const notes = [], diag = [];
      let allOk = true;
      q.checks.forEach((c, i) => {
        const v = vals[i], mark = $(`[data-mark="${i}"]`, box);
        let ok = false;
        if (c.kind === 'number') { const cands = numCandidates(v); ok = cands.some(n => near(n, c.value, c.tol)); if (!ok && cands.length && !diag.some(x => x.field === i)) { const m = (q.mistakes || []).find(m => m.field === i && cands.some(n => near(n, Number(m.value), c.tol))); if (m) diag.push({field: i, msg: m.msg}); else if (cands.length) notes.push(`${c.label}: ${Math.abs(cands[0] - c.value) <= Math.abs(c.value) * 0.01 ? 'close to the control value; check rounding to ' + c.dec + ' decimal' + (c.dec === 1 ? '' : 's') : 'does not tie out (' + (cands[0] > c.value ? 'too high' : 'too low') + ')'}.`); } }
        else if (c.kind === 'date') { ok = v === c.value; if (!ok) { const m = (q.mistakes || []).find(m => m.field === i && m.value === v); if (m) diag.push({field: i, msg: m.msg}); else if (v) notes.push(`${c.label}: does not tie out.`); } }
        else { ok = (c.accept || [c.value]).some(a => normText(a) === normText(v)); if (!ok && v.trim()) notes.push(`${c.label}: does not tie out.`); }
        if (!v.trim()) notes.push(`${c.label}: not entered.`);
        mark.innerHTML = ok ? TICK + '<span class="sr-only" hidden>agrees</span>' : (v.trim() ? '<span class="cross" title="Does not agree">✗</span>' : '');
        allOk = allOk && ok;
      });
      logAttempt(q.id, allOk, diag.map(x => x.msg));
      const out = $('[data-out]', box);
      if (allOk) { out.innerHTML = `<div class="verdict ok"><b class="t">${TICK} Tied out.</b><p>Every figure agrees with the control computed from the course file. In the oral exam, be ready to explain how you got it.</p></div>`; onTie && onTie(q.id); }
      else out.innerHTML = `<div class="verdict bad"><b>Not yet.</b>${diag.length ? `<p><b>Likely cause:</b></p><ul>${diag.map(x => `<li>${esc(x.msg)}</li>`).join('')}</ul>` : ''}${notes.length ? `<ul>${notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}</div>`;
      $('[data-act=reveal]', box).hidden = allOk;
    });
    $('[data-act=reveal]', box).addEventListener('click', () => {
      const r = rec(q.id); if (r.status !== 'tied') r.status = 'revealed'; save();
      $('[data-out]', box).insertAdjacentHTML('beforeend', `<div class="verdict info"><b>Control values</b><ul>${q.checks.map(c => `<li>${esc(c.label)}: <b>${esc(c.kind === 'number' ? fmtNum(c.value, c.dec) : c.value)}</b>${c.unit ? ' ' + esc(c.unit) : ''}</li>`).join('')}</ul><p>Try the question again later without looking.</p></div>`);
      $('[data-act=reveal]', box).hidden = true;
    });
  } else {
    box.innerHTML = `<header><h2>Run and tie out your query</h2><p>Your query runs here, in your browser, on the same ${esc(FILES[q.file].file)} you download. The result is compared with the reference result.</p></header>
    <div class="body"><label for="sql-${q.id}">Your SQL (SQLite)</label><textarea class="sql" id="sql-${q.id}" spellcheck="false" placeholder="SELECT …">${esc(d.sql)}</textarea>
    <div class="row"><button class="btn" data-act="run">Run and tie out</button><button class="btn ghost" data-act="reveal" hidden>Show a reference query</button><span class="status" data-state></span></div>
    <div data-out aria-live="polite"></div></div>`;
    const ta = $('textarea', box);
    ta.addEventListener('input', () => { d.sql = ta.value; });
    ta.addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') $('[data-act=run]', box).click(); });
    $('[data-act=run]', box).addEventListener('click', async () => {
      const out = $('[data-out]', box), st = $('[data-state]', box), btn = $('[data-act=run]', box);
      let sql;
      try { sql = cleanSQL(ta.value); } catch (e) { out.innerHTML = `<div class="verdict info">${esc(e.message)}</div>`; return; }
      btn.disabled = true; st.textContent = DBS[q.file] ? 'Running…' : 'Loading the database (first time only)…';
      try {
        const db = await getDB(q.file);
        st.textContent = 'Running…';
        await new Promise(r => setTimeout(r, 20));
        let stu;
        try { stu = runSQL(db, sql); } catch (e) {
          logAttempt(q.id, false);
          out.innerHTML = `<div class="verdict bad"><b>SQLite error:</b> ${esc(e.message)}${/no such (column|table)/i.test(e.message) ? `<p>Available fields: ${esc(FILES[q.file].note)}</p>` : ''}</div>`;
          $('[data-act=reveal]', box).hidden = false; return;
        }
        const ref = runSQL(db, q.ref);
        const cmp = compare(ref, stu, q.ordered);
        let html;
        if (cmp.ok) { $('[data-act=reveal]', box).hidden = true; html = `<div class="verdict ok"><b class="t">${TICK} Tied out.</b><p>Your ${fmtNum(stu.rows.length)} row${stu.rows.length === 1 ? '' : 's'} agree with the reference result${q.ordered !== null && q.ordered !== undefined ? ', in the required order' : ''}.</p></div>`; logAttempt(q.id, true); }
        else {
          const diag = [];
          for (const m of q.sqlMistakes || []) { try { if (compare(runSQL(db, m.sql), stu, q.ordered).ok) diag.push(m.msg); } catch (e) { /* skip */ } }
          const why = [];
          if (cmp.reason === 'cols') why.push(`The reference result has ${ref.cols.length} column${ref.cols.length > 1 ? 's' : ''}; yours has ${stu.cols.length}. Return exactly the columns the question asks for.`);
          if (cmp.reason === 'rows') {
            why.push(`Record count does not tie out: the reference result has ${fmtNum(ref.rows.length)} row${ref.rows.length === 1 ? '' : 's'}, yours has ${fmtNum(stu.rows.length)}.`);
            const uniq = new Set(stu.rows.map(r => r.map(nv).join('\u0001'))).size;
            if (stu.rows.length > ref.rows.length && uniq === ref.rows.length) why.push('Your result contains duplicate rows: the reference lists each row once (DISTINCT or GROUP BY).');
          }
          if (cmp.reason === 'values') why.push('The record count ties out, but some values differ. Check your filter conditions, joins and calculations.');
          if (cmp.reason === 'order') why.push('The right rows, in the wrong order. Check your ORDER BY (column and ASC/DESC).');
          html = `<div class="verdict bad"><b>Not yet.</b>${diag.length ? `<p><b>Likely cause:</b></p><ul>${diag.map(m => `<li>${esc(m)}</li>`).join('')}</ul>` : ''}<ul>${why.map(w => `<li>${esc(w)}</li>`).join('')}</ul></div>`;
          logAttempt(q.id, false, diag);
          $('[data-act=reveal]', box).hidden = false;
        }
        out.innerHTML = html + `<p class="status">Your result: ${fmtNum(stu.rows.length)} row${stu.rows.length === 1 ? '' : 's'}${stu.rows.length > 50 ? ' (first 50 shown)' : ''}</p>` + gridHTML(stu);
        if (cmp.ok) onTie && onTie(q.id);
      } catch (e) { out.innerHTML = `<div class="verdict bad">${esc(e.message)}</div>`; }
      finally { btn.disabled = false; st.textContent = ''; }
    });
    $('[data-act=reveal]', box).addEventListener('click', () => {
      const r = rec(q.id); if (r.status !== 'tied') r.status = 'revealed'; save();
      $('[data-out]', box).insertAdjacentHTML('afterbegin', `<div class="verdict info"><b>One reference query</b> (other correct queries exist):<pre class="ref">${esc(q.ref)}</pre></div>`);
      $('[data-act=reveal]', box).hidden = true;
    });
  }
  return box;
}

/* ------------------------------------------------------------------ question paper */
function dlLink(key) {
  const f = FILES[key];
  return `<a class="dl" href="datasets/${encodeURI(f.file)}" download="${esc(f.file)}">${DLICON}<span><b>${esc(f.name)}</b><small>${esc(f.file)}</small></span></a>`;
}
function paperHTML(q, label) {
  const files = q.files || [q.file];
  return `<article class="paper">
    <div class="meta"><span class="tag ${q.subject === 'SQL' ? 'sql' : ''}">${esc(q.subject)}</span><span>${esc(label || q.id)}</span><span>· ${esc(q.case)}</span><span>· about ${mmss(q.seconds)}</span></div>
    <p class="prompt">${esc(q.prompt)}</p>
    ${files.map(dlLink).join('')}
    <details><summary>Dataset reference</summary>${files.map(k => `<p>${esc(FILES[k].note)}</p>`).join('')}${q.prereq_note ? `<p>${esc(q.prereq_note)}</p>` : ''}${q.note ? `<p>${esc(q.note)}</p>` : ''}</details>
    ${q.hint ? `<details><summary>Hint</summary><p>${esc(q.hint)}</p></details>` : ''}
    <details><summary>Skills</summary><p>${q.topics.map(TOPIC).map(esc).join(', ')}</p></details>
  </article>`;
}

/* ------------------------------------------------------------------ timer */
const TIMERS = {};
function timer(key, seconds, label) {
  const t = TIMERS[key] || (TIMERS[key] = {acc: 0, start: null});
  const el = document.createElement('section');
  el.className = 'timer'; el.setAttribute('aria-label', 'Exam timer');
  el.innerHTML = `<div class="row" style="gap:28px"><div class="clock" data-rem><small>Time remaining</small><span></span></div><div class="clock" data-el style="color:var(--muted)"><small>Elapsed</small><span></span></div></div>
   <p style="margin:0;flex:1 1 240px;color:var(--muted);font-size:15px">${esc(label)}</p>
   <div class="row"><button class="btn small" data-t="go">Start</button><button class="btn small ghost" data-t="reset">Reset</button></div><span class="status" role="status" data-t="msg"></span>`;
  const elapsed = () => t.acc + (t.start ? (Date.now() - t.start) / 1000 : 0);
  let announced = false;
  let seen = false;
  const draw = () => {
    if (el.isConnected) seen = true; else if (seen) { clearInterval(iv); return; }
    const e = elapsed(), rem = seconds - e;
    $('[data-rem] span', el).textContent = mmss(Math.ceil(rem));
    $('[data-rem]', el).classList.toggle('late', rem <= 0);
    $('[data-el] span', el).textContent = mmss(e);
    $('[data-t=go]', el).textContent = t.start ? 'Pause' : (t.acc ? 'Resume' : 'Start');
    if (rem <= 0 && t.start && !announced) { announced = true; $('[data-t=msg]', el).textContent = 'Time is up. The elapsed clock keeps running.'; }
  };
  const iv = setInterval(draw, 250);
  $('[data-t=go]', el).addEventListener('click', () => { if (t.start) { t.acc = elapsed(); t.start = null; } else t.start = Date.now(); draw(); });
  $('[data-t=reset]', el).addEventListener('click', () => { t.acc = 0; t.start = null; announced = false; $('[data-t=msg]', el).textContent = ''; draw(); });
  draw();
  t.elapsed = elapsed;
  return el;
}

/* ------------------------------------------------------------------ views */
function setNav(k) { $$('.top nav a').forEach(a => a.classList.toggle('on', a.dataset.nav === k)); }

function viewHome() {
  setNav('');
  const nX = BANK.questions.filter(q => q.subject === 'Excel').length, nS = BANK.questions.length - nX;
  const nDiag = BANK.questions.filter(q => (q.mistakes || []).length || (q.sqlMistakes || []).length).length;
  const ex = Q.get('X034') || BANK.questions.find(q => q.file === 'film');
  main.innerHTML = `<section class="hero"><div>
    <h1>Practise the oral exam, and know when your answer is right</h1>
    <p class="lead">The oral exam gives you one full data manipulation exam (Excel and SQL, 8 minutes) and one full data interpretation exam (regression, 5 minutes). Every question here comes from the course cases, and every answer can be tied out against the course data.</p>
    <div class="row"><a class="btn" href="#exams">Start a manipulation exam</a><a class="btn ghost" href="#interpretation">Start an interpretation exam</a></div></div>
    <div class="sheet" aria-label="Example tie-out"><header><span>Example tie-out · ${esc(ex.id)}</span><span>Excel</span></header>
     <table><thead><tr><th>Figure</th><th class="num">Yours</th><th class="num">Control</th><th></th></tr></thead><tbody>
     <tr><td>${esc(ex.checks[0].label)}</td><td class="num">${fmtNum(ex.checks[0].value, ex.checks[0].dec)}</td><td class="num">${fmtNum(ex.checks[0].value, ex.checks[0].dec)}</td><td>${TICK}</td></tr>
     ${ex.mistakes && ex.mistakes[0] ? `<tr><td>${esc(ex.checks[ex.mistakes[0].field].label)} (second try)</td><td class="num">${esc(typeof ex.mistakes[0].value === 'number' ? fmtNum(ex.mistakes[0].value, ex.checks[ex.mistakes[0].field].dec) : ex.mistakes[0].value)}</td><td class="num">?</td><td><span class="cross">✗</span></td></tr>` : ''}
     </tbody></table>
     <div style="padding:12px 14px;font-size:14px;color:var(--muted)">${esc(ex.prompt)}${ex.mistakes && ex.mistakes[0] ? `<br><b style="color:var(--ink)">Likely cause:</b> ${esc(ex.mistakes[0].msg)}` : ''}</div></div>
  </section>
  <div class="cards">
   <div class="card"><h3>Data manipulation exams</h3><p>${BANK.exams.length} exams. Each pairs one Excel file with one SQL database: two Excel questions and three SQL questions in 8 minutes.</p><a class="btn" href="#exams">Choose an exam</a></div>
   <div class="card"><h3>Question bank</h3><p>${nX} Excel and ${nS} SQL questions from nine case files. Practise them one at a time, filtered by file or skill.</p><a class="btn ghost" href="#questions">Browse questions</a></div>
   <div class="card"><h3>Data interpretation exams</h3><p>${INTERP.exams.length} regression exams fitted on the restaurant case data: prediction, temperature, game day, curvature and interaction.</p><a class="btn ghost" href="#interpretation">Choose an exam</a></div>
  </div>
  <section class="band"><h2>What the tie-out check does</h2>
   <p>Accountants do not report a figure until it ties out to a control total. This site applies the same rule to practice: you enter your Excel figures or run your SQL query, and the site compares the result with the value computed from the same course file. A tick means your result agrees. If it does not, the site says whether the error is a known mistake, such as importing US dates in Danish Excel, counting every permit type instead of shooting permits, or losing duplicates without DISTINCT.</p>
   <div class="facts"><div><b>${BANK.questions.length}</b><span>questions with a computed answer key</span></div><div><b>${nDiag}</b><span>questions that also diagnose a specific mistake</span></div><div><b>0</b><span>AI calls, so no running cost and no answers made up</span></div></div>
   <p style="margin-top:14px"><a href="#about">Read why this is an improvement</a></p></section>`;
}

let QF = {subject: '', file: '', topic: '', status: '', search: '', page: 0};
function viewQuestions() {
  setNav('questions');
  const topics = [...new Set(BANK.questions.flatMap(q => q.topics))].sort();
  main.innerHTML = `<h1>Question bank</h1><p>Every data manipulation question, one at a time. Excel questions are tied out by entering your figures; SQL questions by running your query.</p>
   <div class="filters">
    <div><label for="f-sub">Subject</label><select id="f-sub"><option value="">All subjects</option><option>Excel</option><option>SQL</option></select></div>
    <div><label for="f-file">Case file</label><select id="f-file"><option value="">All files</option>${Object.entries(FILES).map(([k, f]) => `<option value="${k}">${esc(f.name)}</option>`).join('')}</select></div>
    <div><label for="f-top">Skill</label><select id="f-top"><option value="">All skills</option>${topics.map(t => `<option value="${esc(t)}">${esc(TOPIC(t))}</option>`).join('')}</select></div>
    <div><label for="f-st">Status</label><select id="f-st"><option value="">Any status</option><option value="open">Not tied out yet</option><option value="tied">Tied out</option></select></div>
    <div><label for="f-q">Search</label><input id="f-q" type="search" placeholder="ID or words"></div>
   </div><div data-list></div>`;
  const sync = () => { $('#f-sub').value = QF.subject; $('#f-file').value = QF.file; $('#f-top').value = QF.topic; $('#f-st').value = QF.status; $('#f-q').value = QF.search; };
  sync();
  const draw = () => {
    const s = normText(QF.search);
    const list = BANK.questions.filter(q => (!QF.subject || q.subject === QF.subject) && (!QF.file || q.file === QF.file || (q.files || []).includes(QF.file)) && (!QF.topic || q.topics.includes(QF.topic)) &&
      (!QF.status || (QF.status === 'tied' ? LOG[q.id]?.status === 'tied' : LOG[q.id]?.status !== 'tied')) && (!s || normText(q.id + ' ' + q.prompt + ' ' + FILES[q.file].name).includes(s)));
    const per = 30, pages = Math.max(1, Math.ceil(list.length / per));
    QF.page = Math.min(QF.page, pages - 1);
    $('[data-list]').innerHTML = `<p class="status">${list.length} question${list.length === 1 ? '' : 's'}</p><div class="list">${list.slice(QF.page * per, QF.page * per + per).map(q => `<a class="item" href="#q-${q.id}"><span class="id">${q.id}</span><span><b>${esc(q.prompt)}</b><small>${esc(FILES[q.file].name)} · ${q.topics.map(TOPIC).map(esc).join(', ')}</small></span>${statusBadge(q.id)}</a>`).join('') || '<p style="padding:14px 0">No questions match these filters.</p>'}</div>
     ${pages > 1 ? `<div class="pager"><button class="btn small ghost" data-p="-1" ${QF.page === 0 ? 'disabled' : ''}>Previous</button><span>Page ${QF.page + 1} of ${pages}</span><button class="btn small ghost" data-p="1" ${QF.page >= pages - 1 ? 'disabled' : ''}>Next</button></div>` : ''}`;
    $$('[data-p]').forEach(b => b.addEventListener('click', () => { QF.page += Number(b.dataset.p); draw(); window.scrollTo(0, 0); }));
  };
  [['#f-sub', 'subject'], ['#f-file', 'file'], ['#f-top', 'topic'], ['#f-st', 'status']].forEach(([s, k]) => $(s).addEventListener('change', e => { QF[k] = e.target.value; QF.page = 0; draw(); }));
  $('#f-q').addEventListener('input', e => { QF.search = e.target.value; QF.page = 0; draw(); });
  draw();
}

function viewQuestion(id) {
  setNav('questions');
  const q = Q.get(id);
  if (!q) return notFound();
  const i = BANK.questions.indexOf(q), prev = BANK.questions[i - 1], next = BANK.questions[i + 1];
  main.innerHTML = `<p class="crumbs"><a href="#questions">Question bank</a> › ${q.id}</p><h1>Question ${q.id}</h1><div class="work"><div data-paper></div><div data-tie></div></div>
   <div class="row" style="justify-content:space-between;margin-top:20px">${prev ? `<a class="btn ghost small" href="#q-${prev.id}">← ${prev.id}</a>` : '<span></span>'}${next ? `<a class="btn ghost small" href="#q-${next.id}">${next.id} →</a>` : ''}</div>`;
  $('[data-paper]').innerHTML = paperHTML(q);
  $('[data-tie]').appendChild(tiePanel(q));
}

let EF = {excel: '', sql: ''};
let lastExam = null;
function viewExams() {
  setNav('exams');
  main.innerHTML = `<h1>Data manipulation exams</h1><p>In the oral exam you get one full data manipulation exam: one Excel file and one SQL database, and 8 minutes. Download both files and open them before you start the timer; any import task is part of the timed exam.</p>
  <div class="row" style="margin:10px 0 6px"><button class="btn" data-pick>Pick an exam for me</button></div>
  <div class="filters"><div><label for="ex-x">Excel file</label><select id="ex-x"><option value="">Any</option>${['film', 'codes', 'journal', 'pay15', 'pay16'].map(k => `<option value="${k}">${esc(FILES[k].name)}</option>`).join('')}</select></div>
  <div><label for="ex-s">SQL database</label><select id="ex-s"><option value="">Any</option>${['songs', 'movies', 'chinook', 'pcards'].map(k => `<option value="${k}">${esc(FILES[k].name)}</option>`).join('')}</select></div></div><div data-grid></div>`;
  $('#ex-x').value = EF.excel; $('#ex-s').value = EF.sql;
  const pool = () => BANK.exams.filter(e => (!EF.excel || e.excel === EF.excel) && (!EF.sql || e.sql === EF.sql));
  const draw = () => {
    const list = pool();
    $('[data-grid]').innerHTML = `<p class="status">${list.length} exams</p><div class="grid-ex">${list.map(e => { const done = e.questions.filter(id => LOG[id]?.status === 'tied').length; return `<a class="ex" href="#e-${e.id}"><b>${e.id}</b><span>${esc(FILES[e.excel].name)}</span><span>+ ${esc(FILES[e.sql].name)}</span><small>${e.questions.length} questions · 8:00 · ${done}/${e.questions.length} tied out</small></a>`; }).join('')}</div>`;
  };
  $('#ex-x').addEventListener('change', e => { EF.excel = e.target.value; draw(); });
  $('#ex-s').addEventListener('change', e => { EF.sql = e.target.value; draw(); });
  $('[data-pick]').addEventListener('click', () => {
    let list = pool().filter(e => e.id !== lastExam);
    const fresh = list.filter(e => e.questions.every(id => !LOG[id]));
    if (fresh.length) list = fresh;
    if (!list.length) list = pool();
    location.hash = 'e-' + list[Math.floor(Math.random() * list.length)].id;
  });
  draw();
}

const EXAMTIE = {};
function viewExam(id, idx) {
  setNav('exams');
  const e = BANK.exams.find(x => x.id === id);
  if (!e) return notFound();
  lastExam = id;
  idx = Math.min(Math.max(0, idx || 0), e.questions.length);
  const tied = EXAMTIE[id] || (EXAMTIE[id] = {});
  main.innerHTML = `<p class="crumbs"><a href="#exams">Data manipulation exams</a> › ${e.id}</p><h1>Exam ${e.id}: ${esc(FILES[e.excel].name)} + ${esc(FILES[e.sql].name)}</h1>
   <div class="row">${dlLink(e.excel)}${dlLink(e.sql)}</div><div data-timer></div>
   <nav class="steps" aria-label="Exam questions">${e.questions.map((qid, i) => `<a href="#e-${e.id}-${i + 1}" class="${i === idx ? 'on' : ''}" ${i === idx ? 'aria-current="step"' : ''}>${tied[qid] !== undefined ? TICK : ''}${i + 1} · ${esc(Q.get(qid).subject)}</a>`).join('')}<a href="#e-${e.id}-${e.questions.length + 1}" class="${idx === e.questions.length ? 'on' : ''}">Tie-out sheet</a></nav><div data-q></div>`;
  const tm = timer('e' + id, e.seconds, 'Download and open both files first. Your tie-out sheet records the elapsed time at which each answer ties out.');
  $('[data-timer]').appendChild(tm);
  const host = $('[data-q]');
  if (idx === e.questions.length) {
    const rows = e.questions.map((qid, i) => { const q = Q.get(qid); const t = tied[qid]; return `<tr><td>${i + 1}</td><td>${esc(q.prompt)}</td><td>${q.subject}</td><td class="num">${t !== undefined ? TICK + ' ' + mmss(t) : (LOG[qid] && LOG[qid].attempts ? '<span class="cross">✗</span> not tied out' : '—')}</td></tr>`; }).join('');
    const n = Object.keys(tied).length, within = Object.values(tied).filter(t => t <= e.seconds).length;
    host.innerHTML = `<section class="paper"><h2>Tie-out sheet</h2><p>${n} of ${e.questions.length} answers tied out, ${within} within the 8 minutes.</p><div class="scroll"><table class="summary"><thead><tr><th>#</th><th>Question</th><th>Tool</th><th class="num">Tied out at</th></tr></thead><tbody>${rows}</tbody></table></div>
      <p style="margin-top:12px">${within === e.questions.length ? 'You completed the whole exam in time. Practise explaining each step out loud: the oral exam is about your process as well as your result.' : 'Open any question that did not tie out, or try another exam with the same files.'}</p><div class="row"><a class="btn ghost" href="#exams">Back to exams</a></div></section>`;
    return;
  }
  const q = Q.get(e.questions[idx]);
  host.innerHTML = '<div class="work"><div data-paper></div><div data-tie></div></div>';
  $('[data-paper]', host).innerHTML = paperHTML(q, `Question ${idx + 1} of ${e.questions.length} · ${q.id}`);
  $('[data-tie]', host).appendChild(tiePanel(q, qid => { if (tied[qid] === undefined) tied[qid] = TIMERS['e' + id].elapsed(); const a = $(`.steps a:nth-child(${idx + 1})`); if (a && !a.querySelector('.tick')) a.insertAdjacentHTML('afterbegin', TICK); }));
  host.insertAdjacentHTML('beforeend', `<div class="row" style="justify-content:space-between;margin-top:18px">${idx > 0 ? `<a class="btn ghost small" href="#e-${e.id}-${idx}">← Previous question</a>` : '<span></span>'}<a class="btn small" href="#e-${e.id}-${idx + 2}">${idx === e.questions.length - 1 ? 'Tie-out sheet' : 'Next question'} →</a></div>`);
}

/* ------------------------------------------------------------------ interpretation */
const fmtB = b => Math.abs(b) < 0.01 && b !== 0 ? b.toFixed(5) : b.toFixed(3);
const fmtP = p => p < 0.001 ? '<0.001' : p.toFixed(3);
const TYPE = {prediction: 'Prediction', continuous: 'Continuous coefficient', dummy: 'Dummy coefficient', quadratic: 'Quadratic term', interaction: 'Interaction'};
function viewInterpList() {
  setNav('interpretation');
  main.innerHTML = `<h1>Data interpretation exams</h1><p>In the oral exam you get one full data interpretation exam and 5 minutes. Each exam here is a set of real regressions fitted on the restaurant case (${esc(INTERP.source)}): one menu item, or all items together. You read the output, make a prediction and interpret the coefficients.</p>
   <div class="row" style="margin:10px 0 18px"><a class="btn" href="#r-${INTERP.exams[Math.floor(Math.random() * INTERP.exams.length)].id}">Pick an exam for me</a><a class="btn ghost" href="datasets/Restaurant_regression_data.xlsm" download>Download the case data</a></div>
   <div class="grid-ex">${INTERP.exams.map(e => `<a class="ex" href="#r-${e.id}"><b>${e.id}</b><span>${esc(e.title)}</span><small>5 questions · ${e.n} days · ${e.gameDays} game days</small></a>`).join('')}</div>`;
}
const DRAFTI = {};
function viewInterp(id, idx) {
  setNav('interpretation');
  const e = INTERP.exams.find(x => x.id === id);
  if (!e) return notFound();
  idx = Math.min(Math.max(0, idx || 0), e.questions.length - 1);
  const q = e.questions[idx], m = q.model;
  const y = e.title === 'All menu items' ? 'total daily sales of all menu items ($, netTotal summed)' : `daily sales of ${e.title} ($, netTotal)`;
  main.innerHTML = `<p class="crumbs"><a href="#interpretation">Data interpretation exams</a> › ${e.id}</p><h1>${esc(e.title)}</h1><div data-timer></div>
   <nav class="steps" aria-label="Exam questions">${e.questions.map((x, i) => `<a href="#r-${e.id}-${i + 1}" class="${i === idx ? 'on' : ''}">${LOG[x.id] && ['tied', 'selfchecked'].includes(LOG[x.id].status) ? TICK : ''}Question ${i + 1}</a>`).join('')}</nav>
   <div class="work"><article class="paper"><div class="meta"><span class="tag">Regression</span><span>${q.id}</span><span>· ${TYPE[q.type]}</span></div>
     <p class="prompt">${esc(q.prompt)}</p>
     <div class="vars"><div><b>Outcome:</b> ${esc(y)}</div><div><b>Max temperature:</b> daily maximum, °F (weatherData)</div><div><b>Game day:</b> 1 = university football game that day, 0 = no game (reference group)</div><div><b>Sales 7 / 364 days earlier:</b> netTotal_7 and netTotal_364 from salesData</div></div>
     <div class="eq">${esc(q.equation)}</div>
     <div class="scroll"><table class="coef"><caption>OLS on ${m.n} days of 2018 · R² = ${m.r2.toFixed(3)} · adjusted R² = ${m.adjr2.toFixed(3)} · standard error of the regression = ${m.sey.toFixed(2)}</caption>
      <thead><tr><th>Term</th><th>Estimate</th><th>Std. error</th><th>t</th><th>p-value</th></tr></thead><tbody>${m.rows.map(r => `<tr><td>${esc(r.term)}</td><td>${fmtB(r.b)}</td><td>${fmtB(r.se)}</td><td>${r.t.toFixed(2)}</td><td>${fmtP(r.p)}</td></tr>`).join('')}</tbody></table></div>
   </article><div data-side></div></div>
   <div class="row" style="justify-content:space-between;margin-top:18px">${idx > 0 ? `<a class="btn ghost small" href="#r-${e.id}-${idx}">← Previous question</a>` : '<span></span>'}${idx < e.questions.length - 1 ? `<a class="btn small" href="#r-${e.id}-${idx + 2}">Next question →</a>` : '<a class="btn small ghost" href="#interpretation">All interpretation exams</a>'}</div>`;
  $('[data-timer]').appendChild(timer('r' + id, 300, 'You have 5 minutes for all five questions. Answer out loud, as in the oral exam, then compare with the model answer.'));
  const side = document.createElement('section');
  side.className = 'tie';
  const d = DRAFTI[q.id] || (DRAFTI[q.id] = {pred: '', text: ''});
  side.innerHTML = `<header><h2>${q.check ? 'Tie out your prediction' : 'Your answer'}</h2><p>${q.check ? 'Compute the prediction from the output, then check the figure.' : 'Write or say your answer, then compare it with the model answer.'}</p></header><div class="body">
    ${q.check ? `<table class="ledger"><tbody><tr><td class="lab"><label for="pr-${q.id}">${esc(q.check.label)} <span class="unit">($)</span></label></td><td><input id="pr-${q.id}" inputmode="decimal" autocomplete="off" value="${esc(d.pred)}"></td><td class="mark" data-mark></td></tr></tbody></table><div class="row"><button class="btn" data-act="pred">Tie out</button></div><div data-pout aria-live="polite"></div>` : ''}
    <div><label for="tx-${q.id}">Notes (optional, not saved)</label><textarea id="tx-${q.id}" rows="4">${esc(d.text)}</textarea></div>
    <div class="row"><button class="btn ghost" data-act="ans">Show model answer</button></div><div data-ans></div></div>`;
  $('[data-side]').appendChild(side);
  $('textarea', side).addEventListener('input', ev => { d.text = ev.target.value; });
  if (q.check) {
    const inp = $(`#pr-${q.id}`, side);
    inp.addEventListener('input', () => { d.pred = inp.value; });
    inp.addEventListener('keydown', ev => { if (ev.key === 'Enter') $('[data-act=pred]', side).click(); });
    $('[data-act=pred]', side).addEventListener('click', () => {
      const c = numCandidates(inp.value);
      if (!c.length) { $('[data-pout]', side).innerHTML = '<div class="verdict info">Enter your predicted sales.</div>'; return; }
      const ok = c.some(n => near(n, q.check.value, q.check.tol));
      const b = m.rows.map(r => r.b);
      const msgs = [];
      if (!ok) {
        if (c.some(n => near(n, q.check.value + Number(fmtB(b[3])), q.check.tol))) msgs.push('You added the game-day coefficient, but the day is not a game day (Game day = 0).');
        if (c.some(n => near(n, q.check.value - Number(fmtB(b[0])), q.check.tol))) msgs.push('You left out the intercept.');
        if (!msgs.length) msgs.push(c[0] > q.check.value ? 'Your prediction is too high.' : 'Your prediction is too low.', 'Multiply each coefficient by its value and add the intercept.');
      }
      $('[data-mark]', side).innerHTML = ok ? TICK : '<span class="cross">✗</span>';
      $('[data-pout]', side).innerHTML = ok ? `<div class="verdict ok"><b class="t">${TICK} Tied out.</b><p>Now say how confident you are, using R² and the standard error.</p></div>` : `<div class="verdict bad"><b>Not yet.</b><ul>${msgs.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>`;
      logAttempt(q.id, ok, ok ? [] : msgs.slice(0, 1));
    });
  }
  $('[data-act=ans]', side).addEventListener('click', ev => {
    ev.target.hidden = true;
    $('[data-ans]', side).innerHTML = `<div class="verdict info answer"><b>Model answer</b>${q.answer.map(p => `<p>${esc(p)}</p>`).join('')}</div>
     <fieldset class="checklist" style="border:0;padding:0;margin:0"><legend style="font-weight:700;margin-bottom:6px">Did your answer…</legend>${q.checklist.map((c, i) => `<label><input type="checkbox" data-c="${i}"> ${esc(c)}</label>`).join('')}</fieldset>`;
    $$('[data-c]', side).forEach(cb => cb.addEventListener('change', () => {
      if ($$('[data-c]', side).every(x => x.checked)) { const r = rec(q.id); if (r.status !== 'tied') r.status = 'selfchecked'; save(); }
    }));
    if (!q.check) { const r = rec(q.id); if (r.status === 'open') { r.status = 'tried'; r.attempts = Math.max(1, r.attempts); save(); } }
  });
}

/* ------------------------------------------------------------------ working papers */
function viewLog() {
  setNav('log');
  const all = BANK.questions;
  const tiedN = all.filter(q => LOG[q.id]?.status === 'tied').length;
  const tried = all.filter(q => LOG[q.id] && LOG[q.id].attempts > 0);
  const failTopics = {};
  for (const q of tried) if (LOG[q.id].status !== 'tied') for (const t of q.topics) failTopics[t] = (failTopics[t] || 0) + 1;
  const mist = {};
  for (const r of Object.values(LOG)) for (const m of r.mistakes || []) mist[m] = (mist[m] || 0) + 1;
  const byFile = Object.keys(FILES).map(k => { const qs = all.filter(q => q.file === k); return {k, n: qs.length, t: qs.filter(q => LOG[q.id]?.status === 'tied').length}; });
  main.innerHTML = `<h1>My working papers</h1><p>A record of what you have tied out, kept only in this browser. Use it to see where your figures did not agree and which mistakes you made.</p>
   <div class="facts band"><div><b>${tiedN}</b><span>questions tied out</span></div><div><b>${tried.length - tiedN}</b><span>attempted, not tied out</span></div><div><b>${all.length - tried.length}</b><span>not started</span></div><div><b>${INTERP.exams.flatMap(e => e.questions).filter(q => ['tied', 'selfchecked'].includes(LOG[q.id]?.status)).length}</b><span>interpretation answers checked</span></div></div>
   <div class="work"><section class="paper"><h2>By case file</h2><table class="summary"><tbody>${byFile.map(f => `<tr><td>${esc(FILES[f.k].name)}</td><td class="num">${f.t} / ${f.n}</td><td style="width:40%"><div style="height:10px;border-radius:5px;background:var(--ledger)"><div style="height:10px;border-radius:5px;background:var(--green);width:${f.n ? f.t / f.n * 100 : 0}%"></div></div></td></tr>`).join('')}</tbody></table></section>
   <section class="paper"><h2>Where your figures did not tie out</h2>${Object.keys(failTopics).length ? `<table class="summary"><tbody>${Object.entries(failTopics).sort((a, b) => b[1] - a[1]).slice(0, 8).map(([t, n]) => `<tr><td>${esc(TOPIC(t))}</td><td class="num">${n} question${n > 1 ? 's' : ''}</td><td><a href="#questions" data-topic="${esc(t)}">Practise</a></td></tr>`).join('')}</tbody></table>` : '<p>Nothing yet. Questions you attempt without tying out are listed here by skill.</p>'}
    <h3 style="margin-top:16px">Mistakes the check recognised</h3>${Object.keys(mist).length ? `<ul>${Object.entries(mist).sort((a, b) => b[1] - a[1]).map(([m, n]) => `<li>${esc(m)} <b>×${n}</b></li>`).join('')}</ul>` : '<p>None so far.</p>'}</section></div>
   <div class="row" style="margin-top:20px"><button class="btn ghost small" data-reset>Clear my working papers</button><span class="status" data-rmsg></span></div>`;
  $$('[data-topic]').forEach(a => a.addEventListener('click', () => { QF = {subject: '', file: '', topic: a.dataset.topic, status: 'open', search: '', page: 0}; }));
  let armed = false;
  $('[data-reset]').addEventListener('click', ev => {
    if (!armed) { armed = true; ev.target.textContent = 'Click again to clear everything'; $('[data-rmsg]').textContent = 'This cannot be undone.'; return; }
    LOG = {}; save(); viewLog();
  });
}

function viewAbout() {
  setNav('');
  main.innerHTML = `<article class="paper" style="max-width:820px"><h1>How the tie-out check works</h1>
  <p>Practice only reduces exam anxiety if students can tell whether they are ready. On a practice site without answers, a student who gets 11,732 shooting permits in Manhattan cannot tell whether that is right, so they either stop practising or go into the exam with false confidence.</p>
  <h2>Excel questions</h2><p>Each question asks for one to three figures that summarise the result: a record count, a control total or the key item of a list. Students already make these figures to check their own work: in an audit, an extracted data set is accepted only when its record count and control totals agree with the source. The expected values are computed by a script from the same files the student downloads. Inputs accept both 1,234.56 and 1.234,56, because the course is taught in Denmark.</p>
  <h2>SQL questions</h2><p>The student’s query runs in the browser (SQLite compiled to WebAssembly) on the same database file. Its result is compared with the result of a reference query: number of columns, number of rows, the values (with rounding tolerance and any column order) and, where the question asks for a sort, the order. Any correct query passes, not only the reference one.</p>
  <h2>Mistake diagnosis</h2><p>${BANK.questions.filter(q => (q.mistakes || []).length || (q.sqlMistakes || []).length).length} questions also recognise specific wrong answers, because the build script computes what a typical mistake produces on the real data. Examples: importing month/day/year text in Danish Excel (dates up to the 12th are swapped silently and the rest stay as text); using RIGHT(Job,3) when job codes have location suffixes; looking up PreparerID without BusinessUnitID; leaving refunds in P-card totals; forgetting DISTINCT. When a student’s figure matches one of these, the site names the cause instead of just saying “wrong”.</p>
  <h2>What it does not do</h2><p>It does not show a worked solution or a formula, so the student still has to explain the method in the oral exam. Control values and a reference query are available only on request, after an attempt, and are recorded as viewed. It uses no AI service, so it costs nothing to run and cannot give a confident wrong answer.</p>
  <p><a class="btn" href="#questions">Try a question</a></p></article>`;
}

function notFound() { main.innerHTML = '<h1>Not found</h1><p>That page does not exist. <a href="#home">Go to the start page</a>.</p>'; }

function route() {
  const h = decodeURIComponent(location.hash.replace(/^#/, '')) || 'home';
  let m;
  if (h === 'home') viewHome();
  else if (h === 'questions') viewQuestions();
  else if (h === 'exams') viewExams();
  else if (h === 'interpretation') viewInterpList();
  else if (h === 'log') viewLog();
  else if (h === 'about') viewAbout();
  else if ((m = h.match(/^q-(\w+)$/))) viewQuestion(m[1]);
  else if ((m = h.match(/^e-(E\d+)(?:-(\d+))?$/))) viewExam(m[1], m[2] ? Number(m[2]) - 1 : 0);
  else if ((m = h.match(/^r-(R\d+)(?:-(\d+))?$/))) viewInterp(m[1], m[2] ? Number(m[2]) - 1 : 0);
  else notFound();
  window.scrollTo(0, 0);
  main.focus({preventScroll: true});
}

window.__tieout = {compare: (...a) => compare(...a), runSQL: (...a) => runSQL(...a), getDB: k => getDB(k), numCandidates};
Promise.all([fetch('data/bank.json').then(r => r.json()), fetch('data/interpretation.json').then(r => r.json())])
  .then(([b, i]) => { BANK = b; INTERP = i; FILES = b.files; for (const q of b.questions) Q.set(q.id, q); window.addEventListener('hashchange', route); route(); })
  .catch(() => { main.innerHTML = '<h1>Could not load the question bank</h1><p>Reload the page. If you opened index.html from disk, serve the folder instead (for example <code>python -m http.server</code>).</p>'; });
}
