// The card's words: fixed templates, filled with display names from the names file and the card's
// own fields (PDA-39). Anything a caller wrote (the purpose) and the value that would leave are
// shown as quoted text by the page, never as markup and never as part of a sentence here.

export const DOMAINS = ['mail', 'calendar', 'errands'];
export const LEVELS = ['summary', 'basics', 'full'];
export const BEYOND = ['ask', 'never'];

export function callerName(names, id) {
  return names[`callers.${id}`] || id;
}

export function cardHeading(card, names) {
  const who = callerName(names, card.caller);
  const domain = names[`domains.${card.domain}`] || card.domain;
  if (card.held === 'contacts') return `${who} asks for contact details in ${domain}`;
  return `${who} asks for ${domain} at ${names[`levels.${card.asked}`] || card.asked}`;
}

export function cardAbout(card, names) {
  const given = names[`levels.${card.given}`] || card.given;
  if (card.held === 'contacts') {
    return `Its level here is ${given}: these details were held back as placeholders.`;
  }
  return `Its level here is ${given}: this is what the higher level adds.`;
}

export const STATE_WORDS = {
  waiting: 'Waiting for your answer',
  approved: 'Sent once',
  declined: 'Not sent',
  lapsed: 'Lapsed unanswered: nothing was sent',
};

export function wipedWords(card) {
  if (card.ticket_state === 'collected') return 'Collected by the caller; the detail is wiped here.';
  return 'The detail is wiped.';
}

/** The card id a page address names: `#/approvals/<card>`, else null. */
export function cardInHash(hash) {
  const match = /^#\/approvals\/(c-[A-Za-z0-9_-]{16,40})$/.exec(String(hash || ''));
  return match ? match[1] : null;
}

export function clock(iso) {
  if (!iso) return '';
  const when = new Date(iso);
  return Number.isNaN(when.getTime()) ? iso : when.toISOString().replace('T', ' ').slice(0, 16) + ' UTC';
}
