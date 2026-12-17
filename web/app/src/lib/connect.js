// "Connect your actual AI" (Part J2, DR-57): the guide's words and how it reads the real state. It wraps the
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

/** The button that opens the guide (DR-397: "Connect an AI" did not say it was for the user's own, not the mock AI). */
export const CONNECT = 'Connect your actual AI';

/** What an Ark without a public address still needs before an AI of the user's own can connect: the part by its name,
 *  what it does, and how it is added. Beside the mock AI (the demo, DR-396), also what the demo gives up for it. */
export function missingWords(names) {
  const part = 'Not set up yet: this needs Tailscale Funnel, the part that gives your Ark a public https address. '
    + 'Without it, an AI such as Claude has no way to reach your Ark.';
  if (!names['demo.mock_ai']) {
    return [part, 'To add it, follow "The connector on the internet" in deploy/README.md. Then reload this page.'];
  }
  return [part, 'To add it to the demo, run python -m ark.install change connect.funnel in your own terminal, or ask the '
    + 'AI agent that set up the demo. You need a Tailscale account. The mock AI stops while Funnel is on.'];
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

// --- The dummy-proof round (DR-388) -----------------------------------------------------------------------------
// One way forward a step, sign-ins open before anything is given to the AI, "do this now" in order with every
// warning above the act it guards, Docked only on the person's word once the gateway has seen the sign-in, and a
// "Didn't work?" on every step. The steps are STEPS' five (lib/dock.js): 0 choose, 1 line up, 2 match the spin,
// 3 lock, 4 finish in the AI and then docked.

/** Next is drawn on step 1 (Choose your AI) alone; every later step is left forward by the real state. */
export const canNext = (step, takes) => step === 0 && Boolean(takes);

/** The step Back goes to: Line up and Match the spin go back one; Lock, Finish and Docked have none (a card waits,
 *  or an Allow went through: nothing behind them leads anywhere but to a window to open again). */
export const backOf = (step) => (step === 1 || step === 2 ? step - 1 : null);

/** Where a dot goes when tapped: a dot behind goes back to its step where Back is offered; a dot ahead takes no tap. */
export const dotTo = (step, i) => (i < step && backOf(step) !== null ? i : null);

const minutes = (connector) => Math.max(1, Math.round((Number(connector?.window_seconds) || 300) / 60));

/** The button that opens the window, with its length. */
export const openWords = (connector, again = false) => `${again ? 'Open again' : 'Open sign-ins'} (${minutes(connector)} min)`;

/** Line up's one state: what stops the window opening, the window already open, or shut and ready to open. */
export function lineUp({ connector, address }) {
  if (!address) return { kind: 'no-address' };
  if ((connector?.window || 0) > 0) return { kind: 'open' };
  if (!connector?.switch) return { kind: 'off' };
  if (connector?.closed) return { kind: 'closed' };
  return { kind: 'shut' };
}

export const NOTHING_YET = 'Nothing to copy yet: the address and the pairing code come once sign-ins are open.';
export const ALREADY_OPEN = 'Sign-ins are already open: no need to open them again.';
export const SHUT = 'The window shut before a sign-in gave the code. Open it again, then start again at 1.';
export const HELD_COPY = 'Copy · opens with the window';
export const OPEN_ELSEWHERE = 'Sign-ins are open again, with a new code (opened here or on another screen).';

/** The window's line on Match the spin: its time left, amber under a minute, "Window shut" at none. */
export const LOW_S = 60;
export function windowLine(left) {
  const s = Math.max(0, Math.floor(left || 0));
  if (s <= 0) return { tone: 'shut', text: 'Window shut' };
  return { tone: s < LOW_S ? 'low' : 'ok', text: `Sign-ins open · one sign-in · ${countdown(s)}` };
}

/** The question the AI's sign-in tab asks, drawn before it is asked: the connector's own pairing form
 *  (connector/app.py PAIRING; connector/tests/test_pairing.py checks these words against it). */
export const ASK = { heading: 'Enter the pairing code', button: 'Ask for approval' };

/** Match the spin's "do this now": what may be copied (only while the window is open), and the numbered acts, one a
 *  line, each warning before the act it guards. `**` marks a bold run (see `parts`). */
export function give({ open, address, ai, pairing }) {
  const chosen = aiOf(ai);
  const name = chosen.short === 'your AI' ? 'your AI' : chosen.name;
  const code = pairing ? pairingShown(pairing) : '';
  const add = ai === 'claude'
    ? ['In Claude: Settings, then Connectors, then **Add custom connector**.',
      'Paste the address, name it after your Ark, and save it.']
    : [chosen.where];
  return {
    copy: open && address ? address : null,
    pairing: open ? pairing : null,
    list: [
      '**Copy** the address above.',
      ...add,
      `Press **Connect** on it, **once**.`,
      `Only in the tab your own Connect just opened (never one from a link someone sent you): type **${code}** and tap `
        + `**${ASK.button}**.`,
      'It then shows six characters: **leave that tab open** and come back here.',
    ],
    waiting: `Waiting for ${name}'s sign-in: the card comes here by itself.`,
  };
}

/** A line's bold runs: `**` toggles bold. */
export const parts = (line) => String(line).split('**').map((text, i) => ({ text, bold: i % 2 === 1 })).filter((p) => p.text);

/** Lock's words, around the card's own code (lib/cards.js codeOf: the one reader of it). */
export function lockWords(ai) {
  return {
    lead: `Check the characters, then Allow, only if they match and you started this sign-in a moment ago, in your own `
      + `${ai}. After Allow, go back to ${ai}: it finishes there.`,
    same: `The same six characters as ${ai}'s sign-in tab?`,
    warn: 'Not yours, or different characters? Tap Not this time.',
  };
}

/** Step 5 before the person's word: finish in the AI. `seen`: the gateway has registered the sign-in. */
export function finish(ai, seen) {
  return {
    title: `Finish in ${ai}`,
    lead: `Allowed. One more thing, in ${ai}.`,
    list: [`Go back to ${ai}.`, 'The sign-in tab goes back by itself: **don\'t close it**.',
      `Wait until ${ai} says your Ark is connected.`],
    state: seen ? 'Your Ark has seen the sign-in finish.' : `Your Ark is waiting for ${ai} to finish its sign-in.`,
    button: seen ? `${ai} says connected` : null,
  };
}

/** "Didn't work?": the usual causes for the step, in plain words, and one way to start again, on Line up and Match
 *  the spin alone. Starting again sends nothing: it goes to Line up. Step 1 is the start; on Lock a card waits (it
 *  stays answerable on Approvals) and after Allow the sign-in can still finish in the AI, so "nothing is
 *  half-connected" would not be true there: they say what to do instead (review, low 1). */
export const SAFE = 'Starting again is safe: nothing is half-connected, and a fresh window lets in a fresh sign-in.';
export const AGAIN = 'Start again at Open sign-ins';
export function trouble(step, ai) {
  if (step === 0) {
    return { causes: [
      "Next stays off: the AI you chose is not on the connector's list (Claude, and ChatGPT, untested). Its list is "
        + 'fixed in its code.',
      "ChatGPT signs in only if this Ark's settings choose it (connector.clients); otherwise its sign-in is refused.",
    ], again: null };
  }
  if (step === 3) {
    return { causes: [
      `Not your sign-in, or the characters differ from ${ai}'s sign-in tab: tap Not this time. Nothing connects, and `
        + 'the guide then offers to open sign-ins again.',
      'The card lapses unanswered after a few minutes: the guide then offers to open sign-ins again.',
    ], again: null };
  }
  if (step === 4) {
    return { causes: [
      `The sign-in tab was closed after Allow, before it went back to ${ai} by itself.`,
      `${ai} has not finished yet: it has ten minutes. If its sign-in does not register by then, the guide says so `
        + 'and offers to open sign-ins again.',
      `It is allowed, so it may still finish in ${ai}. To end every outside sign-in at once, use Sign every outside `
        + 'client out on Domains.',
    ], again: null };
  }
  const causes = [
    'Connect was pressed before sign-ins were open: its tab says "Not open for sign-ins". Open sign-ins, then reload '
      + 'that tab.',
    'Connect was pressed twice: the window takes one sign-in.',
    'The pairing code was typed wrong: the tab says "That code did not match". Five wrong codes close the window.',
    'The window ran out before a sign-in gave the code.',
    'The card was refused, or lapsed unanswered.',
    `The sign-in tab was closed after Allow, before it went back to ${ai} by itself.`,
  ];
  if (step === 1) {
    causes.unshift('Open sign-ins is off: outside access is off, or the connector closed itself after many refused '
      + 'sign-ins (Domains, Outside access).');
  }
  return { causes, again: AGAIN };
}

/** "Which AI is this window for?": a window open with no AI known for it. The page remembers the AI of each window
 *  it opened, in its memory alone (nothing is stored), so a guide left and opened again in the same page load does
 *  not ask; a reload forgets, and asks once. A consent card names its caller, which settles it. */
export const WHICH = 'Which AI is this window for?';
const WINDOWS = new Map();
export const remember = (pairing, ai) => {
  if (pairing) WINDOWS.set(pairing, ai);
};
export const windowAi = (pairing) => (pairing && WINDOWS.get(pairing)) || null;
export const forget = () => WINDOWS.clear();
export const cardAi = (card) => (SIGNS_IN.includes(card?.caller) ? card.caller : null);
