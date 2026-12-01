// The assistant's words in Chat, read as a small, safe subset of Markdown (DR-324): paragraphs and line breaks,
// bullet and numbered lists, bold and italics, and a heading line shown bold. The local model writes `**this**`, and
// Chat showed the asterisks.
//
// This never makes HTML. It turns the text into plain data, blocks of runs of text each with its emphasis, and
// ChatText.svelte renders each run as Svelte text (`{run.text}`), which the browser receives as text, never as
// markup. Nothing a reply holds can become an element, an attribute, a link or a script: `<b>`, `<script>`,
// `<img onerror=...>`, `[a](javascript:...)`, an HTML entity or a bare address stay the characters they are. There is
// no `{@html}` anywhere on the page, and no link syntax is read (a reply's words are never a place to go).

const BULLET = /^\s{0,3}[-*+]\s+(.*)$/;
const NUMBERED = /^\s{0,3}(\d{1,9})[.)]\s+(.*)$/;
const HEADING = /^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$/;
const MOST = 20000; // a reply longer than this is shown as it is, unread (the page's server caps replies far below)

// Runs of one emphasis: [{ text, bold, italic }]. Bold is `**x**` or `__x__`; italics `*x*`, or `_x_` not inside a
// word (snake_case stays as it is). A marker with no partner stays as text.
export function inline(text, bold = false, italic = false) {
  const runs = [];
  const push = (t, b, i) => {
    if (!t) return;
    const last = runs[runs.length - 1];
    if (last && last.bold === b && last.italic === i) last.text += t;
    else runs.push({ text: t, bold: b, italic: i });
  };
  const strong = /(\*\*|__)(?=\S)([\s\S]*?\S)\1/g;
  let at = 0;
  for (const m of text.matchAll(strong)) {
    if (m[1] === '__' && (/\w/.test(text[m.index - 1] || '') || /\w/.test(text[m.index + m[0].length] || ''))) continue;
    emphasis(text.slice(at, m.index), bold, italic, push);
    emphasis(m[2], true, italic, push);
    at = m.index + m[0].length;
  }
  emphasis(text.slice(at), bold, italic, push);
  return runs;
}

function emphasis(text, bold, italic, push) {
  const em = /(\*|_)(?=[^\s*_])([^*_]*?[^\s*_])\1/g;
  let at = 0;
  for (const m of text.matchAll(em)) {
    if (m[1] === '_' && (/\w/.test(text[m.index - 1] || '') || /\w/.test(text[m.index + m[0].length] || ''))) continue;
    push(text.slice(at, m.index), bold, italic);
    push(m[2], bold, true);
    at = m.index + m[0].length;
  }
  push(text.slice(at), bold, italic);
}

// Blocks: { kind: 'p', lines: [runs] } | { kind: 'ul', items: [runs] } | { kind: 'ol', start, items: [runs] }.
export function blocks(text) {
  const source = typeof text === 'string' ? text : '';
  if (source.length > MOST) return [{ kind: 'p', lines: [[{ text: source, bold: false, italic: false }]] }];
  const out = [];
  let open = null;
  const close = () => { open = null; };
  for (const raw of source.replace(/\r\n?/g, '\n').split('\n')) {
    const line = raw.replace(/\s+$/, '');
    if (!line.trim()) { close(); continue; }
    const bullet = BULLET.exec(line);
    const numbered = NUMBERED.exec(line);
    const heading = HEADING.exec(line);
    if (bullet) {
      if (open?.kind !== 'ul') { open = { kind: 'ul', items: [] }; out.push(open); }
      open.items.push(inline(bullet[1]));
    } else if (numbered) {
      if (open?.kind !== 'ol') { open = { kind: 'ol', start: Number(numbered[1]), items: [] }; out.push(open); }
      open.items.push(inline(numbered[2]));
    } else if (heading) {
      out.push({ kind: 'p', lines: [inline(heading[1], true)] });
      close();
    } else {
      if (open?.kind !== 'p') { open = { kind: 'p', lines: [] }; out.push(open); }
      open.lines.push(inline(line.trim()));
    }
  }
  return out;
}
