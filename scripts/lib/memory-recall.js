'use strict';

/**
 * Ranking for the Memory Vault: which records answer a question, and which of
 * them a later record corrects.
 *
 * It needs no model, network or index. The word statistics come from the
 * records being searched, so they are always current.
 */

const CORRECTION_TAG = 'correction';

// BM25 constants: how fast repeats stop counting, and how much length matters.
const REPEAT_LIMIT = 1.2;
const LENGTH_WEIGHT = 0.6;
const FIELD_WEIGHTS = Object.freeze({ title: 3, tags: 2.5, body: 1, about: 1 });
const WORD_START_WEIGHT = 0.5;
const MIN_WORD_START_CHARS = 3;
// The share of a question's meaning that a record must cover to count as an answer.
const MIN_COVERAGE = 0.34;
// A long task cannot be covered by one short note, so only its rarest words are asked for.
const MAX_ASKED_WORDS = 4;
// In a small vault every word looks common. Judge rarity as if there were at least this many records.
const MIN_COLLECTION = 50;

const QUESTION_WORDS = new Set((
  'a about all an and any are as at away be been before by can could did do does for from had has have how i '
  + 'if in into is it its long many me much must my no not of on or our should so than that the their them then '
  + 'there these they this to us use used was we were what when where which who whom why will with would you your'
).split(' '));

function stem(word) {
  if (word.length < 4 || !/^[a-z]+$/.test(word)) return word;
  let root = word;
  if (/(?:ss|us|is)$/.test(root)) return root;
  if (root.endsWith('ies') && root.length > 4) return `${root.slice(0, -3)}y`;
  if (/(?:ches|shes|sses|xes|zes)$/.test(root)) root = root.slice(0, -2);
  else if (root.endsWith('s')) root = root.slice(0, -1);
  const ending = /(?:ing|ed)$/.exec(root);
  if (ending && root.length - ending[0].length >= 3 && /[aeiouy]/.test(root.slice(0, ending.index))) {
    root = root.slice(0, ending.index);
    if (/([^aeiouls])\1$/.test(root)) root = root.slice(0, -1);
  }
  return root.length > 3 && root.endsWith('e') ? root.slice(0, -1) : root;
}

/** Split text into search terms. Joined names also give their parts. */
function terms(text) {
  const words = String(text || '').match(/[\p{L}\p{N}]+(?:[._-][\p{L}\p{N}]+)*/gu) || [];
  return words.flatMap(word => {
    const parts = word
      .replace(/([\p{Ll}\p{N}])(\p{Lu})/gu, '$1 $2')
      .split(/[ ._-]+/)
      .map(part => stem(part.toLowerCase()));
    return parts.length > 1 ? [word.toLowerCase(), ...parts] : parts;
  });
}

function questionTerms(query) {
  const words = String(query || '').match(/\S+/gu) || [];
  const meaningful = words.filter(word => !QUESTION_WORDS.has(word.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '')));
  return Array.from(new Set(terms((meaningful.length > 0 ? meaningful : words).join(' '))));
}

function describe(entry) {
  const { memory } = entry;
  const fields = {
    title: terms(memory.title),
    tags: memory.tags.flatMap(terms),
    body: terms(memory.body),
    about: [memory.kind, memory.scope, memory.sourceHarness, ...memory.targetHarnesses],
  };
  const weights = new Map();
  let length = 0;
  for (const [field, words] of Object.entries(fields)) {
    if (field !== 'about') length += words.length;
    for (const word of words) weights.set(word, (weights.get(word) || 0) + FIELD_WEIGHTS[field]);
  }
  return { entry, weights, length, text: `${memory.title}\n${memory.body}`.toLowerCase() };
}

/** How strongly one record uses a term: exactly, or as the start of a word. */
function termWeight(document, term) {
  const exact = document.weights.get(term);
  if (exact) return exact;
  // Languages written without spaces have no word boundaries to match on.
  if (/[^\p{Script=Latin}\p{N}._-]/u.test(term)) return document.text.includes(term) ? 1 : 0;
  if (term.length < MIN_WORD_START_CHARS) return 0;
  let best = 0;
  for (const [word, weight] of document.weights) {
    if (word.startsWith(term)) best = Math.max(best, weight * WORD_START_WEIGHT);
  }
  return best;
}

/** Return the entries that answer the query, each with a score above zero. */
function scoreEntries(entries, query) {
  const wanted = questionTerms(query);
  if (wanted.length === 0 || entries.length === 0) return [];
  const documents = entries.map(describe);
  const averageLength = documents.reduce((sum, document) => sum + document.length, 0) / documents.length || 1;
  const uses = wanted.map(term => documents.map(document => termWeight(document, term)));
  const collection = Math.max(documents.length, MIN_COLLECTION);
  const rarity = uses.map(weights => {
    const count = weights.filter(weight => weight > 0).length;
    return Math.log(1 + (collection - count + 0.5) / (count + 0.5));
  });
  const wholeQuestion = [...rarity]
    .sort((left, right) => right - left)
    .slice(0, MAX_ASKED_WORDS)
    .reduce((sum, value) => sum + value, 0);

  return documents.flatMap((document, index) => {
    const lengthFactor = REPEAT_LIMIT * (1 - LENGTH_WEIGHT + LENGTH_WEIGHT * (document.length / averageLength));
    let score = 0;
    let covered = 0;
    wanted.forEach((_, position) => {
      const weight = uses[position][index];
      if (weight === 0) return;
      covered += rarity[position];
      score += rarity[position] * ((weight * (REPEAT_LIMIT + 1)) / (weight + lengthFactor));
    });
    const coverage = Math.min(1, covered / wholeQuestion);
    if (coverage < MIN_COVERAGE) return [];
    return [{ ...document.entry, score: Number((score * coverage).toFixed(4)) }];
  });
}

/**
 * Map each corrected record to the newest corrections of it.
 *
 * A record corrects the records it links to when it carries the correction tag,
 * is in the same scope and is not older. Nothing is reviewed in the vault, so a
 * correction is a claim: callers label the older record and never hide it.
 */
function findCorrections(entries) {
  const byId = new Map(entries.map(({ memory }) => [memory.id, memory]));
  const direct = new Map();
  for (const { memory } of entries) {
    if (!memory.tags.includes(CORRECTION_TAG)) continue;
    for (const targetId of memory.links) {
      const target = byId.get(targetId);
      if (!target || target.id === memory.id) continue;
      if (target.scope !== memory.scope || target.createdAt > memory.createdAt) continue;
      direct.set(targetId, [...(direct.get(targetId) || []), memory]);
    }
  }

  const newest = new Map();
  for (const id of direct.keys()) {
    const seen = new Set([id]);
    const waiting = [...direct.get(id)];
    const heads = new Map();
    while (waiting.length > 0) {
      const memory = waiting.pop();
      if (seen.has(memory.id)) continue;
      seen.add(memory.id);
      const later = direct.get(memory.id);
      if (later) waiting.push(...later);
      else heads.set(memory.id, memory);
    }
    // Records that only correct each other have no newest one, so none is labelled.
    if (heads.size > 0) {
      newest.set(id, Array.from(heads.values()).sort((left, right) => (
        right.createdAt.localeCompare(left.createdAt) || left.id.localeCompare(right.id)
      )));
    }
  }
  return newest;
}

function describeCorrection({ id, title, scope, createdAt }) {
  return { id, title, scope, createdAt };
}

function byScore(left, right) {
  return right.score - left.score
    || right.memory.updatedAt.localeCompare(left.memory.updatedAt)
    || left.memory.id.localeCompare(right.memory.id);
}

/** Put each correction directly before the records it corrects. */
function placeCorrections(scored, eligible, corrections) {
  const eligibleById = new Map(eligible.map(entry => [entry.memory.id, entry]));
  const scoredById = new Map(scored.map(entry => [entry.memory.id, entry]));
  const groups = new Map();
  for (const entry of scored) {
    const heads = (corrections.get(entry.memory.id) || []).filter(memory => eligibleById.has(memory.id));
    const key = heads.length > 0 ? heads[0].id : entry.memory.id;
    const group = groups.get(key) || { score: 0, heads: new Map(), rest: new Map() };
    group.score = Math.max(group.score, entry.score);
    for (const { id } of heads) {
      group.heads.set(id, scoredById.get(id) || { ...eligibleById.get(id), score: 0 });
    }
    (key === entry.memory.id ? group.heads : group.rest).set(entry.memory.id, entry);
    groups.set(key, group);
  }

  const shown = new Set();
  return Array.from(groups.entries())
    .sort(([leftId, left], [rightId, right]) => right.score - left.score || leftId.localeCompare(rightId))
    .flatMap(([, group]) => [
      ...Array.from(group.heads.values(), entry => ({ ...entry, score: Math.max(entry.score, group.score) })),
      ...Array.from(group.rest.values()).sort(byScore),
    ])
    .filter(({ memory }) => !shown.has(memory.id) && shown.add(memory.id));
}

/**
 * Rank eligible entries for a query. `visible` holds every active entry the
 * caller may see; corrections are looked up there even when a filter leaves
 * them out of the results.
 */
function rankEntries(eligible, query, visible = eligible) {
  const corrections = findCorrections(visible);
  const ordered = query
    ? placeCorrections(scoreEntries(eligible, query).sort(byScore), eligible, corrections)
    : eligible.map(entry => ({ ...entry, score: 0 })).sort(byScore);
  return ordered.map(entry => {
    const correctedBy = corrections.get(entry.memory.id);
    return correctedBy ? { ...entry, correctedBy: correctedBy.map(describeCorrection) } : entry;
  });
}

module.exports = {
  CORRECTION_TAG,
  describeCorrection,
  findCorrections,
  questionTerms,
  rankEntries,
  stem,
  terms,
};
