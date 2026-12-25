/**
 * Remove secrets from text before it is written to a log.
 *
 * skills/continuous-learning-v2/hooks/observe.sh holds the same rules in
 * Python. Change both together: tests/lib/redact-secrets.test.js runs one list
 * of commands through each.
 *
 * Every repeat is bounded, or cannot fail once it has started, so the time
 * taken grows in line with the input (see #2278). When a rule is unsure it
 * removes too much rather than too little.
 */

'use strict';

const REDACTED = '<REDACTED>';

const NAME =
  '(?:(?:api|access|private|secret|signing|encryption|auth)[_-]?key|secret|token(?!s|iz)|passw(?:or)?d|passphrase|credential)[A-Za-z0-9_-]{0,40}';
const ASSIGN = '["\'\\\\]{0,4}\\s{0,8}(?:=>|:=|[:=])\\s{0,8}';
// A bare word runs to the next space, taking escaped characters and any quote
// that has a letter or digit right after it. An escaped newline or tab ends it.
const WORD = '(?:[^\\s"\'\\\\]|\\\\+(?![nrt])[\\s\\S]?|["\'](?=[A-Za-z0-9]))+';
// A quoted value (its quotes may be escaped, as inside JSON), or a bare word.
const VALUE =
  `(?:(?:\\$'(?:[^'\\\\]|\\\\[\\s\\S])*'?|\\\\{1,3}"[^"]*"?|\\\\{1,3}'[^']*'?|"(?:[^"\\\\]|\\\\[\\s\\S])*"?|'[^']*'?)(?:(?=[A-Za-z0-9])${WORD})?|${WORD})`;
// Not in the middle of a word. The n of an escaped newline is not a word.
const START = '(?:(?<![A-Za-z0-9])|(?<=\\\\[nrt]))';
const TOKENS = [
  '(?:sk|pk|rk)-(?:[a-z]{2,8}-[A-Za-z0-9_-]{4,}|[A-Za-z0-9]{16,})',
  '(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{4,}',
  'xox[a-z]-[A-Za-z0-9-]{4,}',
  'gh[opsur]_[A-Za-z0-9_]+',
  'github_pat_[A-Za-z0-9_]+',
  'glpat-[A-Za-z0-9_-]{4,}',
  'lin_(?:api|oauth)_[A-Za-z0-9]{4,}',
  '(?:npm|hf)_[A-Za-z0-9]{20,}',
  'A[KS]IA[A-Z0-9]{12,}',
  'AIza[A-Za-z0-9_-]{20,}',
  'ops_eyJ[A-Za-z0-9_-]*',
  // The dots are optional: requiring one means rescanning a long run without any.
  'eyJ[A-Za-z0-9_-]{8,}(?:\\.[A-Za-z0-9_-]*){0,4}'
].join('|');

const RULES = [
  [/-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----[\s\S]*?(?:-----END [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----|$)/g, REDACTED],
  [/authorization["'\\]{0,4}\s{0,8}[:=]\s*["'\\]{0,4}[^\s"'\\]+(?:[ \t]+[^\s"'\\]+)?/gi, `Authorization:${REDACTED}`],
  // A port and then a path is an ordinary address, even with an @ further on.
  [/(:\/\/[^\s:/?#"'@]{0,256}):(?!\d{1,5}[/?#])[^\s"'@]{1,512}@/g, `$1:${REDACTED}@`],
  [/(:\/\/)[^\s:/?#"'@]{16,512}@/g, `$1${REDACTED}@`],
  [new RegExp(`((?:^|[\\s"'])(?:-[uU]\\s{0,4}|--(?:proxy-)?user(?:=|\\s{1,4}))["'\\\\]{0,3}[^\\s:"'\\\\]{0,128}):(?!//)${VALUE}`, 'g'), `$1:${REDACTED}`],
  [new RegExp(`(\\b(?:mysql|mariadb)[a-z-]{0,12}\\b[^\\n|;&]{0,300}?\\s-p)${VALUE}`, 'g'), `$1${REDACTED}`],
  [new RegExp(`(\\bsshpass\\s{1,4}-p\\s{0,4})${VALUE}`, 'g'), `$1${REDACTED}`],
  [new RegExp(`(\\bredis-cli\\b[^\\n|;&]{0,300}?\\s(?:-a|--pass)\\s{1,4})${VALUE}`, 'g'), `$1${REDACTED}`],
  [new RegExp(`(${NAME}${ASSIGN})${VALUE}`, 'gi'), `$1${REDACTED}`],
  [new RegExp(`((?:_KEY|_PASS|_PWD|_PW|(?<![A-Za-z0-9_])PASS)${ASSIGN})${VALUE}`, 'g'), `$1${REDACTED}`],
  [new RegExp(`(-[A-Za-z0-9-]{0,30}?${NAME}|\\bpassword)\\s+(?!-)${VALUE}`, 'gi'), `$1=${REDACTED}`],
  [/(\bbearer\s+)[A-Za-z0-9._~+/=-]{8,}/gi, `$1${REDACTED}`],
  [new RegExp(`${START}(?:${TOKENS})`, 'g'), REDACTED]
];

function redactSecrets(value) {
  return RULES.reduce((text, [pattern, replacement]) => text.replace(pattern, replacement), String(value ?? ''));
}

module.exports = { redactSecrets };
