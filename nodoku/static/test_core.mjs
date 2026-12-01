// node --test static/test_core.mjs
// Compare local board operations against Python-generated fixtures.
// test_web.py writes core_fixture.json before the parity checks.
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import { test } from 'node:test';

import {
  BOXES, COLS, PEERS, ROWS, applyStep, candidates, cellName, clashes,
  parse, setCell,
} from './core.js';

const FIXTURE = new URL('./core_fixture.json', import.meta.url);

test('houses and peers match the Python tables', { skip: !existsSync(FIXTURE) }, () => {
  const fx = JSON.parse(readFileSync(FIXTURE, 'utf8'));
  assert.deepEqual(ROWS, fx.rows);
  assert.deepEqual(COLS, fx.cols);
  assert.deepEqual(BOXES, fx.boxes);
  assert.deepEqual(PEERS, fx.peers);
});

test('candidates match the engine at every step of real solves', { skip: !existsSync(FIXTURE) }, () => {
  const fx = JSON.parse(readFileSync(FIXTURE, 'utf8'));
  let checked = 0;
  for (const run of fx.runs) {
    let state = { puzzle: run.puzzle, values: run.puzzle, eliminated: [] };
    for (const frame of run.frames) {
      state = applyStep(state, frame.step);
      const got = candidates(parse(state.values), state.eliminated)
        .map((s) => [...s].sort());
      assert.deepEqual(got, frame.candidates, `${run.puzzle} after ${frame.step.technique}`);
      checked += 1;
    }
  }
  assert.ok(checked > 100);
});

test('clashes finds the peers holding a digit', () => {
  const values = parse('5'.padEnd(81, '0'));
  assert.deepEqual(clashes(values, 2, 5), [0]);
  assert.deepEqual(clashes(values, 2, 4), []);
  assert.deepEqual(clashes(values, 80, 5), []);
});

test('setCell drops eliminations on the cell it fills and never mutates', () => {
  const state = { puzzle: '0'.repeat(81), values: '0'.repeat(81), eliminated: [[3, 1], [4, 2]] };
  const next = setCell(state, 3, 7);
  assert.equal(next.values[3], '7');
  assert.deepEqual(next.eliminated, [[4, 2]]);
  assert.equal(state.values[3], '0');
});

test('parse and names', () => {
  assert.throws(() => parse('123'), /81 cells/);
  assert.equal(parse('.'.repeat(81)).every((v) => v === 0), true);
  assert.equal(cellName(0), 'r1c1');
  assert.equal(cellName(80), 'r9c9');
});

test('gradeAnswer: placements need the cell and the digit', async () => {
  const { gradeAnswer } = await import('./core.js');
  const step = { result_cells: [40], placements: [{ cell: 40, digit: 5 }], eliminations: [] };
  assert.equal(gradeAnswer(step, new Set([40]), 5).correct, true);
  assert.equal(gradeAnswer(step, new Set([40]), 4).digitRight, false);
  assert.deepEqual(gradeAnswer(step, new Set([41]), 5).missing, [40]);
  assert.deepEqual(gradeAnswer(step, new Set([40, 41]), 5).extra, [41]);
});

test('gradeAnswer: one-digit eliminations check the digit, mixed ones only cells', async () => {
  const { gradeAnswer } = await import('./core.js');
  const one = { result_cells: [3, 4], placements: [], eliminations: [{ cell: 3, digit: 7 }, { cell: 4, digit: 7 }] };
  assert.equal(gradeAnswer(one, new Set([3, 4]), 7).correct, true);
  assert.equal(gradeAnswer(one, new Set([3, 4]), 0).correct, false);
  const mixed = { result_cells: [3], placements: [], eliminations: [{ cell: 3, digit: 1 }, { cell: 3, digit: 8 }] };
  const g = gradeAnswer(mixed, new Set([3]), 0);
  assert.equal(g.correct, true);
  assert.equal(g.digitWanted, false);
});

// PENCIL MARKS AND PLAIN-WORD MOVES
// --------------------------------------------------------------------
test('your marks: toggle, clear, and nothing mutated', async () => {
  const { toggleMark, clearMarks, shownMarks, candidates: cands } = await import('./core.js');
  const state = { puzzle: '0'.repeat(81), values: '0'.repeat(81), eliminated: [] };
  const c = cands(parse(state.values));
  const one = toggleMark(state, 10, 5, 'mine', c);
  const two = toggleMark(one, 10, 3, 'mine', c);
  assert.deepEqual([...shownMarks(two, 10, 'mine', c)], [3, 5]);
  assert.equal(two.notes.mine[10], '35');
  assert.deepEqual([...shownMarks(toggleMark(two, 10, 5, 'mine', c), 10, 'mine', c)], [3]);
  assert.equal(clearMarks(two, 10, 'mine').notes.mine[10], undefined);
  assert.equal(clearMarks(state, 10, 'mine'), null);
  assert.equal(state.notes, undefined);
  assert.equal(one.notes.mine[10], '5');
});

test("the computer's marks: erase one, bring it back, never add a new one", async () => {
  const { toggleMark, clearMarks, shownMarks, candidates: cands } = await import('./core.js');
  const values = parse('5'.padEnd(81, '0'));
  const state = { puzzle: encodeValues(values), values: encodeValues(values), eliminated: [] };
  const c = cands(values);
  assert.equal(c[1].has(5), false);
  assert.equal(toggleMark(state, 1, 5, 'auto', c), null);        // 5 can't go there
  const erased = toggleMark(state, 1, 4, 'auto', c);
  assert.equal(shownMarks(erased, 1, 'auto', c).has(4), false);
  assert.equal(shownMarks(erased, 1, 'auto', c).size, 7);
  assert.equal(shownMarks(toggleMark(erased, 1, 4, 'auto', c), 1, 'auto', c).has(4), true);
  assert.equal(shownMarks(clearMarks(erased, 1, 'auto'), 1, 'auto', c).size, 8);
  assert.equal(shownMarks(erased, 1, 'off', c).size, 0);
  assert.equal(toggleMark(state, 1, 4, 'off', c), null);
});

test('placing a digit clears it from your marks in its row, column and box', async () => {
  const { toggleMark, candidates: cands } = await import('./core.js');
  const blank = { puzzle: '0'.repeat(81), values: '0'.repeat(81), eliminated: [] };
  const c = cands(parse(blank.values));
  let s = toggleMark(blank, 0, 7, 'mine', c);
  s = toggleMark(s, 1, 7, 'mine', c);                 // a peer of r1c1
  s = toggleMark(s, 1, 2, 'mine', c);
  s = toggleMark(s, 80, 7, 'mine', c);                // not a peer
  const placed = setCell(s, 0, 7);
  assert.equal(placed.notes.mine[0], undefined);      // the filled cell keeps none
  assert.equal(placed.notes.mine[1], '2');
  assert.equal(placed.notes.mine[80], '7');
  assert.equal(setCell(placed, 0, 0).notes.mine[1], '2');   // erasing keeps marks
});

test('applying a step updates your marks the same way', async () => {
  const { toggleMark, candidates: cands } = await import('./core.js');
  const blank = { puzzle: '0'.repeat(81), values: '0'.repeat(81), eliminated: [] };
  const c = cands(parse(blank.values));
  let s = toggleMark(blank, 9, 4, 'mine', c);
  s = toggleMark(s, 9, 6, 'mine', c);
  s = toggleMark(s, 2, 6, 'mine', c);
  const step = { placements: [{ cell: 0, digit: 6 }], eliminations: [{ cell: 9, digit: 4 }] };
  const next = applyStep(s, step);
  assert.equal(next.notes.mine[9], undefined);        // 6 placed in its box, 4 eliminated
  assert.equal(next.notes.mine[2], undefined);
  assert.deepEqual(next.eliminated, [[9, 4]]);
});

function encodeValues(values) { return values.join(''); }
