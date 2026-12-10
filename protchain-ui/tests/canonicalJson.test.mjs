/**
 * Tests for canonical JSON hashing.
 *
 * These pin the property the verification claim rests on: the hash is a
 * function of the DATA, not of how the object happened to be built. Run with
 *   npm test
 * from protchain-ui. No test framework: node:test is built in.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';

import {
  canonicalize,
  canonicalHash,
  hashesEqual,
  ENVELOPE_VERSION,
  HASH_ALGORITHM,
} from '../src/lib/canonicalJson.mjs';

// ── The bug this module exists to fix ────────────────────────

test('key insertion order does not change the hash', () => {
  const a = { stage: 'virtual_screening', score: 0.82, id: 'wf-1' };
  const b = { id: 'wf-1', score: 0.82, stage: 'virtual_screening' };

  // The old implementation used JSON.stringify, which fails this.
  assert.notEqual(JSON.stringify(a), JSON.stringify(b), 'precondition: insertion order differs');
  assert.equal(canonicalHash(a), canonicalHash(b));
});

test('nested key order does not change the hash', () => {
  const a = { outer: { z: 1, a: { y: 2, b: 3 } }, list: [{ q: 1, p: 2 }] };
  const b = { list: [{ p: 2, q: 1 }], outer: { a: { b: 3, y: 2 }, z: 1 } };
  assert.equal(canonicalHash(a), canonicalHash(b));
});

test('array order DOES change the hash (order is data)', () => {
  assert.notEqual(canonicalHash({ hits: [1, 2, 3] }), canonicalHash({ hits: [3, 2, 1] }));
});

// ── Serialisation shape ──────────────────────────────────────

test('canonical form sorts keys and emits no whitespace', () => {
  assert.equal(canonicalize({ b: 1, a: 2 }), '{"a":2,"b":1}');
});

test('keys sort by UTF-16 code unit, not locale', () => {
  // Under a locale-aware collator 'a' sorts before 'B'; by code unit it does not.
  assert.equal(canonicalize({ a: 1, B: 2 }), '{"B":2,"a":1}');
});

test('undefined members are dropped, undefined array entries become null', () => {
  assert.equal(canonicalize({ a: undefined, b: 1 }), '{"b":1}');
  assert.equal(canonicalize([1, undefined, 2]), '[1,null,2]');
});

test('null is preserved and is distinct from absent', () => {
  assert.equal(canonicalize({ a: null }), '{"a":null}');
  assert.notEqual(canonicalHash({ a: null }), canonicalHash({}));
});

test('negative zero normalises to zero', () => {
  assert.equal(canonicalHash({ v: -0 }), canonicalHash({ v: 0 }));
});

test('Date serialises as an ISO string', () => {
  const d = new Date('2026-12-10T00:00:00.000Z');
  assert.equal(canonicalize({ t: d }), '{"t":"2026-12-10T00:00:00.000Z"}');
});

test('unicode strings are escaped identically regardless of source', () => {
  assert.equal(canonicalHash({ s: 'café' }), canonicalHash({ s: 'café' }));
});

// ── Refusals: values with no stable representation ───────────

test('non-finite numbers are refused rather than silently becoming null', () => {
  // JSON.stringify turns all three into null, which would make three
  // different results share one hash.
  assert.equal(JSON.stringify({ v: NaN }), '{"v":null}');
  for (const v of [NaN, Infinity, -Infinity]) {
    assert.throws(() => canonicalHash({ v }), TypeError);
  }
});

test('BigInt is refused', () => {
  assert.throws(() => canonicalHash({ v: 1n }), TypeError);
});

test('top-level undefined is refused', () => {
  assert.throws(() => canonicalize(undefined), TypeError);
});

// ── Hash output ──────────────────────────────────────────────

test('hash is a lowercase sha256 hex digest of the canonical bytes', () => {
  const value = { b: 2, a: 1 };
  const expected = crypto.createHash('sha256').update('{"a":1,"b":2}', 'utf8').digest('hex');
  assert.equal(canonicalHash(value), expected);
  assert.match(canonicalHash(value), /^[0-9a-f]{64}$/);
});

test('hash is stable across repeated calls', () => {
  const value = { nested: { x: [1, { y: 2 }] }, s: 'z' };
  assert.equal(canonicalHash(value), canonicalHash(value));
});

test('a changed value changes the hash', () => {
  assert.notEqual(canonicalHash({ score: 0.82 }), canonicalHash({ score: 0.83 }));
});

// ── hashesEqual ──────────────────────────────────────────────

test('hashesEqual is case-insensitive and rejects mismatched input', () => {
  const h = canonicalHash({ a: 1 });
  assert.equal(hashesEqual(h, h.toUpperCase()), true);
  assert.equal(hashesEqual(h, canonicalHash({ a: 2 })), false);
  assert.equal(hashesEqual(h, 'short'), false, 'differing length must not throw');
  assert.equal(hashesEqual(h, null), false);
  assert.equal(hashesEqual(undefined, undefined), false);
});

// ── Constants the envelope and verifier agree on ─────────────

test('envelope version is 3.0 and names its hash algorithm', () => {
  assert.equal(ENVELOPE_VERSION, '3.0');
  assert.equal(HASH_ALGORITHM, 'sha256/rfc8785');
});

// ── The separation the envelope relies on ────────────────────

test('results hash is unaffected by the provenance record beside it', () => {
  // Provenance carries a wall-clock timestamp. If it were folded into
  // resultsHash, two identical computations would hash differently and the
  // reproducibility claim would be empty.
  const results = { hits: [{ id: 'A', score: 0.9 }] };
  const stageA = { ...results, provenance: { computed_at: '2026-12-10T00:00:00Z' } };
  const stageB = { ...results, provenance: { computed_at: '2026-12-11T09:30:00Z' } };

  const { provenance: _a, ...strippedA } = stageA;
  const { provenance: _b, ...strippedB } = stageB;

  assert.equal(canonicalHash(strippedA), canonicalHash(strippedB));
  assert.notEqual(canonicalHash(stageA.provenance), canonicalHash(stageB.provenance));
});
