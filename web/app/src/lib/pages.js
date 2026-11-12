// The page's pages, in the navigation's order. Each has a key (its label on screen is
// names[`pages.<key>`], from the names file, never written here) and a component. Errands is
// built (stage D); the others show what they will be until their stage puts its own component
// in place of Later: Approvals, Domains and Log in stage F, Chat in stage G.
import Errands from '../pages/Errands.svelte';
import Later from '../pages/Later.svelte';

export const PAGES = [
  {
    key: 'approvals',
    component: Later,
    stage: 'F',
    about: () => 'When a caller asks for more than its level allows, the card comes here, and you decide once: send it, or not this time.',
  },
  { key: 'errands', component: Errands },
  {
    key: 'domains',
    component: Later,
    stage: 'F',
    about: (names) =>
      `${names['domains.mail']}, ${names['domains.calendar']} and ${names['domains.errands']}: what each caller may see of each, and changing it.`,
  },
  {
    key: 'chat',
    component: Later,
    stage: 'G',
    about: (names) => `Talk with ${names['assistant.name']} about your own day, on your own computer.`,
  },
  {
    key: 'log',
    component: Later,
    stage: 'F',
    about: () => 'Every answer that left for a caller, what it held, and the rule it was given by.',
  },
];

export const START = 'errands';

export function pageFor(hash) {
  const key = String(hash || '').replace(/^#\/?/, '');
  return PAGES.find((page) => page.key === key) || PAGES.find((page) => page.key === START);
}
