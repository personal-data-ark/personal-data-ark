// The page's pages, in the navigation's order. Each has a key (its label on screen is
// names[`pages.<key>`], from the names file, never written here) and a component. Errands is
// stage D's; Approvals, Domains and Log stage F's; Chat shows what it will be until stage G puts
// its own component in place of Later.
import Approvals from '../pages/Approvals.svelte';
import Domains from '../pages/Domains.svelte';
import Errands from '../pages/Errands.svelte';
import Later from '../pages/Later.svelte';
import Log from '../pages/Log.svelte';

export const PAGES = [
  { key: 'approvals', component: Approvals },
  { key: 'errands', component: Errands },
  { key: 'domains', component: Domains },
  {
    key: 'chat',
    component: Later,
    stage: 'G',
    about: (names) => `Talk with ${names['assistant.name']} about your own day, on your own computer.`,
  },
  { key: 'log', component: Log },
];

export const START = 'errands';

/** The page an address names: `#/<key>`, or `#/<key>/<more>` (a card: `#/approvals/<card>`). */
export function pageFor(hash) {
  const key = String(hash || '').replace(/^#\/?/, '').split('/')[0];
  return PAGES.find((page) => page.key === key) || PAGES.find((page) => page.key === START);
}
