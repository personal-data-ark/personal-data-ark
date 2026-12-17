// The card's words: fixed templates, filled with display names from the names file and the card's
// own fields (PDA-39). Anything a caller wrote (the purpose) and the value that would leave are
// shown as quoted text by the page, never as markup and never as part of a sentence here.

export const DOMAINS = ['mail', 'calendar', 'errands'];
// a contract's levels, lowest first: at none a caller gets nothing of the domain (DR-391)
export const LEVELS = ['none', 'summary', 'basics', 'full'];
export const BEYOND = ['ask', 'never'];

export function callerName(names, id) {
  return names[`callers.${id}`] || id;
}

// Whether the caller is the demo's mock AI: the server says so while it alone signs in under that id (DR-396).
export function isMockAi(names, id) {
  return Boolean(id) && names['demo.mock_ai'] === id;
}

// A caller's contract as the page shows it: its id and version (`claude@10`), but for the mock AI, which borrows
// Claude's id, its version alone, so the page never names Claude for it.
export function contractName(names, id, contract) {
  return isMockAi(names, id) ? `contract ${String(contract).split('@').pop()}` : contract;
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

/** A consent card's short code, the one reader of it: the card shows it, and "Connect your actual AI"'s Lock draws it big
 *  (DR-388), so the two can never differ. */
export const codeOf = (card) => (typeof card?.code === 'string' ? card.code : '');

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
    + `and you are connecting ${callerName(names, card.caller)} yourself just now, from `
    + (isMockAi(names, card.caller)
      ? 'its own page, in the browser tab where you typed the pairing code. It may then ask '
      : 'your own Claude settings, in the browser tab where you typed the pairing code: this card cannot tell your '
        + "own account from someone else's, and a sign-in link someone sent you would connect their account. It may "
        + 'then ask ')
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

// Stage K's action card: what the action agent would do, in its VM, exactly as the gateway stored it.
// The page's address, each field's name and value, the button and the hash are shown as text alone.
export const ACTION = {
  yes: 'Do it once', no: 'Not this time', approved: 'Approved once', declined: 'Not done',
  lapsed: 'Lapsed unanswered: nothing was done',
};

export const RUN_WORDS = {
  null: 'Waiting for the action agent to take it.',
  handed: 'Handed to the action agent; waiting for its report.',
  done: 'Done. The report:',
  refused: 'Not done. The report:',
  failed: 'Not done. The report:',
  unknown: 'No clear report. The report:',
  lapsed: 'Not done. The report:',
};

export function actionHeading(card, names) {
  return `${names['assistant.name'] || 'The assistant'} proposes an action for ${names['action_agent.label']}`;
}

export function actionAbout() {
  return 'If you approve it, the action agent, in its own VM, does exactly this, once, and nothing else: '
    + 'it opens the page below, types each value into its field, and presses the button. Any difference '
    + 'from what is shown here is refused in the VM. The values are as the assistant wrote them: check '
    + 'each one. Nothing is done unless you approve it, and the card lapses if left alone.';
}

/** The code points beyond ASCII in a value, in order, each once (`U+00C9`): shown under any value that has
 * one, so a character that looks like another (or like nothing) can be told apart. Empty for plain ASCII. */
export function codePoints(value) {
  const seen = [];
  for (const ch of String(value ?? '')) {
    const point = ch.codePointAt(0);
    if (point > 0x7e || point < 0x20) {
      const word = `U+${point.toString(16).toUpperCase().padStart(4, '0')}`;
      if (!seen.includes(word)) seen.push(word);
    }
  }
  return seen;
}

/** Where an action's proposal came from, in fixed words (the user's message is shown as quoted text). */
export function provenanceWords(origin) {
  if (!origin) return 'Where it came from is no longer kept.';
  const at = origin.turn_at ? ` at ${clock(origin.turn_at)}` : '';
  return `Proposed by the assistant in your chat${at}.`;
}

export function readsWords(origin) {
  const reads = origin?.reads || [];
  return reads.length ? `In that turn it read: ${reads.join(', ')}.` : 'In that turn it read nothing of your data.';
}

/** The hash, grouped for reading: 64 hex characters in 16 groups of 4. */
export function hashGroups(hash) {
  return String(hash || '').replace(/(.{4})(?=.)/g, '$1 ');
}

// The first hash this page showed for each action card (Part K's third fix round, L-f): kept for as long as
// the tab is open (and in its session storage, when there is one, so a reload keeps it too). A later load
// that shows the same card with another hash is marked "changed since you first saw it", and Do it once
// then needs a second tap. Once a card is no longer waiting (answered, lapsed, gone from the list) the page
// forgets its hash (round 1): the server wipes an action's values and hash after its lapse, and the tab keeps
// no copy of what it wiped.
const FIRST_KEY = 'pda-first-action-hashes';
const firstHashes = new Map();

function storedFirst() {
  try {
    const found = JSON.parse(globalThis.sessionStorage?.getItem(FIRST_KEY) || '{}');
    return found && typeof found === 'object' ? found : {};
  } catch {
    return {};
  }
}

/** The hash this page first showed for `card` (recorded now, when it is the first), or null when none. */
export function firstHash(card) {
  if (!card?.card || !card.hash) return null;
  if (!firstHashes.has(card.card)) {
    const stored = storedFirst();
    firstHashes.set(card.card, typeof stored[card.card] === 'string' ? stored[card.card] : card.hash);
    try {
      stored[card.card] = firstHashes.get(card.card);
      const kept = Object.entries(stored).slice(-200);
      globalThis.sessionStorage?.setItem(FIRST_KEY, JSON.stringify(Object.fromEntries(kept)));
    } catch {
      // no session storage here: the tab's own memory keeps it
    }
  }
  return firstHashes.get(card.card);
}

function keepOnly(keep) {
  for (const id of [...firstHashes.keys()]) if (!keep(id)) firstHashes.delete(id);
  try {
    const stored = storedFirst();
    const kept = Object.entries(stored).filter(([id]) => keep(id));
    if (kept.length === Object.keys(stored).length) return;
    if (kept.length) globalThis.sessionStorage?.setItem(FIRST_KEY, JSON.stringify(Object.fromEntries(kept)));
    else globalThis.sessionStorage?.removeItem(FIRST_KEY);
  } catch {
    // no session storage here: the tab's own memory is cleared above
  }
}

/** Forget the hash first shown for one card (no longer waiting). */
export function forgetFirstHash(id) {
  keepOnly((each) => each !== id);
}

/** Forget the hashes first shown for the cards in `cards` (the page's list) seen no longer waiting: answered
 * or lapsed, by their own id. A card merely missing from the list is kept: the list is capped, newest first,
 * and a flood of newer cards must not make the tab forget what a waiting action card first showed (round 2). */
export function forgetSettledHashes(cards) {
  const settled = new Set((cards || []).filter((c) => c?.card && c.state !== 'waiting').map((c) => c.card));
  if (settled.size) keepOnly((id) => !settled.has(id));
}

/** The hash first shown for this waiting action card when it differs from the one shown now, else null. */
export function changedSince(card) {
  if (card?.kind === 'action' && card.card && card.state !== 'waiting') forgetFirstHash(card.card);
  if (card?.kind !== 'action' || card.state !== 'waiting' || !card.hash) return null;
  const first = firstHash(card);
  return first && first !== card.hash ? first : null;
}

/** For the tests: forget the hashes first shown. */
export function forgetFirstHashes() {
  firstHashes.clear();
  try {
    globalThis.sessionStorage?.removeItem(FIRST_KEY);
  } catch {
    // nothing kept
  }
}

export function runWords(card) {
  return RUN_WORDS[card.run ?? 'null'] || RUN_WORDS.null;
}
