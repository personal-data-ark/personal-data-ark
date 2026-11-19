// The page's one way to its server: JSON over fetch, same origin. Every change carries the
// page's own header (X-Ark-Request), which the server requires of a write: a form on another
// site cannot send it, so a hostile page open in the same browser cannot write through the
// sidecar's sign-in.

export class ApiError extends Error {
  constructor(status, code, message, field) {
    super(message || 'The page could not do that.');
    this.status = status;
    this.code = code;
    this.field = field;
  }
}

export async function api(method, path, body) {
  const options = { method, credentials: 'same-origin', headers: { Accept: 'application/json' } };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.headers['X-Ark-Request'] = 'page';
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new ApiError(0, 'offline', 'The page cannot reach its server just now.');
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    throw new ApiError(response.status, data?.error, data?.message, data?.field);
  }
  return data;
}

export const loadSession = () => api('GET', '/api/session');
export const listErrands = () => api('GET', '/api/errands').then((data) => data.errands);
export const addErrand = (fields) => api('POST', '/api/errands', fields);
export const updateErrand = (id, fields) => api('PATCH', `/api/errands/${id}`, fields);

// Stage F: approval cards, the callers' levels and the log (the gateway's, through the page's
// server), and this device's notifications.
export const listCards = (state = 'all') => api('GET', `/api/cards?state=${state}`).then((data) => data.cards);
export const getCard = (id) => api('GET', `/api/cards/${encodeURIComponent(id)}`);
// An action card's Do it once carries the hash the card showed; the page's server signs it (DR-68).
export const answerCard = (id, answer, hash) => api('POST', `/api/cards/${encodeURIComponent(id)}/answer`,
  hash && answer === 'send-once' ? { answer, hash } : { answer });
export const loadDomains = () => api('GET', '/api/domains');
export const changeCaller = (id, change) => api('PATCH', `/api/callers/${encodeURIComponent(id)}`, change);
export const changeConnector = (change) => api('PATCH', '/api/connector', change);
export const loadLog = (before) => api('GET', `/api/log${before ? `?before=${before}` : ''}`).then((data) => data.entries);
export const pushInfo = () => api('GET', '/api/push');
export const subscribePush = (subscription) => api('POST', '/api/push/subscribe', subscription);
export const unsubscribePush = (endpoint) => api('POST', '/api/push/unsubscribe', { endpoint });

// Stage J: the action agent's VM, through the controller on the computer (start, stop, rebuild).
export const loadVm = () => api('GET', '/api/vm');
export const changeVm = (action) => api('POST', '/api/vm', { action });

// Model quality's report card (DR-155): grades, ranges, the trend, the setup and the canary, read-only.
export const loadQuality = () => api('GET', '/api/quality');
