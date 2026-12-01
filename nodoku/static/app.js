// Browser session controller for the board, tutor, and practice library.
// Owns { puzzle, values, eliminated, notes } and undo history; the REST
// API is stateless and computes each hint from the submitted state.
import {
  BOXES, MARK_MODES, PEERS, applyStep, boxOf, candidates, cellName, clashes,
  clearMarks, emptyNotes, gradeAnswer, parse, setCell, shownMarks,
  toggleMark,
} from './core.js';

const $ = (id) => document.getElementById(id);
const grid = $('grid');
const STORE = 'nodoku.v2';

let state = null;            // { puzzle, values, eliminated, notes }
let history = [];            // undo stack of earlier states
let selected = 40;           // start in the middle
let hint = null;             // { mode, step, text, source } for this board
let wrong = new Set();       // cells shown as wrong
let marksWrong = new Set();  // cells whose pencil marks leave out the answer
let notesMode = false;       // true -> the pad edits pencil marks instead of placing
let meta = { id: '', level: '', source: '', practice: '', started: Date.now() };
let practice = null;         // { technique, step, picked: Set, digit, tries, done }
let log = {};                // technique -> { tries, found }: this browser only
let events = [];             // activity timeline for this puzzle, newest first
let help = { hint: 0, explain: 0, apply: 0 };
let seen = {};               // techniques met in this solve -> level
let busy = false;            // true while a new puzzle is being made
let techniques = [];         // from /api/techniques
const techLevel = {};        // technique name -> easy / medium / hard / expert
// markMode: 'auto' = pencil marks on (the computer's, editable); 'mine' = off
// (only the marks you add yourself)
const settings = { markMode: 'auto', skill: 'beginner', showWrong: false };  // wrong digits stay private until asked
const MARK_LABEL = { auto: 'On', mine: 'Off' };
const library = { level: '', query: '' };

// STORAGE
// --------------------------------------------------------------------
// gameplay does not depend on local storage
function save() {
  try {
    localStorage.setItem(STORE, JSON.stringify({
      state, history: history.slice(-200), meta,
      settings: { markMode: settings.markMode, skill: settings.skill }, log,
      events: events.slice(0, 60), help, seen,
    }));
  } catch { /* private mode or storage off: nothing to do */ }
}

function restore() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE) || 'null');
    if (saved && saved.state && saved.state.values.length === 81) {
      ({ state, meta } = saved);
      history = saved.history || [];
      Object.assign(settings, saved.settings || {});
      // older saves kept marks as on/off, or a third 'off' mode
      if (!MARK_MODES.includes(settings.markMode)) settings.markMode = settings.marks === false || settings.markMode === 'off' ? 'mine' : 'auto';
      delete settings.marks;
      settings.showWrong = false;          // never restored: wrong digits stay private until asked
      state.notes = state.notes || emptyNotes();
      log = saved.log || {};
      events = saved.events || [];
      help = saved.help || help;
      seen = saved.seen || {};
      meta.practice = '';                  // a reload leaves practice mode
      return true;
    }
  } catch { /* bad or missing data: start fresh */ }
  return false;
}

// API
// --------------------------------------------------------------------
async function api(path, body) {
  const resp = await fetch(path, body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const err = new Error(data.error?.message || `The server answered ${resp.status}.`);
    err.status = resp.status;
    throw err;
  }
  return data;
}

// SMALL DOM HELPERS
// --------------------------------------------------------------------
const cap = (word) => word[0].toUpperCase() + word.slice(1);
// by sound: "an easy", "an X-Wing", but "a Unique Rectangle" ("you")
const aOrAn = (name) => (/^[aeiox]/i.test(name) ? 'an ' : 'a ') + name;

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

const para = (text, cls) => el('p', cls, text);

function button(text, onClick, cls = 'secondary') {
  const b = el('button', cls, text);
  b.type = 'button';
  b.addEventListener('click', onClick);
  return b;
}

function chip(level) {
  return el('span', `chip ${level}`, cap(level));
}

function techniqueLine(name, level) {
  const p = el('p', 'technique');
  p.append(el('span', '', name));
  if (level) p.append(chip(level));
  return p;
}

function ago(ts) {
  const s = Math.round((Date.now() - ts) / 1000);
  if (s < 45) return 'just now';
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  return new Date(ts).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
}

function shortId(text) {
  let h = 5381;
  for (const ch of text) h = ((h * 33) ^ ch.charCodeAt(0)) >>> 0;
  return `P-${h.toString(16).toUpperCase().padStart(8, '0').slice(0, 6)}`;
}

function say(text) { $('status').textContent = text; }

function tutorSay(nodes, actions = []) {
  $('tutorBox').replaceChildren(...nodes);
  $('tutorActions').replaceChildren(...actions);
}

function note(text, kind = '') {
  events.unshift({ at: Date.now(), text, kind });
  events = events.slice(0, 60);
}

// BUILDING THE GRID ONCE
// --------------------------------------------------------------------
const cells = [];
for (let r = 0; r < 9; r += 1) {
  const row = document.createElement('div');
  row.setAttribute('role', 'row');
  for (let c = 0; c < 9; c += 1) {
    const cell = r * 9 + c;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'cell';
    btn.setAttribute('role', 'gridcell');
    btn.tabIndex = cell === selected ? 0 : -1;
    btn.addEventListener('click', () => select(cell));
    row.append(btn);
    cells.push(btn);
  }
  grid.append(row);
}

// DRAWING: THE BOARD
// --------------------------------------------------------------------
function renderBoard(values, givens) {
  const cellCandidates = candidates(values, state.eliminated);
  const step = hint?.step;
  const showWork = hint?.mode === 'explain';
  const look = new Set(hint && !showWork ? step.look : []);
  const pattern = new Set(showWork ? step.highlight_cells : []);
  const result = new Set(showWork ? step.result_cells : []);
  const struck = new Set(showWork ? step.eliminations.map((e) => `${e.cell}:${e.digit}`) : []);
  const placing = new Map(showWork ? step.placements.map((p) => [p.cell, p.digit]) : []);
  const selDigit = values[selected];
  const picked = practice && !practice.done ? practice.picked : new Set();
  const mode = settings.markMode;

  cells.forEach((btn, cell) => {
    const v = values[cell];
    btn.className = 'cell';
    if (cell % 9 === 2 || cell % 9 === 5) btn.classList.add('box-right');
    if (Math.floor(cell / 9) === 2 || Math.floor(cell / 9) === 5) btn.classList.add('box-bottom');
    if (look.has(cell)) btn.classList.add('look');
    else if (result.has(cell)) btn.classList.add('result');
    else if (pattern.has(cell)) btn.classList.add('pattern');
    else if (selDigit && v === selDigit && cell !== selected) btn.classList.add('same');
    else if (PEERS[selected].includes(cell)) btn.classList.add('peer');
    if (cell === selected) btn.classList.add('selected');
    if (picked.has(cell)) btn.classList.add('picked');
    if (marksWrong.has(cell) && !v) btn.classList.add('marks-wrong');
    btn.tabIndex = cell === selected ? 0 : -1;

    btn.replaceChildren();
    let label = `${cellName(cell)}, `;
    if (v) {
      const span = el('span', 'digit', String(v));
      if (!givens[cell]) span.classList.add('mine');
      if (wrong.has(cell)) span.classList.add('wrong');
      btn.append(span);
      label += `${v}, ${givens[cell] ? 'given' : 'your digit'}${wrong.has(cell) ? ', wrong' : ''}`;
    } else if (placing.has(cell)) {
      btn.append(el('span', 'ghost', String(placing.get(cell))));
      label += `empty, the move places ${placing.get(cell)} here`;
    } else {
      const shown = shownMarks(state, cell, mode, cellCandidates);
      const list = [...shown].sort();
      const marks = el('span', mode === 'mine' ? 'marks mine' : 'marks');
      for (let d = 1; d <= 9; d += 1) {
        const m = el('span');
        if (shown.has(d)) {
          m.textContent = String(d);
          if (struck.has(`${cell}:${d}`)) m.classList.add('struck');
        }
        marks.append(m);
      }
      btn.append(marks);
      label += `empty, ${mode === 'mine' ? 'your marks' : 'candidates'} ${list.join(' ') || 'none'}`;
      if (marksWrong.has(cell)) label += ', the answer is missing from these marks';
      const removed = [...struck].filter((k) => k.startsWith(`${cell}:`)).map((k) => k.split(':')[1]);
      if (removed.length) label += `, the move removes ${removed.join(' ')}`;
    }
    if (picked.has(cell)) label += ', picked for your answer';
    btn.setAttribute('aria-label', label);
  });
}

// DRAWING: THE RECORD HEADER AND THE RAIL
// --------------------------------------------------------------------
function puzzleLabel() {
  if (meta.practice) return `Practice: ${meta.practice}`;
  if (!meta.level) return 'Your puzzle';
  return `${cap(meta.level)} puzzle`;
}

function metaItem(term, value) {
  const div = el('div');
  div.append(el('dt', '', term), el('dd', '', value));
  return div;
}

function renderHeader(values, givens) {
  const clues = givens.filter(Boolean).length;
  const filled = values.filter(Boolean).length;
  const solved = filled === 81 && wrong.size === 0;
  $('puzzleLabel').textContent = puzzleLabel();
  $('puzzleId').textContent = meta.id || shortId(state.puzzle);

  const pill = $('statusPill');
  if (meta.practice) { pill.className = 'pill practice'; pill.textContent = 'Practice'; }
  else if (wrong.size) { pill.className = 'pill warn'; pill.textContent = `${wrong.size} to fix`; }
  else if (solved) { pill.className = 'pill ok'; pill.textContent = 'Solved'; }
  else { pill.className = 'pill progress'; pill.textContent = 'In progress'; }

  const level = meta.practice ? techLevel[meta.practice] : meta.level;
  $('levelChip').hidden = !level;
  if (level) {
    $('levelChip').className = `chip ${level}`;
    $('levelChip').textContent = cap(level);
  }
  $('puzzleDesc').textContent = meta.practice
    ? `A real position where the next move is ${aOrAn(meta.practice)}. Find it, then check.`
    : 'Every hint is a move the solver has proven. Nodoku never guesses.';
  const source = meta.origin || (meta.id ? 'Puzzle bank' : 'Entered by you');
  $('puzzleMeta').replaceChildren(
    metaItem('Givens', String(clues)),
    metaItem('Source', source),
    metaItem('Started', ago(meta.started || Date.now())),
    metaItem('Pencil marks', MARK_LABEL[settings.markMode]),
  );
  $('navLevel').textContent = level ? cap(level) : '';
}

function renderProgress(values, givens) {
  const filled = values.filter(Boolean).length;
  const clues = givens.filter(Boolean).length;
  const pct = Math.round((100 * filled) / 81);
  $('ringFill').setAttribute('stroke-dasharray', `${pct} 100`);
  $('ringValue').textContent = `${pct}%`;
  $('ringLabel').textContent = `of the board filled (${filled} of 81)`;
  $('progressPill').textContent = filled === 81 ? 'Complete' : `${81 - filled} left`;
  const yours = values.filter((v, i) => v && !givens[i]).length;
  $('progressRows').replaceChildren(
    metaItem('Givens', String(clues)),
    metaItem('Filled since the start', String(yours)),
    metaItem('Hints asked', String(help.hint)),
    metaItem('Explanations read', String(help.explain)),
    metaItem('Moves applied for you', String(help.apply)),
  );
}

function renderSeen() {
  const names = Object.keys(seen);
  $('seenCount').textContent = names.length ? String(names.length) : '';
  $('seenList').replaceChildren(...names.map((name) => {
    const li = el('li');
    li.append(el('span', 'name', name), chip(seen[name]));
    const t = techniques.find((x) => x.name === name);
    const b = button('Practice', () => startPractice(name), 'secondary small');
    if (t && !t.drills) { b.disabled = true; b.title = 'No stored position yet: this one is rare'; }
    li.append(b);
    return li;
  }));
}

function renderActivity() {
  $('activityCount').textContent = events.length ? String(events.length) : '';
  $('activity').replaceChildren(...events.slice(0, 30).map((e) => {
    const li = el('li', e.kind);
    li.append(el('span', '', e.text), el('span', 'when', ago(e.at)));
    return li;
  }));
}

function render() {
  if (!state) return;
  const values = parse(state.values);
  const givens = parse(state.puzzle);
  renderBoard(values, givens);
  renderHeader(values, givens);
  renderProgress(values, givens);
  renderSeen();
  renderActivity();
  $('puzzleString').textContent = state.puzzle;
  if (!$('view-play').hidden) renderCrumbs('play');
  $('undoBtn').disabled = history.length === 0;
  $('marksBtn').textContent = `Pencil marks: ${MARK_LABEL[settings.markMode]}`;
  $('notesBtn').setAttribute('aria-pressed', String(notesMode));
  $('notesBtn').textContent = notesMode ? 'Notes on' : 'Notes';
  $('pad').classList.toggle('notes-on', notesMode);
  document.querySelectorAll('input[name="skill"]').forEach((r) => { r.checked = r.value === settings.skill; });
  save();
}

// CHANGING THE STATE
// --------------------------------------------------------------------
function commit(next) {
  history.push(state);
  state = next;
  hint = null;
  tutorSay([para('Ask for a hint when you want one.', 'tutor-empty')]);
}

function select(cell) {
  selected = cell;
  if (practice && !practice.done && !notesMode && !parse(state.values)[cell]) {
    // in practice, tapping an empty cell adds it to (or drops it from) the
    // answer; with notes on, tapping only selects -> you can mark first
    if (practice.picked.has(cell)) practice.picked.delete(cell);
    else practice.picked.add(cell);
    showPractice();
  }
  render();
  cells[cell].focus();
}

// user-authored marks and explicit erasures of automatic candidates
function marksToCheck() {
  const mode = settings.markMode;
  const notes = state.notes || emptyNotes();
  const values = parse(state.values);
  const cands = candidates(values, state.eliminated);
  const out = {};
  for (const key of Object.keys(mode === 'mine' ? notes.mine : notes.erased)) {
    const cell = Number(key);
    if (!values[cell]) out[key] = [...shownMarks(state, cell, mode, cands)].join('');
  }
  return out;
}

async function markWrong(withMarks = false) {
  // validate a completed board regardless of auto-check mode
  const full = parse(state.values).every(Boolean);
  if (!settings.showWrong && !full) return;
  try {
    const body = { state };
    if (withMarks) body.marks = marksToCheck();
    const res = await api('/api/check', body);
    const before = wrong.size;
    wrong = new Set(res.wrong);
    if (withMarks) marksWrong = new Set(res.marks_missing || []);
    if (res.solved) {
      say('Solved. Every digit is right.');
      note('Solved the puzzle', 'tutor');
      tutorSay([para('Solved! Try a harder level, or practice a technique from this solve.')]);
    } else if (wrong.size > before) {
      note(`${wrong.size} digit${wrong.size > 1 ? 's' : ''} to fix`, 'warn');
    }
    render();
  } catch (e) {
    say(e.message);
  }
}

function place(digit) {
  if (busy) return;
  if (notesMode) {
    mark(digit);
    return;
  }
  if (practice && !practice.done) {
    practice.digit = digit;
    showPractice();
    return;
  }
  const givens = parse(state.puzzle);
  if (givens[selected]) {
    say(`${cellName(selected)} is printed in the puzzle, so it can't change.`);
    return;
  }
  const values = parse(state.values);
  if (digit === 0) {
    if (!values[selected]) return;
    commit(setCell(state, selected, 0));
    wrong.delete(selected);
    say(`Erased ${cellName(selected)}.`);
    note(`You erased ${cellName(selected)}`);
    render();
    return;
  }
  if (values[selected] === digit) return;
  const clash = clashes(values, selected, digit);
  if (clash.length) {
    say(`${digit} is already in ${clash.map(cellName).join(', ')}, which ${cellName(selected)} can see.`);
    clash.forEach((c) => {
      cells[c].classList.remove('clash');
      void cells[c].offsetWidth;            // restart the flash animation
      cells[c].classList.add('clash');
    });
    return;
  }
  commit(setCell(state, selected, digit));
  wrong.delete(selected);
  say(`${cellName(selected)} = ${digit}`);
  note(`You placed ${digit} in ${cellName(selected)}`);
  render();
  markWrong();
}

// PENCIL MARKS: EDIT THE COMPUTER'S, OR KEEP YOUR OWN
// --------------------------------------------------------------------
function mark(digit) {
  const values = parse(state.values);
  const name = cellName(selected);
  if (values[selected]) { say(`${name} is filled, so it has no pencil marks.`); return; }
  const mode = settings.markMode;
  const cands = candidates(values, state.eliminated);
  const before = shownMarks(state, selected, mode, cands);
  const next = digit === 0 ? clearMarks(state, selected, mode)
    : toggleMark(state, selected, digit, mode, cands);
  if (!next) {
    if (digit === 0) say(`${name} has no changes of yours to clear.`);
    else say(`${digit} can't go in ${name}, so it isn't one of the computer's marks.`);
    return;
  }
  history.push(state);                       // undo covers marks too
  state = next;
  marksWrong.delete(selected);
  if (digit === 0) say(mode === 'mine' ? `Cleared your marks in ${name}.` : `The computer's marks are back in ${name}.`);
  else if (before.has(digit)) say(`Took ${digit} out of ${name}'s marks.`);
  else say(`Marked ${digit} in ${name}.`);
  render();
}

function toggleNotes() {
  notesMode = !notesMode;
  say(notesMode
    ? `Notes on: digits now ${settings.markMode === 'mine' ? 'add or remove your own marks' : "erase or bring back the computer's marks"}.`
    : 'Notes off: digits place again.');
  if (practice && !practice.done) showPractice();
  render();
}

function cycleMarks() {
  const i = MARK_MODES.indexOf(settings.markMode);
  settings.markMode = MARK_MODES[(i + 1) % MARK_MODES.length];
  marksWrong = new Set();
  say({
    auto: "Pencil marks on: the computer's. With notes on, a digit erases or brings back a mark.",
    mine: 'Pencil marks off: only your own show. Turn on notes and tap digits to add them.',
  }[settings.markMode]);
  if (practice && !practice.done) showPractice();
  render();
}

function undo() {
  if (!history.length) return;
  state = history.pop();
  hint = null;
  wrong = new Set([...wrong].filter((c) => parse(state.values)[c]));
  marksWrong = new Set();
  say('Undone.');
  note('Undid the last change');
  tutorSay([para('Ask for a hint when you want one.', 'tutor-empty')]);
  render();
}

function restart() {
  if (!state) return;
  const startElims = meta.startEliminated || [];
  if (state.values === state.puzzle
      && JSON.stringify(state.eliminated) === JSON.stringify(startElims)
      && JSON.stringify(state.notes || emptyNotes()) === JSON.stringify(emptyNotes())) {
    say('Already at the start.');
    return;
  }
  commit({ ...state, values: state.puzzle, eliminated: startElims, notes: emptyNotes() });
  wrong = new Set();
  marksWrong = new Set();
  say('Back to the start. Undo brings your work back.');
  note('Restarted from the givens');
  render();
}

function load(puzzle, info, eliminated = []) {
  state = { puzzle, values: puzzle, eliminated, notes: emptyNotes() };
  history = [];
  practice = null;
  hint = null;
  wrong = new Set();
  marksWrong = new Set();
  const origin = info.practice ? 'Practice position'
    : info.source === 'generated' ? 'Generated for you'
      : info.id ? 'Puzzle bank' : 'Entered by you';
  meta = { practice: '', ...info, origin, started: Date.now(), startEliminated: eliminated };
  events = [];
  help = { hint: 0, explain: 0, apply: 0 };
  seen = {};
  note(info.practice ? `Started practice: ${info.practice}`
    : `Started ${info.level ? aOrAn(info.level) : 'a'} puzzle`, 'tutor');
  say('');
  tutorSay([para('Ask for a hint when you want one.', 'tutor-empty')]);
  render();
}

// THE TUTOR
// --------------------------------------------------------------------
async function ask(mode) {
  if (busy) return null;
  tutorSay([para(mode === 'hint' ? 'Looking for the easiest move...' : 'Working it out...', 'tutor-empty')]);
  let res;
  try {
    res = await api('/api/hint', { state, mode, skill: settings.skill });
  } catch (e) {
    tutorSay([para(e.message)]);
    return null;
  }
  if (res.status === 'solved') {
    tutorSay([para('This puzzle is solved.')]);
    return null;
  }
  if (res.status === 'stuck') {
    tutorSay([para("No technique Nodoku knows applies here. It won't guess, so this spot needs a pattern it hasn't learned yet.")]);
    note('The tutor is stuck here (no known technique applies)', 'warn');
    render();
    return null;
  }
  if (res.status === 'mistakes') {
    const n = res.count;
    tutorSay(
      [para(`${n} of your digits ${n === 1 ? "doesn't" : "don't"} match the answer, so a hint now would build on a mistake.`)],
      [button(n === 1 ? 'Show me where' : 'Show me where they are', async () => {
        const prev = settings.showWrong;
        settings.showWrong = true;
        await markWrong();
        settings.showWrong = prev;
        tutorSay([para('The underlined digits are wrong. Erase them or undo, then ask again.')]);
      })],
    );
    return null;
  }
  hint = { mode, step: res.step, text: res.text, source: res.source };
  help[mode] += 1;
  seen[res.step.technique] = res.step.level;
  if (!(practice && !practice.done)) {
    note(mode === 'hint' ? `Hint: ${res.step.technique}` : `Explained: ${res.step.technique}`, 'tutor');
  }
  const parts = [techniqueLine(res.step.technique, res.step.level)];
  if (mode === 'explain') parts.push(para(res.step.moves.join(', '), 'moves'));
  parts.push(para(res.text));
  if (res.source !== 'template') parts.push(para('Worded by Claude and checked against the solver.', 'source'));
  if (res.rate_limited) parts.push(para('Plain wording for a minute: the AI limit was reached.', 'source'));
  tutorSay(parts, practice && !practice.done ? practiceActions() : []);
  render();
  return hint;
}

async function apply() {
  const current = hint || await ask('explain');
  if (!current) return;
  if (practice) {
    if (!practice.counted && !practice.done) record(false);   // applied unseen
    practice = null;
    meta.practice = '';
  }
  commit(applyStep(state, current.step));
  help.apply += 1;
  seen[current.step.technique] = current.step.level;
  say(`Applied ${current.step.technique}: ${current.step.moves.join(', ')}`);
  note(`Applied ${current.step.technique}: ${current.step.moves.join(', ')}`, 'tutor');
  render();
  markWrong();
}

// PRACTICE: FIND THE MOVE YOURSELF, THEN CHECK
// --------------------------------------------------------------------
// the meaning first, then what to tap (the pattern cells are the proof, not the answer)
function definitionOf(name) {
  const t = techniques.find((x) => x.name === name);
  return t && t.definition ? `${cap(name)}: ${t.definition.replace(/\.$/, '')}.` : '';
}

function practiceHelp() {
  const step = practice.step;
  if (step.kind === 'placement') return 'Find the cell this move fills. Tap it, pick the digit on the pad, then press check my answer.';
  const digits = new Set(step.eliminations.map((e) => e.digit));
  return digits.size === 1
    ? 'Find the cells where this move crosses out a pencil mark (not the cells that make the pattern). Tap those cells, pick the digit being crossed out, then press check my answer.'
    : 'Find the cells where this move crosses out pencil marks (not the cells that make the pattern). Tap those cells, then press check my answer.';
}

function showPractice(feedback) {
  const nodes = [techniqueLine(`The next move is ${aOrAn(practice.technique)}. Find it.`,
    techLevel[practice.technique])];
  const meaning = definitionOf(practice.technique);
  if (meaning) nodes.push(para(meaning, 'definition'));
  nodes.push(para(practiceHelp()));
  if (notesMode) nodes.push(para('Notes are on, so tapping a cell only selects it. Turn notes off to pick your answer.', 'source'));
  const picks = [...practice.picked].sort((a, b) => a - b).map(cellName);
  nodes.push(para(`Your answer: ${picks.join(', ') || 'no cells yet'}${practice.digit ? `, digit ${practice.digit}` : ''}`, 'answer'));
  if (feedback) nodes.push(para(feedback));
  tutorSay(nodes, practiceActions());
}

function practiceActions() {
  return [
    button('Check my answer', checkAnswer, 'primary'),
    button('Show me', revealPractice),
    button('Stop practicing', stopPractice),
  ];
}

function record(found) {
  const entry = log[practice.technique] || { tries: 0, found: 0 };
  entry.tries += 1;
  if (found) entry.found += 1;
  log[practice.technique] = entry;
  renderLibrary();
}

async function checkAnswer() {
  const g = gradeAnswer(practice.step, practice.picked, practice.digit);
  practice.tries += 1;
  if (g.correct) {
    if (!practice.counted) record(practice.tries === 1);
    practice.done = true;
    const technique = practice.technique;
    note(practice.tries === 1 ? `Found the ${technique} on the first try`
      : `Found the ${technique} after ${practice.tries} tries`, 'tutor');
    await ask('explain');
    $('tutorBox').prepend(para(`Yes, that's the ${technique}.`, 'technique'));
    $('tutorActions').replaceChildren(button('Apply it', apply, 'primary'),
      button('Practice another', () => startPractice(technique)));
    return;
  }
  if (!practice.counted) { record(false); practice.counted = true; }
  const parts = [];
  if (g.missing.length) parts.push(`${g.missing.length} cell${g.missing.length > 1 ? 's' : ''} of the move ${g.missing.length > 1 ? 'are' : 'is'} missing`);
  if (g.extra.length) parts.push(`${g.extra.map(cellName).join(', ')} ${g.extra.length > 1 ? "aren't" : "isn't"} part of it`);
  if (!g.digitRight) parts.push(practice.digit ? `the digit isn't ${practice.digit}` : 'pick the digit too');
  showPractice(`Not yet: ${parts.join('; ')}. Adjust and check again, or ask for a hint.`);
}

async function revealPractice() {
  if (!practice.counted) { record(false); practice.counted = true; }
  practice.done = true;
  const technique = practice.technique;
  await ask('explain');
  $('tutorActions').replaceChildren(button('Apply it', apply, 'primary'),
    button('Practice another', () => startPractice(technique)));
}

function stopPractice() {
  practice = null;
  meta.practice = '';
  tutorSay([para('Practice stopped. Keep solving from here, or start a new puzzle.', 'tutor-empty')]);
  render();
}

async function startPractice(technique) {
  let res;
  let first;
  try {
    res = await api(`/api/drills?technique=${encodeURIComponent(technique)}`);
    first = await api('/api/hint', { state: res.state, mode: 'hint', skill: settings.skill });
  } catch (e) {
    show('play');
    say(e.message);
    return;
  }
  show('play');
  load(res.state.puzzle, { id: '', level: res.level, source: res.source, practice: technique },
    res.state.eliminated);
  practice = { technique, step: first.step, picked: new Set(), digit: 0, tries: 0, done: false, counted: false };
  showPractice();
  render();
}

// PRACTICE LIBRARY (THE FILTERABLE WORKLIST)
// --------------------------------------------------------------------
function meter(found, tries) {
  const wrap = el('span', 'meter');
  const track = el('span', 'meter-track');
  const fill = el('span', 'meter-fill');
  fill.style.width = `${Math.round((100 * found) / tries)}%`;
  track.append(fill);
  wrap.append(track, el('span', '', `${found} of ${tries}`));
  wrap.setAttribute('aria-label', `found on the first try ${found} of ${tries} time${tries > 1 ? 's' : ''}`);
  return wrap;
}

function renderLibrary() {
  const q = library.query.trim().toLowerCase();
  const rows = techniques
    .filter((t) => !library.level || t.level === library.level)
    .filter((t) => !q || t.name.toLowerCase().includes(q) || t.definition.toLowerCase().includes(q));
  $('libraryRows').replaceChildren(...rows.map((t) => {
    const tr = el('tr');
    const name = el('td', '', t.name);
    if (t.definition) name.append(el('span', 'def-sm', cap(t.definition)));   // phones hide the column
    const level = el('td');
    level.append(chip(t.level));
    const def = el('td', 'def hide-sm', t.definition ? cap(t.definition) : '');
    const pos = el('td', 'num', t.drills ? String(t.drills) : 'rare');
    if (!t.drills) pos.classList.add('muted');
    const score = el('td');
    const entry = log[t.name];
    if (entry) score.append(meter(entry.found, entry.tries));
    else score.append(el('span', 'muted', 'Not yet'));
    const act = el('td');
    const b = button('Practice', () => startPractice(t.name), 'secondary small');
    b.setAttribute('aria-label', `Practice ${t.name}`);
    if (!t.drills) { b.disabled = true; b.title = 'No stored position yet: this one is rare'; }
    act.append(b);
    tr.append(name, level, def, pos, score, act);
    return tr;
  }));
  const tried = Object.keys(log).length;
  $('libraryFoot').textContent = `Showing ${rows.length} of ${techniques.length} techniques. You've practiced ${tried}.`;
  const positions = techniques.reduce((n, t) => n + t.drills, 0);
  $('libraryMeta').replaceChildren(
    metaItem('Techniques', String(techniques.length)),
    metaItem('Practice positions', String(positions)),
    metaItem('Practiced by you', String(tried)),
  );
  $('navDrills').textContent = techniques.length ? String(techniques.length) : '';
}

async function loadTechniques() {
  try {
    const res = await api('/api/techniques');
    techniques = res.techniques;
    for (const t of techniques) techLevel[t.name] = t.level;
    renderLibrary();
    render();
  } catch (e) {
    $('libraryFoot').textContent = `Couldn't load the techniques: ${e.message}`;
  }
}

$('levelFilters').addEventListener('click', (ev) => {
  const b = ev.target.closest('button');
  if (!b) return;
  library.level = b.dataset.level;
  $('levelFilters').querySelectorAll('button').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
  renderLibrary();
});
$('librarySearch').addEventListener('input', (ev) => { library.query = ev.target.value; renderLibrary(); });

// VIEWS (SIDEBAR NAVIGATION)
// --------------------------------------------------------------------
const VIEWS = { play: 'Play', practice: 'Practice library', guide: 'How it works' };

function show(view) {
  const name = VIEWS[view] ? view : 'play';
  for (const v of Object.keys(VIEWS)) $(`view-${v}`).hidden = v !== name;
  document.querySelectorAll('.nav-item').forEach((a) => {
    if (a.dataset.view === name) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  renderCrumbs(name);
  if (location.hash !== `#${name}`) window.history.replaceState(null, '', `#${name}`);
}

function renderCrumbs(name) {
  const home = el('a', '', 'Nodoku');
  home.href = '#play';
  const here = el('span', '', name === 'play' && state ? puzzleLabel() : VIEWS[name]);
  here.setAttribute('aria-current', 'page');
  $('crumbs').replaceChildren(home, el('span', 'sep', '/'), here);
}
window.addEventListener('hashchange', () => show(location.hash.slice(1)));

// TUTOR HEALTH (SIDEBAR FOOTER)
// --------------------------------------------------------------------
async function loadHealth() {
  try {
    const h = await api('/api/health');
    $('healthDot').className = 'dot ok';
    $('healthText').textContent = 'Tutor online';
    $('healthSub').textContent = h.ai ? 'AI wording on, fact-checked' : "Solver's own wording (no AI key)";
  } catch {
    $('healthDot').className = 'dot down';
    $('healthText').textContent = 'Tutor offline';
    $('healthSub').textContent = 'Start it with python3 app.py';
  }
}

// ENTER A PUZZLE: A THREE-STEP CHECK
// --------------------------------------------------------------------
const dialog = $('enterDialog');
let checked = null;                  // the server's answer once the checks pass

function setStep(n) {
  $('enterSteps').querySelectorAll('li').forEach((li) => {
    const k = Number(li.dataset.step);
    li.className = k < n ? 'done' : k === n ? 'current' : '';
  });
}

function checkRow(ok, text) {
  const li = el('li');
  const pill = el('span', `pill ${ok === true ? 'ok' : ok === false ? 'warn' : 'quiet'}`,
    ok === true ? 'Passed' : ok === false ? 'Failed' : 'Checking');
  li.append(pill, el('span', '', text));
  return li;
}

function resetEnter() {
  checked = null;
  setStep(1);
  $('enterChecks').hidden = true;
  $('enterChecks').replaceChildren();
  $('enterSubmit').textContent = 'Check puzzle';
  $('enterError').textContent = '';
}

$('enterText').addEventListener('input', () => {
  const n = [...$('enterText').value].filter((ch) => '0123456789._'.includes(ch)).length;
  $('enterCount').textContent = `${n} of 81 cells`;
  if (checked || !$('enterChecks').hidden) resetEnter();
});

$('enterBtn').addEventListener('click', () => {
  resetEnter();
  dialog.showModal();
  $('enterText').focus();
});
$('enterCancel').addEventListener('click', () => dialog.close());
$('enterCancelX').addEventListener('click', () => dialog.close());

$('enterForm').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  if (checked) {                                     // step 3: start
    load(checked.puzzle, { id: '', level: checked.level || '' });
    dialog.close();
    show('play');
    say(checked.level
      ? `Loaded. It's ${checked.level}: the hardest step is ${aOrAn(checked.hardest_technique)}.`
      : 'Loaded. Logic alone gets stuck partway; the tutor will say where.');
    return;
  }
  setStep(2);
  $('enterError').textContent = '';
  const text = $('enterText').value;
  const cellsIn = [...text].filter((ch) => '0123456789._'.includes(ch));
  const list = $('enterChecks');
  list.hidden = false;
  const rows = [];
  const has81 = cellsIn.length === 81;
  rows.push(checkRow(has81, `81 cells (found ${cellsIn.length})`));
  let noRepeats = false;
  let enough = false;
  if (has81) {
    const values = parse(text);
    noRepeats = values.every((v, i) => !v || clashes(values, i, v).length === 0);
    enough = values.filter(Boolean).length >= 17;
    rows.push(checkRow(noRepeats, 'No digit repeats in a row, column, or box'));
    rows.push(checkRow(enough, `At least 17 givens (has ${values.filter(Boolean).length})`));
  }
  const unique = checkRow(undefined, 'Exactly one solution');
  rows.push(unique);
  list.replaceChildren(...rows);
  if (!(has81 && noRepeats && enough)) {
    unique.replaceWith(checkRow(false, 'Exactly one solution (fix the items above first)'));
    return;
  }
  try {
    const res = await api('/api/puzzles/check', { puzzle: text });
    unique.replaceWith(checkRow(true, 'Exactly one solution'));
    list.append(checkRow(true, res.level
      ? `Rated ${res.level}: the hardest step is ${aOrAn(res.hardest_technique)}`
      : 'Logic alone gets stuck partway; the tutor will say where'));
    checked = res;
    setStep(3);
    $('enterSubmit').textContent = 'Start solving';
  } catch (e) {
    unique.replaceWith(checkRow(false, e.message));
  }
});

// WIRING
// --------------------------------------------------------------------
document.querySelectorAll('.pad button[data-digit]').forEach((b) => {
  b.addEventListener('click', () => place(Number(b.dataset.digit)));
});
$('undoBtn').addEventListener('click', undo);
$('restartBtn').addEventListener('click', restart);
$('marksBtn').addEventListener('click', cycleMarks);
$('notesBtn').addEventListener('click', toggleNotes);
$('checkBtn').addEventListener('click', async () => {
  const prev = settings.showWrong;
  const touched = Object.keys(marksToCheck()).length;
  settings.showWrong = true;
  await markWrong(true);
  settings.showWrong = prev;
  const parts = [];
  if (wrong.size) parts.push(`${wrong.size} wrong digit${wrong.size > 1 ? 's' : ''}, underlined`);
  if (marksWrong.size) {
    parts.push(`${marksWrong.size} cell${marksWrong.size > 1 ? "s'" : "'s"} marks leave out the answer, outlined`);
    note(`Checked: ${marksWrong.size} cell${marksWrong.size > 1 ? 's' : ''} of marks to fix`, 'warn');
  }
  if (parts.length) {
    say(`${cap(parts.join('; '))}.`);
    render();
    return;
  }
  say(touched ? 'No wrong digits, and your marks still include every answer.' : 'No wrong digits so far.');
  note('Checked: no wrong digits', 'tutor');
  render();
});
$('hintBtn').addEventListener('click', () => ask('hint'));
$('explainBtn').addEventListener('click', () => (
  practice && !practice.done ? revealPractice() : ask('explain')));
$('applyBtn').addEventListener('click', apply);
$('copyBtn').addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(state.puzzle);
    say('Puzzle string copied.');
  } catch {
    const range = document.createRange();
    range.selectNodeContents($('puzzleString'));
    window.getSelection().removeAllRanges();
    window.getSelection().addRange(range);
    say('Copying is blocked here, so the string is selected: press Ctrl+C or Cmd+C.');
  }
});
document.querySelectorAll('input[name="skill"]').forEach((r) => {
  r.addEventListener('change', () => { settings.skill = r.value; hint = null; render(); });
});

$('newBtn').addEventListener('click', async () => {
  const level = $('levelSelect').value;
  try {
    busy = true;
    $('newBtn').disabled = true;
    grid.setAttribute('aria-busy', 'true');
    show('play');
    say('Making a new puzzle...');
    const p = await api(`/api/puzzles/generate?level=${encodeURIComponent(level)}`);
    load(p.puzzle, { id: p.id, level: p.level, source: p.source });
    say('');
    select(40);
  } catch (e) {
    say(e.message);
  } finally {
    busy = false;
    $('newBtn').disabled = false;
    grid.removeAttribute('aria-busy');
  }
});

// shortcuts work anywhere on the page, except while typing in a field
document.addEventListener('keydown', (ev) => {
  if (dialog.open || ev.target.closest('input, textarea, select')) return;
  if ($('view-play').hidden) return;
  if (ev.altKey || (ev.ctrlKey && ev.key !== 'z') || (ev.metaKey && ev.key !== 'z')) return;
  const onGrid = grid.contains(ev.target);
  const r = Math.floor(selected / 9), c = selected % 9;
  const moves = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] };
  if (moves[ev.key]) {
    if (!onGrid) return;                       // arrows scroll the page elsewhere
    ev.preventDefault();
    const [dr, dc] = moves[ev.key];
    select(((r + dr + 9) % 9) * 9 + ((c + dc + 9) % 9));
  } else if (/^[1-9]$/.test(ev.key)) {
    place(Number(ev.key));
  } else if (['Backspace', 'Delete', '0'].includes(ev.key)) {
    ev.preventDefault();
    place(0);
  } else if (ev.key === 'h') {
    ask('hint');
  } else if (ev.key === 'e') {
    $('explainBtn').click();
  } else if (ev.key === 'a') {
    apply();
  } else if (ev.key === 'n') {
    toggleNotes();
  } else if (ev.key === 'u' || (ev.key === 'z' && (ev.ctrlKey || ev.metaKey))) {
    ev.preventDefault();
    undo();
  }
});

// refresh relative timestamps
setInterval(() => { if (state && !$('view-play').hidden) { renderActivity(); renderHeader(parse(state.values), parse(state.puzzle)); } }, 30000);

// START
// --------------------------------------------------------------------
loadHealth();
loadTechniques();
if (restore()) {
  render();
} else {
  api('/api/puzzles/random?level=easy')
    .then((p) => { load(p.puzzle, { id: p.id, level: p.level }); show(location.hash.slice(1)); })
    .catch((e) => say(e.message));
}
show(location.hash.slice(1));

// expose session state for browser regression tests only
window.nodoku = { get state() { return state; }, get notesMode() { return notesMode; }, boxOf, BOXES, restart };
