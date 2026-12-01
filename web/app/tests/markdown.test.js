// Chat's small Markdown (DR-324): lib/markdown.js reads a reply into plain data, never HTML, and ChatText.svelte
// renders it as text. These tests try to inject script, attributes and links through it, at the parser and in the
// rendered page, and check the subset itself: bold, italics, lists, line breaks.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, describe, expect, test } from 'vitest';
import { mount, unmount } from 'svelte';
import ChatText from '../src/components/ChatText.svelte';
import { blocks, inline } from '../src/lib/markdown.js';

const plain = (text) => ({ text, bold: false, italic: false });

describe('the subset', () => {
  test('bold, italics, both, and markers with no partner left as they are', () => {
    expect(inline('a **b** c')).toEqual([plain('a '), { text: 'b', bold: true, italic: false }, plain(' c')]);
    expect(inline('__b__ and *i* and _j_')).toEqual([{ text: 'b', bold: true, italic: false }, plain(' and '),
      { text: 'i', bold: false, italic: true }, plain(' and '), { text: 'j', bold: false, italic: true }]);
    expect(inline('**bold *both* bold**')).toEqual([{ text: 'bold ', bold: true, italic: false },
      { text: 'both', bold: true, italic: true }, { text: ' bold', bold: true, italic: false }]);
    expect(inline('2 * 3 * 4, snake_case_name, a ** b, **open')).toEqual([plain('2 * 3 * 4, snake_case_name, a ** b, **open')]);
  });

  test('paragraphs, line breaks, bullet and numbered lists, a heading shown bold', () => {
    expect(blocks('One\nTwo\n\nThree')).toEqual([{ kind: 'p', lines: [[plain('One')], [plain('Two')]] },
      { kind: 'p', lines: [[plain('Three')]] }]);
    expect(blocks('Open:\n- one\n* two\n\n3. third\n4. fourth')).toEqual([
      { kind: 'p', lines: [[plain('Open:')]] },
      { kind: 'ul', items: [[plain('one')], [plain('two')]] },
      { kind: 'ol', start: 3, items: [[plain('third')], [plain('fourth')]] }]);
    expect(blocks('### Summary')).toEqual([{ kind: 'p', lines: [[{ text: 'Summary', bold: true, italic: false }]] }]);
  });

  test('anything that is not a string is shown as nothing, never thrown', () => {
    expect(blocks(undefined)).toEqual([]);
    expect(blocks({ toString: () => '<b>x</b>' })).toEqual([]);
  });
});

// What a reply might carry to make the page do more than show it: each must come out as the same characters, as text.
const ATTACKS = [
  '<script>alert(1)</script>',
  '<img src=x onerror=alert(1)>',
  '**<b onclick="alert(1)">bold</b>**',
  '*<svg onload=alert(1)>*',
  '- <iframe src="https://evil.example/"></iframe>',
  '1. <a href="javascript:alert(1)">tap</a>',
  '[tap here](javascript:alert(1))',
  '[a page](https://evil.example/)',
  '![x](https://evil.example/pixel.png)',
  '<https://evil.example/>',
  'https://evil.example/ and www.evil.example',
  '**" onmouseover="alert(1)** and _\' onfocus=\'alert(1)_',
  '&lt;b&gt;entity&lt;/b&gt; &#60;script&#62;',
  '<style>body{display:none}</style>',
  '<form action=https://evil.example><button>go</button></form>',
  '`<code>` and <!-- a comment -->',
];

const ALLOWED = new Set(['DIV', 'P', 'BR', 'UL', 'OL', 'LI', 'STRONG', 'EM']);

let target;
let app;

function render(text) {
  target = document.createElement('div');
  document.body.appendChild(target);
  app = mount(ChatText, { target, props: { text } });
  return target.querySelector('[data-said-markdown]');
}

afterEach(() => {
  if (app) unmount(app);
  target?.remove();
  app = null;
});

function onlySafeElements(root) {
  for (const el of root.querySelectorAll('*')) {
    expect(ALLOWED.has(el.tagName), el.outerHTML).toBe(true);
    for (const attr of el.attributes) {
      const ok = attr.name === 'class' || (el === root && attr.name === 'data-said-markdown')
        || (el.tagName === 'OL' && attr.name === 'start' && /^\d+$/.test(attr.value));
      expect(ok, `${el.tagName} ${attr.name}=${attr.value}`).toBe(true);
    }
  }
  expect(root.querySelector('a, script, img, iframe, svg, style, form, button, input')).toBeNull();
}

describe('nothing in a reply becomes markup', () => {
  test.each(ATTACKS)('%s', (attack) => {
    const root = render(attack);
    onlySafeElements(root);
    // the characters that make a tag, an attribute or an address are all still there, as text
    for (const part of ['<', '>', 'alert(1)', 'evil.example', 'javascript:', 'onerror', 'onclick', 'onload', '&lt;']) {
      if (attack.includes(part)) expect(root.textContent).toContain(part);
    }
  });

  test('every attack in one reply, among the subset, still renders only the subset', () => {
    const root = render(['Here is **what I found**:', ...ATTACKS.map((a) => `- ${a}`), '', '1. *done*'].join('\n'));
    onlySafeElements(root);
    expect(root.querySelectorAll('ul > li').length).toBe(ATTACKS.length);
    expect(root.querySelector('strong').textContent).toBe('what I found');
    expect(root.querySelector('ol > li em').textContent).toBe('done');
  });

  test('a reply of nothing but markers and brackets shows them all', () => {
    const root = render('** __ * _ < > [ ] ( ) ! # `');
    onlySafeElements(root);
    expect(root.textContent).toBe('** __ * _ < > [ ] ( ) ! # `');
  });
});

describe('the subset, rendered', () => {
  test('bold, italics, a list and line breaks come out as their elements, with the words as text', () => {
    const root = render('You have **4 open errands**, *one* overdue:\n- Pay the plumber\n- Call the vet\n\nThat is all.\nBye.');
    expect([...root.children].map((c) => c.tagName)).toEqual(['P', 'UL', 'P']);
    expect(root.querySelector('strong').textContent).toBe('4 open errands');
    expect(root.querySelector('em').textContent).toBe('one');
    expect([...root.querySelectorAll('li')].map((li) => li.textContent)).toEqual(['Pay the plumber', 'Call the vet']);
    expect(root.querySelectorAll('br').length).toBe(1);
    expect(root.textContent).not.toContain('**');
  });
});

test('no part of the page renders HTML from a string ({@html}, innerHTML, outerHTML, insertAdjacentHTML)', () => {
  const files = [];
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) walk(path);
      else if (/\.(svelte|js)$/.test(name)) files.push(path);
    }
  };
  walk(join(process.cwd(), 'src'));
  expect(files.length).toBeGreaterThan(10);
  for (const file of files) {
    const source = readFileSync(file, 'utf-8').replace(/<!--[\s\S]*?-->/g, '').replace(/^\s*\/\/.*$/gm, '');
    expect(/\{@html|\.innerHTML\s*=|outerHTML\s*=|insertAdjacentHTML|document\.write/.test(source), file).toBe(false);
  }
});
