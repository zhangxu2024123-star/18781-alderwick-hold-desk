/**
 * Small same-origin API client for the Alderwick Hold Desk.
 *
 * `fetchJson` separates network failures (AbortError / TypeError) from API
 * errors. Callers rely on that distinction: a network failure after a POST may
 * mean the server already committed, so the key must be reusable.
 */

let authToken = '';

export function setAuthToken(token) {
  authToken = token || '';
}

export class ApiError extends Error {
  constructor(status, code, message, details, fields) {
    super(message || 'The request failed.');
    this.name = 'ApiError';
    this.status = status;
    this.code = code || 'HTTP_ERROR';
    this.details = details || null;
    this.fields = fields || null;
    this.isApiError = true;
  }
}

function buildQuery(params) {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params || {})) {
    if (value === null || value === undefined || value === '') continue;
    if (typeof value === 'boolean') q.set(key, value ? 'true' : 'false');
    else q.set(key, String(value));
  }
  const text = q.toString();
  return text ? `?${text}` : '';
}

async function fetchJson(path, { method = 'GET', body, headers = {}, signal } = {}) {
  const finalHeaders = { Accept: 'application/json', ...headers };
  if (body !== undefined) finalHeaders['Content-Type'] = 'application/json';
  if (authToken) finalHeaders.Authorization = `Bearer ${authToken}`;

  let response;
  try {
    response = await fetch(path, {
      method,
      headers: finalHeaders,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
      cache: 'no-store',
    });
  } catch (error) {
    if (error && error.name === 'AbortError') throw error;
    const wrapped = new Error('Network error — the request may not have reached the desk.');
    wrapped.name = 'NetworkError';
    wrapped.isNetworkError = true;
    throw wrapped;
  }

  let data = null;
  try {
    data = await response.json();
  } catch (error) {
    data = null;
  }

  if (!response.ok) {
    const err = data && data.error ? data.error : {};
    throw new ApiError(
      response.status,
      err.code || 'HTTP_ERROR',
      err.message || `The request failed (${response.status}).`,
      err.details || null,
      err.fields || null,
    );
  }
  return data;
}

export const api = {
  getMe() {
    return fetchJson('/api/me').then((data) => data.user);
  },
  listMembers(signal) {
    return fetchJson('/api/members', { signal });
  },
  listTools(params, signal) {
    return fetchJson(`/api/tools${buildQuery(params)}`, { signal });
  },
  listHolds(params, signal) {
    return fetchJson(`/api/holds${buildQuery(params)}`, { signal });
  },
  createHold(payload, idempotencyKey) {
    return fetchJson('/api/holds', {
      method: 'POST',
      body: payload,
      headers: { 'Idempotency-Key': idempotencyKey },
    });
  },
  actOnHold(holdId, action, body, idempotencyKey) {
    const headers = {};
    if (idempotencyKey) headers['Idempotency-Key'] = idempotencyKey;
    return fetchJson(`/api/holds/${encodeURIComponent(holdId)}/${action}`, {
      method: 'POST',
      body,
      headers,
    });
  },
};
