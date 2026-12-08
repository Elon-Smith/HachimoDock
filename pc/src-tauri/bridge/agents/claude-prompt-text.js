"use strict";

/*
 * [Input] Raw Claude Code prompt text from transcripts or UserPromptSubmit hooks.
 * [Output] The words the user typed, without the app's context and paste wrappers.
 * [Pos] Shared title source for the Claude transcript monitor and hook cards.
 * [Sync] If Claude prompt wrappers change, update `pc/.folder.md`.
 */

// Blocks the app adds around or after a prompt. None of them is the user's
// own request, so a device title must never come from them.
const DROPPED_BLOCKS = [
  "system-reminder",
  "task-notification",
  "side-sessions-event",
  "local-command-stdout",
  "local-command-stderr",
  "local-command-caveat",
  "tools-used-before-summary",
  "command-message",
];
const UNWRAPPED_TAGS = ["command-name", "command-args"];

function blockPattern(tag) {
  // A hook prompt is cut at a fixed length, so a block may lack its end tag.
  return new RegExp(`<${tag}(?:\\s[^>]*)?>[\\s\\S]*?(?:</${tag}>|$)`, "g");
}

const DROPPED_PATTERNS = DROPPED_BLOCKS.map(blockPattern);
const PASTE_PATTERN = /<pasted_content(?:\s[^>]*)?>([\s\S]*?)(?:<\/pasted_content>|$)/g;
const UNWRAPPED_PATTERNS = UNWRAPPED_TAGS.map((tag) => new RegExp(`</?${tag}(?:\\s[^>]*)?>`, "g"));

function collapse(text) {
  return text.replace(/\s+/g, " ").trim();
}

function promptDisplayText(value) {
  if (typeof value !== "string" || !value) return "";
  let text = value;
  for (const pattern of DROPPED_PATTERNS) text = text.replace(pattern, " ");
  const pasted = [];
  text = text.replace(PASTE_PATTERN, (_, inner) => {
    pasted.push(inner);
    return " ";
  });
  for (const pattern of UNWRAPPED_PATTERNS) text = text.replace(pattern, " ");
  // The user's own words around a paste name the request better than the paste.
  return collapse(text) || collapse(pasted.join(" "));
}

module.exports = { promptDisplayText };
