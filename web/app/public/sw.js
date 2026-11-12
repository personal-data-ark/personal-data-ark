// The page's service worker. It makes the page installable to the home screen, and keeps a copy
// of the page's own files so the shell still opens when the network is gone. It never keeps an
// answer of the API (errands are always fetched fresh from the page's server) and never a
// refused answer. Web push (stage F): a push shows its fixed words; a tap on it opens the page at
// its card (an iPhone's web-app notification has no buttons, so the answer is given on the page).
const CACHE = 'pda-page-v1';
const CARD = /^c-[A-Za-z0-9_-]{16,40}$/;

/** The page's own address of a card: only `/#/approvals/<card>` on this origin, whatever the push
 *  says; anything else opens the Approvals page. */
function cardAddress(data) {
  const card = data && typeof data.card === 'string' && CARD.test(data.card) ? data.card : null;
  return new URL(card ? `/#/approvals/${card}` : '/#/approvals', self.location.origin).href;
}

self.addEventListener('push', (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = {};
  }
  const title = typeof data.title === 'string' && data.title ? data.title : '';
  const body = typeof data.body === 'string' ? data.body : '';
  event.waitUntil(self.registration.showNotification(title, {
    body, tag: data.card, data: { url: cardAddress(data) },
  }));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = cardAddress({ card: new URL(event.notification.data?.url || '/', self.location.origin).hash
    .replace(/^#\/approvals\//, '') });
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((open) => {
      const mine = open.find((client) => new URL(client.url).origin === self.location.origin);
      if (mine) return mine.navigate(url).then((client) => (client || mine).focus());
      return self.clients.openWindow(url);
    }),
  );
});

self.addEventListener('install', () => self.skipWaiting());

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET' || url.origin !== self.location.origin || url.pathname.startsWith('/api/')) {
    return;
  }
  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (response.ok) {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(event.request, copy));
        }
        return response;
      })
      .catch(() => caches.match(event.request).then((hit) => hit || caches.match('/'))),
  );
});
