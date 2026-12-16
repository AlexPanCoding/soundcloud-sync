import {test} from 'node:test';
import assert from 'node:assert/strict';
import {merge, keyed, unkeyed, view, tidy, changed} from '../src/cues.js';

const A = {ms: 1000, name: 'A', color: '#28e214'}, B = {ms: 2000, name: 'B', color: '#28e214'}, C = {ms: 3000, name: 'C', color: '#28e214'};

test('merge: only one side changed', () => {
  assert.deepEqual(merge({'hot:A': A}, {'hot:A': B}, {'hot:A': A}, 5, () => 0).want, {'hot:A': B});    // phone moved it
  assert.deepEqual(merge({'hot:A': A}, {'hot:A': A}, {'hot:A': C}, 5, () => 0).want, {'hot:A': C});    // Mac moved it
  assert.deepEqual(merge({'hot:A': A}, {'hot:A': null}, {'hot:A': A}, 5, () => 0).want, {'hot:A': null}); // phone deleted
  assert.deepEqual(merge({}, {'hot:B': B}, {}, 5, () => 0).want, {'hot:B': B});
});

test('merge: both changed, newest edit wins and the other is kept', () => {
  const newer = merge({'hot:A': A}, {'hot:A': B}, {'hot:A': C}, 10, () => 5);
  assert.deepEqual(newer.want, {'hot:A': B});
  assert.deepEqual(newer.conflicts, [{key: 'hot:A', kept: B, lost: C, mine: true}]);
  const older = merge({'hot:A': A}, {'hot:A': B}, {'hot:A': C}, 4, () => 5);
  assert.deepEqual(older.want, {'hot:A': C});
  assert.deepEqual(older.conflicts, [{key: 'hot:A', kept: C, lost: B, mine: false}]);
  assert.equal(merge({'hot:A': A}, {'hot:A': B}, {'hot:A': B}, 1, () => 9).conflicts.length, 0); // same change both sides
});

test('keyed and unkeyed: the phone form round trips, shift applied', () => {
  const pads = [{s: 1.5, name: 'Drop', code: 1}, null, null, null, null, null, null, {ms: 9000}];
  const k = keyed(pads, [{s: 0.25}], 0.1);
  assert.equal(k['hot:A'].ms, 1600);
  assert.equal(k['hot:H'].ms, 9000);
  assert.equal(k['mem:350'].ms, 350);
  assert.equal(keyed([null], [], 0), null);
  assert.equal(keyed(pads, Array(65).fill({s: 1}), 0), null);
  assert.deepEqual(keyed(unkeyed(k).pads, unkeyed(k).mem, 0), k);
  assert.equal(view(k, {shift: 0.1}).pads[0].s, 1.5);
});

test('tidy refuses keys and values that are not cues', () => {
  assert.throws(() => tidy({'hot:Z': A}));
  assert.throws(() => tidy({'hot:A': {ms: -1}}));
  assert.throws(() => tidy({'hot:A': {ms: 1, color: 'red;'}}));
  assert.deepEqual(changed({'hot:A': A}, {'hot:A': {...A}}), []);
});
