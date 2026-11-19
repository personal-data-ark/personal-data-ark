// The page's pages, in the navigation's order. Each has a key (its label on screen is
// names[`pages.<key>`], from the names file, never written here) and a component. Errands is
// stage D's; Approvals, Domains and Log stage F's; Chat stage G's; Model quality its own (DR-155). A page a later stage brings
// would use Later (its name, what it will be, and the stage).
import Approvals from '../pages/Approvals.svelte';
import Chat from '../pages/Chat.svelte';
import Domains from '../pages/Domains.svelte';
import Errands from '../pages/Errands.svelte';
import Log from '../pages/Log.svelte';
import Quality from '../pages/Quality.svelte';

export const PAGES = [
  { key: 'approvals', component: Approvals },
  { key: 'errands', component: Errands },
  { key: 'domains', component: Domains },
  { key: 'quality', component: Quality },
  { key: 'chat', component: Chat },
  { key: 'log', component: Log },
];

export const START = 'errands';

/** The page an address names: `#/<key>`, or `#/<key>/<more>` (a card: `#/approvals/<card>`). */
export function pageFor(hash) {
  const key = String(hash || '').replace(/^#\/?/, '').split('/')[0];
  return PAGES.find((page) => page.key === key) || PAGES.find((page) => page.key === START);
}
