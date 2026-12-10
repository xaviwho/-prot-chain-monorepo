/**
 * Canonical JSON serialisation and hashing for provenance records.
 *
 * WHY THIS EXISTS
 * ---------------
 * Stage results were hashed with a bare `JSON.stringify(obj)`. That is not a
 * stable function of the data: JSON.stringify emits keys in insertion order,
 * so two runs that produce identical results can hash differently purely
 * because an object was assembled in a different order. A hash that is not a
 * function of the data alone cannot support a verification claim — an
 * independent party recomputing it would disagree with us for no scientific
 * reason.
 *
 * This module defines one canonical byte-level form, following RFC 8785
 * (JSON Canonicalization Scheme):
 *   - object keys sorted by UTF-16 code unit
 *   - no insignificant whitespace
 *   - `undefined` members dropped (as JSON.stringify does)
 *   - arrays keep their order (order is data)
 *
 * CROSS-LANGUAGE NOTE
 * -------------------
 * Hashing happens only here, in JavaScript. The Python service builds
 * provenance *records* but never hashes them, because Python and JavaScript
 * do not always render the same float identically, and a verifier that
 * disagreed with the committer about a trailing digit would report a false
 * mismatch. Any third-party verifier must canonicalise per RFC 8785.
 */
import crypto from 'crypto';

/** Envelope format this module produces. Bumped when the hashed bytes change. */
export const ENVELOPE_VERSION = '3.0';

/** Recorded alongside every hash so a verifier knows how to recompute it. */
export const HASH_ALGORITHM = 'sha256/rfc8785';

/**
 * Serialise a value to its canonical JSON form.
 *
 * @param {*} value
 * @returns {string} canonical JSON text
 * @throws {TypeError} on values with no stable representation
 */
export function canonicalize(value) {
  const out = encode(value);
  if (out === undefined) {
    throw new TypeError('Cannot canonicalize a top-level undefined/function/symbol');
  }
  return out;
}

function encode(value) {
  if (value === null) return 'null';

  const type = typeof value;

  if (type === 'boolean') return value ? 'true' : 'false';

  if (type === 'number') {
    // NaN and +/-Infinity have no JSON representation. JSON.stringify
    // silently turns them into null, which would make two different
    // results hash the same. Refuse instead.
    if (!Number.isFinite(value)) {
      throw new TypeError(`Cannot canonicalize non-finite number: ${value}`);
    }
    // Normalise -0 to 0; they are numerically equal and must not differ.
    return Object.is(value, -0) ? '0' : String(value);
  }

  if (type === 'string') return JSON.stringify(value);

  if (type === 'bigint') {
    throw new TypeError('Cannot canonicalize BigInt: no JSON representation');
  }

  if (type === 'undefined' || type === 'function' || type === 'symbol') {
    return undefined; // dropped by the caller
  }

  if (Array.isArray(value)) {
    // Array holes and undefined entries become null, matching JSON.stringify.
    const items = value.map((item) => {
      const encoded = encode(item);
      return encoded === undefined ? 'null' : encoded;
    });
    return `[${items.join(',')}]`;
  }

  if (value instanceof Date) return JSON.stringify(value.toISOString());

  if (type === 'object') {
    // toJSON is honoured so Dates and similar behave as in JSON.stringify.
    if (typeof value.toJSON === 'function') return encode(value.toJSON());

    const keys = Object.keys(value).sort(compareCodeUnits);
    const parts = [];
    for (const key of keys) {
      const encoded = encode(value[key]);
      if (encoded === undefined) continue; // drop undefined members
      parts.push(`${JSON.stringify(key)}:${encoded}`);
    }
    return `{${parts.join(',')}}`;
  }

  throw new TypeError(`Cannot canonicalize value of type ${type}`);
}

/**
 * RFC 8785 sorts by UTF-16 code unit. JavaScript's default `Array#sort`
 * comparator already compares strings by code unit, but `localeCompare` and
 * collator-based sorting do not — this is explicit so it cannot drift.
 */
function compareCodeUnits(a, b) {
  if (a === b) return 0;
  return a < b ? -1 : 1;
}

/**
 * SHA-256 of a value's canonical JSON form.
 *
 * @param {*} value
 * @returns {string} lowercase hex digest, no prefix
 */
export function canonicalHash(value) {
  return crypto.createHash('sha256').update(canonicalize(value), 'utf8').digest('hex');
}

/**
 * Compare two hashes without leaking timing information.
 * Not security-critical here, but these are integrity claims and the
 * constant-time form costs nothing.
 *
 * @param {string} a
 * @param {string} b
 * @returns {boolean}
 */
export function hashesEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  const bufA = Buffer.from(a.toLowerCase(), 'utf8');
  const bufB = Buffer.from(b.toLowerCase(), 'utf8');
  if (bufA.length !== bufB.length) return false;
  return crypto.timingSafeEqual(bufA, bufB);
}
