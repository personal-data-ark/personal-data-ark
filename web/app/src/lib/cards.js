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

// Stage H's cards about the connector: a new sign-in's consent, and the spike close.
export const OUTSIDE = {
  consent: { yes: 'Allow', no: 'Not this time', approved: 'Allowed', declined: 'Refused' },
  spike: { yes: 'Reopen', no: 'Keep closed', approved: 'Reopened', declined: 'Kept closed' },
};

export function outsideHeading(card, names) {
  if (card.kind === 'spike') return `${names['pages.connector']} closed itself`;
  return `A new sign-in for ${callerName(names, card.caller)}`;
}

export function outsideAbout(card, names) {
  if (card.kind === 'spike') {
    return `${card.refused} sign-ins or tokens were refused in a short time, so ${names['pages.connector']} `
      + 'closed to new sign-ins (a client already signed in is still served). Reopen it once you are sure no '
      + 'one is trying to get in.';
  }
  return `This sign-in carried the pairing code your page showed when you opened sign-ins. Compare the code `
    + `below with the one on the sign-in page you opened. Allow it only if they match `
    + `and you are connecting ${callerName(names, card.caller)} yourself just now, from your own Claude `
    + 'settings, in the browser tab where you typed the pairing code: this card cannot tell your own account '
    + "from someone else's, and a sign-in link someone sent you would connect their account. It may then ask "
    + 'under its contract and levels. If you did not start this sign-in moments ago, refuse it (Not this '
    + 'time): someone else may be trying to get in. The window takes this one card; answering it closes the '
    + 'window.';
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
