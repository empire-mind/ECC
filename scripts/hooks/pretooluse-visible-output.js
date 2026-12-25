#!/usr/bin/env node
'use strict';

function normalizeAdditionalContext(value) {
  if (Array.isArray(value)) {
    return value
      .map(item => String(item || '').trim())
      .filter(Boolean)
      .join('\n');
  }

  return String(value || '').trim();
}

function combineAdditionalContext(current, next) {
  const currentText = normalizeAdditionalContext(current);
  const nextText = normalizeAdditionalContext(next);

  if (!currentText) return nextText;
  if (!nextText) return currentText;

  return `${currentText}\n${nextText}`;
}

function buildPreToolUseAdditionalContext(value) {
  const additionalContext = normalizeAdditionalContext(value);
  if (!additionalContext) return '';

  return JSON.stringify({
    hookSpecificOutput: {
      hookEventName: 'PreToolUse',
      additionalContext,
    },
  });
}

/**
 * When `output` is a PreToolUse decision to refuse or ask, return it with any
 * earlier reminders added. Otherwise return null.
 */
function decisionWithContext(output, context) {
  let parsed;
  try {
    parsed = JSON.parse(output);
  } catch {
    return null;
  }

  const decision = parsed?.hookSpecificOutput?.permissionDecision;
  if (decision !== 'deny' && decision !== 'ask') return null;

  const additionalContext = combineAdditionalContext(context, parsed.hookSpecificOutput.additionalContext);
  if (!additionalContext) return output;

  return JSON.stringify({
    ...parsed,
    hookSpecificOutput: { ...parsed.hookSpecificOutput, additionalContext },
  });
}

module.exports = {
  buildPreToolUseAdditionalContext,
  combineAdditionalContext,
  decisionWithContext,
  normalizeAdditionalContext,
};
