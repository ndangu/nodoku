// DOM-independent board operations for local validation and pencil marks.
// Matches board.py cell numbering, houses, and peers; test_core.mjs checks
// candidate and placement parity with the Python engine.

export const ROWS = Array.from({ length: 9 }, (_, r) =>
  Array.from({ length: 9 }, (_, c) => r * 9 + c));
export const COLS = Array.from({ length: 9 }, (_, c) =>
  Array.from({ length: 9 }, (_, r) => r * 9 + c));
export const BOXES = Array.from({ length: 9 }, (_, b) =>
  Array.from({ length: 9 }, (_, i) =>
    (Math.floor(b / 3) * 3 + Math.floor(i / 3)) * 9 + (b % 3) * 3 + (i % 3)));

// peers[cell] = the 20 cells sharing its row, column, or box
export const PEERS = Array.from({ length: 81 }, (_, cell) => {
  const r = Math.floor(cell / 9), c = cell % 9;
  const b = Math.floor(r / 3) * 3 + Math.floor(c / 3);
  const set = new Set([...ROWS[r], ...COLS[c], ...BOXES[b]]);
  set.delete(cell);
  return [...set].sort((x, y) => x - y);
});

export const boxOf = (cell) =>
  Math.floor(Math.floor(cell / 9) / 3) * 3 + Math.floor((cell % 9) / 3);

export const cellName = (cell) =>
  `r${Math.floor(cell / 9) + 1}c${(cell % 9) + 1}`;

/** Parse 81 cells ('0', '.' or '_' empty; other characters ignored). */
export function parse(text) {
  const cells = [...String(text)].filter((ch) => '0123456789._'.includes(ch));
  if (cells.length !== 81) {
    throw new Error(`expected 81 cells, got ${cells.length}`);
  }
  return cells.map((ch) => ('._'.includes(ch) ? 0 : Number(ch)));
}

export const encode = (values) => values.join('');

/** Candidates per cell: digits no peer holds, minus applied eliminations. */
export function candidates(values, eliminated = []) {
  const out = values.map((v, cell) => {
    if (v) return new Set();
    const used = new Set(PEERS[cell].map((p) => values[p]));
    return new Set([1, 2, 3, 4, 5, 6, 7, 8, 9].filter((d) => !used.has(d)));
  });
  for (const [cell, digit] of eliminated) out[cell].delete(digit);
  return out;
}

/** Peers that already hold `digit` (a non-empty list means: refuse it). */
export const clashes = (values, cell, digit) =>
  PEERS[cell].filter((p) => values[p] === digit);

// PENCIL MARKS: THE COMPUTER'S (EDITABLE) AND YOUR OWN
// --------------------------------------------------------------------
//
// state.notes = { mine: { cell: '135' }, erased: { cell: '2' } }: your own marks,
// and the computer's marks you erased. they live in the state -> undo, restart
// and saving cover them. the server never reads them -> hints and practice
// grading always use the solver's own candidates.

export const MARK_MODES = ['auto', 'mine'];   // pencil marks on (the computer's), off (yours)
export const emptyNotes = () => ({ mine: {}, erased: {} });
const notesOf = (state) => state.notes || emptyNotes();
const digitsOf = (text = '') => new Set([...text].map(Number));
const textOf = (set) => [...set].sort((a, b) => a - b).join('');

function withDigits(map, cell, set) {
  const next = { ...map };
  if (set.size) next[cell] = textOf(set);
  else delete next[cell];
  return next;
}

/** The marks one cell shows: the computer's minus your erasures, yours, or none. */
export function shownMarks(state, cell, mode, cands) {
  const notes = notesOf(state);
  if (mode === 'mine') return digitsOf(notes.mine[cell]);
  if (mode !== 'auto') return new Set();
  const gone = digitsOf(notes.erased[cell]);
  return new Set([...cands[cell]].filter((d) => !gone.has(d)));
}

/**
 * Add or remove one mark and return the new state, or null if nothing changes.
 * In 'auto' only the computer's candidates can be erased or brought back.
 */
export function toggleMark(state, cell, digit, mode, cands) {
  const notes = notesOf(state);
  let key = '';
  if (mode === 'mine') key = 'mine';
  else if (mode === 'auto' && cands[cell].has(digit)) key = 'erased';
  if (!key) return null;
  const set = digitsOf(notes[key][cell]);
  if (set.has(digit)) set.delete(digit);
  else set.add(digit);
  return { ...state, notes: { ...notes, [key]: withDigits(notes[key], cell, set) } };
}

/** Clear your edits in one cell (the computer's marks come back); null if none. */
export function clearMarks(state, cell, mode) {
  const notes = notesOf(state);
  const key = mode === 'mine' ? 'mine' : 'erased';
  if (!notes[key][cell]) return null;
  return { ...state, notes: { ...notes, [key]: withDigits(notes[key], cell, new Set()) } };
}

// clear the placed cell and remove its digit from peer pencil marks
function notesAfterPlacing(notes, cell, digit) {
  const mine = { ...notes.mine };
  const erased = { ...notes.erased };
  delete mine[cell];
  delete erased[cell];
  for (const p of PEERS[cell]) {
    if (!mine[p]) continue;
    const set = digitsOf(mine[p]);
    set.delete(digit);
    if (set.size) mine[p] = textOf(set);
    else delete mine[p];
  }
  return { mine, erased };
}

/**
 * Apply a verified step to a state and return the new state.
 * The state is {puzzle, values, eliminated, notes}; nothing is mutated, so
 * the old state can sit on the undo stack as it is.
 */
export function applyStep(state, step) {
  const values = parse(state.values);
  let notes = notesOf(state);
  for (const { cell, digit } of step.placements) {
    values[cell] = digit;
    notes = notesAfterPlacing(notes, cell, digit);
  }
  const keep = state.eliminated.filter(([cell]) => !values[cell]);
  const added = step.eliminations
    .filter(({ cell }) => !values[cell])
    .map(({ cell, digit }) => [cell, digit]);
  // remove solver-proven eliminations from user-authored marks
  let mine = notes.mine;
  for (const [cell, digit] of added) {
    const set = digitsOf(mine[cell]);
    if (set.delete(digit)) mine = withDigits(mine, cell, set);
  }
  return {
    ...state, values: encode(values), eliminated: [...keep, ...added],
    notes: { ...notes, mine },
  };
}

/** Place (or with digit 0, erase) one cell; returns the new state. */
export function setCell(state, cell, digit) {
  const values = parse(state.values);
  values[cell] = digit;
  const eliminated = state.eliminated.filter(([c]) => c !== cell);
  const notes = digit ? notesAfterPlacing(notesOf(state), cell, digit) : notesOf(state);
  return { ...state, values: encode(values), eliminated, notes };
}


/**
 * Grade a practice answer against the solver's step.
 *
 * The player marks the cells where the move happens: the cell a placement
 * fills, or every cell an elimination touches. For a placement they also
 * pick the digit; for an elimination of one digit everywhere, the digit
 * must match too. Eliminations of several digits (like a Hidden Pair
 * clearing extra candidates) are graded on the cells alone.
 *
 * Returns {correct, missing, extra, digitWanted, digitRight}.
 */
export function gradeAnswer(step, picked, digit) {
  const want = new Set(step.result_cells);
  const missing = [...want].filter((c) => !picked.has(c)).sort((a, b) => a - b);
  const extra = [...picked].filter((c) => !want.has(c)).sort((a, b) => a - b);
  const digits = new Set(step.placements.length
    ? step.placements.map((p) => p.digit)
    : step.eliminations.map((e) => e.digit));
  const digitWanted = digits.size === 1;
  const digitRight = !digitWanted || digits.has(digit);
  return {
    correct: missing.length === 0 && extra.length === 0 && digitRight,
    missing, extra, digitWanted, digitRight,
  };
}
