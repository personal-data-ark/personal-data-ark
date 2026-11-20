// "Connect an AI" (Part J2, DR-57): the guide's words and how it reads the real state. It wraps the
// doors the page already has (the enrolment window and its pairing code, the consent card, the log,
// sign-out) and adds none: every read and change goes through lib/api.js's existing calls.

// The AIs the guide speaks of. Where a menu path cannot be checked from here, the words are generic.
// `untested`: the connector lists it from its vendor's public documents alone and no one has signed it in to an
// Ark yet (connector/oauth.py, `tested=False`; DR-223): the guide marks it so and says what that means first.
export const AIS = [
  { key: 'claude', name: 'Claude', short: 'Claude',
    where: 'In Claude: Settings, then Connectors, then Add custom connector. Paste the address, name it after your Ark, and save it.' },
  { key: 'chatgpt', name: 'ChatGPT', short: 'ChatGPT', untested: true,
    where: "In ChatGPT: its settings' connectors (in developer mode, where it has one). Add a connector by this address and save it." },
  { key: 'other', name: 'Another MCP client that signs in with OAuth', short: 'your AI',
    where: 'In that client: where it adds a remote MCP server or connector by its address. Paste the address and save it.' },
];

// Whom the connector lets sign in: its list of clients is fixed in its code (connector/oauth.py,
// PROVIDERS; DR-40): Claude's, and ChatGPT's, untested, served only where the Ark's settings choose it
// (connector.clients; DR-223). web/tests checks this list against it.
export const SIGNS_IN = ['claude', 'chatgpt'];

// What untested means, shown before an untested AI goes past step 1 (the installer's design, section 4.5).
export const UNTESTED = "Untested: the connector lists it from its maker's public documents alone, and no one has "
  + 'signed it in to an Ark yet. The sign-in may fail, or work differently from what this guide says. It signs in only '
  + "if this Ark's settings choose it (connector.clients); otherwise its sign-in is refused. It signs in as a caller of "
  + 'its own, with its own levels on this page and its own lines in the Log, never as Claude. If it fails, please '
  + 'report what happened in an issue.';

export const TOOLS = [
  { name: 'ask', what: 'a question answered in words, from what its levels let it read (it takes a while)' },
  { name: 'get_details', what: 'the records themselves, at the level each domain allows it' },
  { name: 'get_answer', what: "a held detail, by its ticket, once you allow that detail's card" },
];

export const TRY = 'What errands do I have this week, for planning my weekend?';

export const aiOf = (key) => AIS.find((a) => a.key === key) || AIS[0];

/** The address an AI adds: the connector's public address and its MCP path, or null while the
 *  connector is not on the internet. */
export function mcpAddress(publicUrl) {
  if (typeof publicUrl !== 'string' || !publicUrl.startsWith('https://')) return null;
  return `${publicUrl.replace(/\/+$/, '')}/mcp`;
}

export const pairingShown = (code) => (code ? `${code.slice(0, 4)} ${code.slice(4)}` : '');

export const countdown = (seconds) => {
  const s = Math.max(0, Math.floor(seconds || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};

/** The newest log entry's id (0 for an empty log): what is new after it belongs to this try. */
export const newest = (entries) => Math.max(0, ...(entries || []).map((e) => Number(e.log_id) || 0));

const since = (entries, after, status, test = () => true) => (entries || []).some(
  (e) => (Number(e.log_id) || 0) > after && e.tool === 'connector' && e.status === status && test(e.crossed || {}));

/** What the real state says of a sign-in begun with the pairing code `pairing` (the window it
 *  opened), read from the connector's state, the cards and the log (entries after `after`):
 *  - card: its consent card is up (any state: Step 4 shows it as it stands);
 *  - open: the window is open, nothing yet; wrong-code: open, but a sign-in page was given a wrong code;
 *  - wrong-codes / time / closed: the window shut with no card for it: five wrong codes, its time
 *    (`left`, the seconds this page counted down, at an end), or closed otherwise. */
export function reading({ connector, cards, log, pairing, after = 0, left = 0 }) {
  const card = (cards || []).find((c) => c.kind === 'consent' && pairing && c.pairing === pairing);
  if (card) return { kind: 'card', card };
  if ((connector?.window || 0) > 0 && connector?.pairing === pairing) {
    return since(log, after, 'refused', (c) => c.sign_in === 'authorize-pairing') ? { kind: 'wrong-code' } : { kind: 'open' };
  }
  if (connector?.window_ended === 'wrong-codes') return { kind: 'wrong-codes' };
  return { kind: left <= 3 ? 'time' : 'closed' };
}

/** Whether the log shows the sign-in of an allowed consent card registered (the gateway's
 *  `signed-in` entry for that card). */
export const signedIn = (log, card, after = 0) => since(log, after, 'signed-in', (c) => c.card === card);

export const WHY = {
  'wrong-code': (ai) => `A sign-in page was given a wrong pairing code. Type the code below again on ${ai}'s sign-in tab, `
    + 'digit by digit: five wrong codes in all close the window.',
  'wrong-codes': () => 'Five wrong pairing codes closed the window (someone else may have been trying too). Nothing was '
    + 'connected. Open sign-ins again for a new code when you are ready.',
  time: (ai) => `The window closed by its time before a sign-in gave the code. Nothing was connected. Open sign-ins again, `
    + `then press Connect in ${ai} straight away.`,
  closed: () => 'Sign-ins were closed before a sign-in gave the code (here or on another screen). Nothing was connected. '
    + 'Open sign-ins again when you are ready.',
  declined: () => 'You refused this sign-in: nothing was connected. The window took its one card, so open sign-ins again '
    + 'for a new try.',
  lapsed: () => 'The card lapsed unanswered: nothing was connected. Open sign-ins again for a new try.',
  unfinished: (ai) => `You allowed the card, but ${ai} did not finish its sign-in in time. Nothing was connected. Open `
    + 'sign-ins again for a new try.',
};
