import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api, setAuthToken } from './api.js';
import './styles.css';

const TOOL_PAGE_SIZE = 8;
const HOLD_PAGE_SIZE = 10;
const CATEGORIES = ['Power tools', 'Automotive', 'Home', 'Garden', 'Workshop', 'Measuring'];
const HOLD_STATES = ['requested', 'approved', 'issued', 'returned', 'cancelled'];

const DEMO_USERS = [
  { key: 'staff', label: 'Mira Solano · staff', token: 'alder-demo-staff-mira' },
  { key: 'jonas', label: 'Jonas Vale · member', token: 'alder-demo-member-jonas' },
  { key: 'petra', label: 'Petra Nwosu · member', token: 'alder-demo-member-petra' },
  { key: 'idris', label: 'Idris Halloway · member', token: 'alder-demo-member-idris' },
];

const ACTION_STATE = {
  approve: 'approved',
  issue: 'issued',
  cancel: 'cancelled',
  returnGood: 'returned',
  returnDamaged: 'returned',
};

const ACTION_LABEL = {
  approve: 'Approved',
  issue: 'Issued',
  cancel: 'Cancelled',
  returnGood: 'Returned (good)',
  returnDamaged: 'Returned (damaged)',
};

function makeKey(prefix = 'ui') {
  if (globalThis.crypto && typeof globalThis.crypto.randomUUID === 'function') {
    return `${prefix}-${globalThis.crypto.randomUUID()}`;
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

function LoginScreen({ onLogin, busy, error }) {
  const [token, setToken] = useState('');
  return (
    <div className="login-shell">
      <main className="login-card">
        <p className="eyebrow">Alderwick Tool Library · fictional demo</p>
        <h1>Hold Desk</h1>
        <p className="lede">
          Keep the community tool library moving: track held copies, approve requests, issue kits and
          record returns. Sign in with a demo access token to begin.
        </p>
        <form onSubmit={(event) => { event.preventDefault(); if (token.trim()) onLogin(token.trim()); }}>
          <label className="field-label" htmlFor="login-token">Access token</label>
          <input
            id="login-token"
            data-testid="login-token"
            className="text-input"
            value={token}
            onChange={(event) => setToken(event.target.value)}
            placeholder="alder-demo-…"
            autoComplete="off"
          />
          <button className="btn btn-primary btn-wide" data-testid="login-submit" type="submit" disabled={busy || !token.trim()}>
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
        {error ? <p className="banner banner-error" data-testid="login-error" role="alert">{error}</p> : null}
        <div className="demo-identities">
          <p className="field-label">Demo identities</p>
          <div className="demo-buttons">
            {DEMO_USERS.map((user) => (
              <button
                key={user.key}
                type="button"
                className="btn btn-quiet"
                data-testid={`demo-${user.key}`}
                disabled={busy}
                onClick={() => onLogin(user.token)}
                title={user.token}
              >
                {user.label}
              </button>
            ))}
          </div>
          <p className="fine-print">
            Demo tokens are placeholders in the seed database. Everything here is fictional.
          </p>
        </div>
      </main>
      <aside className="login-aside" aria-hidden="true">
        <div className="login-aside-inner">
          <p className="aside-kicker">Hold Desk principles</p>
          <ol>
            <li>One open hold per member and tool.</li>
            <li>A reservation is a promise: never oversell the last copy.</li>
            <li>Every command carries the version it was based on.</li>
            <li>A retried request is the same request — same key, same result.</li>
          </ol>
        </div>
      </aside>
    </div>
  );
}

function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem('alder_token') || '');
  const [me, setMe] = useState(null);
  const [authBusy, setAuthBusy] = useState(Boolean(token));
  const [authError, setAuthError] = useState('');

  useEffect(() => {
    if (!token) { setAuthBusy(false); return undefined; }
    let cancelled = false;
    setAuthToken(token);
    setAuthBusy(true);
    api.getMe()
      .then((user) => { if (!cancelled) { setMe(user); setAuthError(''); setAuthBusy(false); } })
      .catch((error) => {
        if (cancelled) return;
        sessionStorage.removeItem('alder_token');
        setAuthToken('');
        setMe(null);
        setToken('');
        setAuthError(error.message || 'Sign in failed.');
        setAuthBusy(false);
      });
    return () => { cancelled = true; };
  }, [token]);

  async function login(rawToken) {
    setAuthError('');
    setAuthBusy(true);
    setAuthToken(rawToken);
    try {
      const user = await api.getMe();
      sessionStorage.setItem('alder_token', rawToken);
      setMe(user);
      setToken(rawToken);
    } catch (error) {
      setAuthToken('');
      setAuthError(error.message || 'Sign in failed.');
    } finally {
      setAuthBusy(false);
    }
  }

  function logout() {
    sessionStorage.removeItem('alder_token');
    setAuthToken('');
    setMe(null);
    setToken('');
    setAuthError('');
  }

  if (!me) {
    return <LoginScreen onLogin={login} busy={authBusy} error={authError} />;
  }
  return <Desk me={me} onSignOut={logout} />;
}

function Desk({ me, onSignOut }) {
  // ---------------------------------------------------------------- catalogue
  const [searchInput, setSearchInput] = useState('');
  const [searchTerm, setSearchTerm] = useState('');
  const [category, setCategory] = useState('');
  const [availableOnly, setAvailableOnly] = useState(false);
  const [toolSort, setToolSort] = useState('name');
  const [toolOrder, setToolOrder] = useState('asc');
  const [toolPage, setToolPage] = useState(1);
  const [toolsNonce, setToolsNonce] = useState(0);
  const [toolData, setToolData] = useState(null);
  const [toolsLoading, setToolsLoading] = useState(false);
  const [toolsError, setToolsError] = useState('');
  const toolSeq = useRef(0);

  useEffect(() => {
    const handle = setTimeout(() => setSearchTerm(searchInput.trim()), 180);
    return () => clearTimeout(handle);
  }, [searchInput]);

  useEffect(() => {
    const controller = new AbortController();
    const seq = ++toolSeq.current;
    setToolsLoading(true);
    api.listTools({
      search: searchTerm,
      category,
      available: availableOnly ? true : null,
      sort: toolSort,
      order: toolOrder,
      page: toolPage,
      page_size: TOOL_PAGE_SIZE,
    }, controller.signal)
      .then((data) => {
        if (seq !== toolSeq.current) return;
        setToolData(data);
        setToolsError('');
      })
      .catch((error) => {
        if (error.name === 'AbortError' || seq !== toolSeq.current) return;
        setToolsError(error.message || 'Could not load the catalogue.');
      })
      .finally(() => {
        if (seq === toolSeq.current) setToolsLoading(false);
      });
    return () => controller.abort();
  }, [searchTerm, category, availableOnly, toolSort, toolOrder, toolPage, toolsNonce]);

  useEffect(() => {
    if (toolData && toolPage > 1 && toolPage > Math.max(1, toolData.total_pages)) {
      setToolPage(Math.max(1, toolData.total_pages));
    }
  }, [toolData, toolPage]);

  const reloadTools = useCallback(() => setToolsNonce((n) => n + 1), []);

  function applyToolUpdate(tool) {
    if (!tool) return;
    setToolData((prev) => (prev
      ? { ...prev, items: prev.items.map((item) => (item.id === tool.id ? tool : item)) }
      : prev));
  }

  // -------------------------------------------------------------------- holds
  const [holdStateFilter, setHoldStateFilter] = useState('');
  const [holdPage, setHoldPage] = useState(1);
  const [holdData, setHoldData] = useState(null);
  const [holdsLoading, setHoldsLoading] = useState(false);
  const [holdsError, setHoldsError] = useState('');
  const holdSeq = useRef(0);

  const loadHolds = useCallback(async () => {
    const seq = ++holdSeq.current;
    setHoldsLoading(true);
    try {
      const data = await api.listHolds({ state: holdStateFilter, page: holdPage, page_size: HOLD_PAGE_SIZE });
      if (seq === holdSeq.current) {
        setHoldData(data);
        setHoldsError('');
      }
      return data;
    } catch (error) {
      if (seq === holdSeq.current) setHoldsError(error.message || 'Could not load holds.');
      return null;
    } finally {
      if (seq === holdSeq.current) setHoldsLoading(false);
    }
  }, [holdStateFilter, holdPage]);

  useEffect(() => { loadHolds(); }, [loadHolds]);

  // ------------------------------------------------------------------ members
  const [members, setMembers] = useState([]);
  useEffect(() => {
    if (me.role !== 'staff') { setMembers([]); return undefined; }
    let cancelled = false;
    api.listMembers()
      .then((data) => { if (!cancelled) setMembers(data.items || []); })
      .catch(() => { if (!cancelled) setMembers([]); });
    return () => { cancelled = true; };
  }, [me.role]);

  // ---------------------------------------------------------- action feedback
  const [busyHold, setBusyHold] = useState(null);
  const [notice, setNotice] = useState('');
  const [actionError, setActionError] = useState('');
  const [conflictNotice, setConflictNotice] = useState('');

  async function runAction(hold, kind) {
    if (busyHold) return;
    setBusyHold(hold.id);
    setNotice('');
    setActionError('');
    setConflictNotice('');

    // Optimistic row: the desk reacts immediately, then reconciles with the reply.
    setHoldData((prev) => (prev ? {
      ...prev,
      items: prev.items.map((item) => (item.id === hold.id ? { ...item, state: ACTION_STATE[kind] } : item)),
    } : prev));

    try {
      let result;
      if (kind === 'approve') {
        result = await api.actOnHold(hold.id, 'approve', { expected_version: hold.version });
      } else if (kind === 'issue') {
        const key = makeKey(`issue-${hold.id}-v${hold.version}`);
        result = await api.actOnHold(hold.id, 'issue', { expected_version: hold.version }, key);
      } else if (kind === 'cancel') {
        result = await api.actOnHold(hold.id, 'cancel', { expected_version: hold.version });
      } else if (kind === 'returnGood') {
        result = await api.actOnHold(hold.id, 'return', { expected_version: hold.version, condition: 'good' });
      } else {
        result = await api.actOnHold(hold.id, 'return', { expected_version: hold.version, condition: 'damaged' });
      }
      setHoldData((prev) => (prev ? {
        ...prev,
        items: prev.items.map((item) => (item.id === result.hold.id ? result.hold : item)),
      } : prev));
      applyToolUpdate(result.tool);
      setNotice(`${ACTION_LABEL[kind]} ${hold.id}.`);
      await loadHolds();
    } catch (error) {
      // Roll the optimistic change back, then reload both panels from the server.
      setHoldData((prev) => (prev ? {
        ...prev,
        items: prev.items.map((item) => (item.id === hold.id ? hold : item)),
      } : prev));
      if (error.code === 'VERSION_CONFLICT') {
        setConflictNotice('That hold changed on another desk. The latest state has been loaded — review it before trying again.');
      } else {
        setActionError(error.message || 'The action failed.');
      }
      reloadTools();
      await loadHolds();
    } finally {
      setBusyHold(null);
    }
  }

  // --------------------------------------------------------------- hold form
  const [formTool, setFormTool] = useState(null);
  const [formQuantity, setFormQuantity] = useState(1);
  const [formNote, setFormNote] = useState('');
  const [formMember, setFormMember] = useState('');
  const [intentKey, setIntentKey] = useState(() => makeKey('hold'));
  const [pendingRetry, setPendingRetry] = useState(null);
  const [formBusy, setFormBusy] = useState(false);
  const [formError, setFormError] = useState('');

  function openHoldForm(tool) {
    setFormTool(tool);
    setFormQuantity(1);
    setFormNote('');
    setFormMember(members[0] ? members[0].id : '');
    setIntentKey(makeKey('hold'));
    setPendingRetry(null);
    setFormError('');
  }

  function editFormField(setter, value) {
    setter(value);
    setFormError('');
    if (pendingRetry) {
      // The fields changed, so this is a new intent and needs a new key.
      setPendingRetry(null);
      setIntentKey(makeKey('hold'));
    }
  }

  function buildPayload() {
    const payload = { tool_id: formTool.id, quantity: Number(formQuantity), note: formNote };
    if (me.role === 'staff') payload.member_id = formMember;
    return payload;
  }

  function payloadProblem(payload) {
    if (!Number.isInteger(payload.quantity) || payload.quantity < 1 || payload.quantity > 3) {
      return 'Quantity must be a whole number from 1 to 3.';
    }
    if (String(payload.note || '').trim().length > 140) return 'Note must be at most 140 characters.';
    if (me.role === 'staff' && !payload.member_id) return 'Choose a member for this hold.';
    return '';
  }

  async function sendHold(payload, key) {
    setFormBusy(true);
    setFormError('');
    try {
      const result = await api.createHold(payload, key);
      setFormTool(null);
      setPendingRetry(null);
      setIntentKey(makeKey('hold'));
      setFormBusy(false);
      setNotice(`Hold ${result.hold.id} requested for ${result.hold.member_name}.`);
      await loadHolds();
    } catch (error) {
      setFormBusy(false);
      if (error.isNetworkError) {
        // Keep the exact key and payload: the server may already have committed.
        setPendingRetry({ payload, key });
        setFormError('The request may have reached the desk. Retry safely — the same request key will be reused.');
      } else {
        setPendingRetry(null);
        setFormError(error.message || 'Could not create the hold.');
      }
    }
  }

  function submitHold(event) {
    event.preventDefault();
    if (!formTool || formBusy) return;
    const payload = buildPayload();
    const problem = payloadProblem(payload);
    if (problem) { setFormError(problem); return; }
    sendHold(payload, intentKey);
  }

  function retryHold() {
    if (!pendingRetry || formBusy) return;
    sendHold(pendingRetry.payload, pendingRetry.key);
  }

  // ------------------------------------------------------------------ markup
  const tools = toolData ? toolData.items : [];
  const holds = holdData ? holdData.items : [];

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">A</span>
          <div>
            <p className="eyebrow">Alderwick Tool Library</p>
            <h1>Hold Desk</h1>
          </div>
        </div>
        <div className="topbar-right">
          <span className="whoami" data-testid="whoami">{me.name} · {me.role}</span>
          <button className="btn btn-quiet" data-testid="sign-out" type="button" onClick={onSignOut}>Sign out</button>
        </div>
      </header>

      <main className="desk-grid">
        <section className="panel catalogue" aria-labelledby="catalogue-heading">
          <div className="panel-head">
            <div>
              <h2 id="catalogue-heading">Catalogue</h2>
              <p className="panel-sub">Borrowable kits and their live copy counts.</p>
            </div>
            {toolData ? <span className="count-pill" data-testid="tools-total">{toolData.total} tools</span> : null}
          </div>

          <div className="filters">
            <div className="field field-grow">
              <label className="field-label" htmlFor="search-input">Search</label>
              <input
                id="search-input"
                data-testid="search-input"
                className="text-input"
                placeholder="Drill, sander, lift…"
                value={searchInput}
                onChange={(event) => { setSearchInput(event.target.value); setToolPage(1); }}
              />
            </div>
            <div className="field">
              <label className="field-label" htmlFor="category-select">Category</label>
              <select
                id="category-select"
                data-testid="category-select"
                className="text-input"
                value={category}
                onChange={(event) => { setCategory(event.target.value); setToolPage(1); }}
              >
                <option value="">All categories</option>
                {CATEGORIES.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
            </div>
            <div className="field">
              <label className="field-label" htmlFor="sort-select">Sort by</label>
              <select
                id="sort-select"
                data-testid="sort-select"
                className="text-input"
                value={toolSort}
                onChange={(event) => { setToolSort(event.target.value); setToolPage(1); }}
              >
                <option value="name">Name</option>
                <option value="available">Available copies</option>
                <option value="total">Total copies</option>
              </select>
            </div>
            <div className="field field-small">
              <label className="field-label" htmlFor="order-select">Direction</label>
              <select
                id="order-select"
                data-testid="order-select"
                className="text-input"
                value={toolOrder}
                onChange={(event) => { setToolOrder(event.target.value); setToolPage(1); }}
              >
                <option value="asc">Ascending</option>
                <option value="desc">Descending</option>
              </select>
            </div>
          </div>
          <label className="check-row" htmlFor="available-only">
            <input
              id="available-only"
              data-testid="available-only"
              type="checkbox"
              checked={availableOnly}
              onChange={(event) => { setAvailableOnly(event.target.checked); setToolPage(1); }}
            />
            <span>Only tools with a free copy</span>
          </label>

          {toolsError ? <p className="banner banner-error" data-testid="catalogue-error" role="alert">{toolsError}</p> : null}

          <div className="tool-grid" aria-busy={toolsLoading}>
            {!toolData && toolsLoading ? <p className="empty-state">Loading catalogue…</p> : null}
            {toolData && tools.length === 0 ? (
              <p className="empty-state" data-testid="catalogue-empty">No tools match these filters.</p>
            ) : null}
            {tools.map((tool) => (
              <article className="tool-card" data-testid="tool-card" data-tool-id={tool.id} key={tool.id}>
                <div className="tool-card-top">
                  <span className="tool-id">{tool.id}</span>
                  <span className={`tag ${tool.status === 'retired' ? 'tag-muted' : 'tag-category'}`}>{tool.status === 'retired' ? 'Retired' : tool.category}</span>
                </div>
                <h3>{tool.name}</h3>
                <p className="availability">
                  <strong data-testid={`tool-available-${tool.id}`}>{tool.copies_available}</strong>
                  <span> free of {tool.copies_total}</span>
                </p>
                <p className="counter-line">
                  On loan {tool.copies_on_loan} · Reserved {tool.copies_reserved} · In repair {tool.copies_in_repair}
                </p>
                <button
                  type="button"
                  className="btn btn-primary btn-small"
                  data-testid={`request-${tool.id}`}
                  disabled={tool.status !== 'active'}
                  onClick={() => openHoldForm(tool)}
                >
                  {tool.status === 'active' ? 'Request hold' : 'Not requestable'}
                </button>
              </article>
            ))}
          </div>

          <div className="pager">
            <button
              type="button"
              className="btn btn-quiet"
              data-testid="tools-prev"
              disabled={!toolData || toolData.page <= 1 || toolsLoading}
              onClick={() => setToolPage((page) => Math.max(1, page - 1))}
            >
              ← Previous
            </button>
            <span className="pager-info" data-testid="tools-page-info">
              {toolData ? `Page ${toolData.page} of ${Math.max(1, toolData.total_pages)}` : 'Page —'}
            </span>
            <button
              type="button"
              className="btn btn-quiet"
              data-testid="tools-next"
              disabled={!toolData || !toolData.has_next || toolsLoading}
              onClick={() => setToolPage((page) => page + 1)}
            >
              Next →
            </button>
          </div>
        </section>

        <section className="panel holds" aria-labelledby="holds-heading">
          <div className="panel-head">
            <div>
              <h2 id="holds-heading">Holds {me.role === 'staff' ? 'queue' : '— my requests'}</h2>
              <p className="panel-sub">{me.role === 'staff' ? 'Approve, issue and receive kits in the order they arrive.' : 'Follow your requests and cancel one while it is still open.'}</p>
            </div>
            <button type="button" className="btn btn-quiet" data-testid="holds-refresh" onClick={() => loadHolds()} disabled={holdsLoading}>
              {holdsLoading ? 'Refreshing…' : 'Refresh'}
            </button>
          </div>

          {conflictNotice ? <p className="banner banner-warn" data-testid="conflict-banner" role="status">{conflictNotice}</p> : null}
          {actionError ? <p className="banner banner-error" data-testid="action-error" role="alert">{actionError}</p> : null}
          {notice ? <p className="banner banner-ok" data-testid="notice" role="status">{notice}</p> : null}

          {formTool ? (
            <form className="hold-form" data-testid="hold-form" onSubmit={submitHold}>
              <h3>Request a hold — {formTool.name}</h3>
              {me.role === 'staff' ? (
                <div className="field">
                  <label className="field-label" htmlFor="hold-member">Member</label>
                  <select
                    id="hold-member"
                    data-testid="hold-member"
                    className="text-input"
                    value={formMember}
                    onChange={(event) => editFormField(setFormMember, event.target.value)}
                  >
                    <option value="">Choose a member…</option>
                    {members.map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}
                  </select>
                </div>
              ) : <p className="fine-print">Requesting for yourself.</p>}
              <div className="form-row">
                <div className="field field-small">
                  <label className="field-label" htmlFor="hold-quantity">Copies</label>
                  <input
                    id="hold-quantity"
                    data-testid="hold-quantity"
                    className="text-input"
                    type="number"
                    min="1"
                    max="3"
                    step="1"
                    value={formQuantity}
                    onChange={(event) => editFormField(setFormQuantity, Number(event.target.value))}
                  />
                </div>
                <div className="field field-grow">
                  <label className="field-label" htmlFor="hold-note">Note (optional)</label>
                  <textarea
                    id="hold-note"
                    data-testid="hold-note"
                    className="text-input note-input"
                    maxLength={140}
                    rows={2}
                    placeholder="What is the job?"
                    value={formNote}
                    onChange={(event) => editFormField(setFormNote, event.target.value)}
                  />
                </div>
              </div>
              {formError ? <p className="banner banner-error" data-testid="form-error" role="alert">{formError}</p> : null}
              <div className="form-actions">
                {pendingRetry ? (
                  <button
                    type="button"
                    className="btn btn-primary"
                    data-testid="hold-retry"
                    onClick={retryHold}
                    disabled={formBusy}
                  >
                    {formBusy ? 'Retrying…' : 'Retry request'}
                  </button>
                ) : (
                  <button
                    type="submit"
                    className="btn btn-primary"
                    data-testid="hold-submit"
                    disabled={formBusy}
                  >
                    {formBusy ? 'Requesting…' : 'Request hold'}
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-quiet"
                  data-testid="hold-cancel"
                  onClick={() => { setFormTool(null); setPendingRetry(null); setFormError(''); }}
                  disabled={formBusy}
                >
                  Close
                </button>
              </div>
            </form>
          ) : null}

          <div className="holds-filter">
            <label className="field-label" htmlFor="hold-state-filter">Show</label>
            <select
              id="hold-state-filter"
              data-testid="hold-state-filter"
              className="text-input"
              value={holdStateFilter}
              onChange={(event) => { setHoldStateFilter(event.target.value); setHoldPage(1); }}
            >
              <option value="">All states</option>
              {HOLD_STATES.map((state) => <option key={state} value={state}>{state}</option>)}
            </select>
          </div>

          {holdsError ? <p className="banner banner-error" data-testid="holds-error" role="alert">{holdsError}</p> : null}

          <div className="hold-table-wrap">
            <table className="hold-table" aria-busy={holdsLoading}>
              <thead>
                <tr>
                  <th scope="col">Hold</th>
                  <th scope="col">Tool</th>
                  <th scope="col">For</th>
                  <th scope="col">Copies</th>
                  <th scope="col">State</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {holds.map((hold) => (
                  <tr data-testid="hold-row" data-hold-id={hold.id} key={hold.id}>
                    <td>
                      <span className="hold-id">{hold.id}</span>
                      <span className="hold-version" data-testid={`hold-version-${hold.id}`}>v{hold.version}</span>
                    </td>
                    <td>
                      <strong>{hold.tool_name}</strong>
                      <span className="hold-tool-id">{hold.tool_id}</span>
                      {hold.note ? <span className="hold-note">{hold.note}</span> : null}
                    </td>
                    <td>{hold.member_name}</td>
                    <td className="numeric">{hold.quantity}</td>
                    <td>
                      <span className={`state-chip state-${hold.state}`} data-testid={`hold-state-${hold.id}`}>{hold.state}</span>
                    </td>
                    <td className="actions-cell">
                      {me.role === 'staff' && hold.state === 'requested' ? (
                        <button type="button" className="btn btn-primary btn-tiny" data-testid={`approve-${hold.id}`} disabled={busyHold === hold.id} onClick={() => runAction(hold, 'approve')}>Approve</button>
                      ) : null}
                      {me.role === 'staff' && hold.state === 'approved' ? (
                        <button type="button" className="btn btn-primary btn-tiny" data-testid={`issue-${hold.id}`} disabled={busyHold === hold.id} onClick={() => runAction(hold, 'issue')}>Issue</button>
                      ) : null}
                      {me.role === 'staff' && hold.state === 'issued' ? (
                        <>
                          <button type="button" className="btn btn-quiet btn-tiny" data-testid={`return-good-${hold.id}`} disabled={busyHold === hold.id} onClick={() => runAction(hold, 'returnGood')}>Return good</button>
                          <button type="button" className="btn btn-warn btn-tiny" data-testid={`return-damaged-${hold.id}`} disabled={busyHold === hold.id} onClick={() => runAction(hold, 'returnDamaged')}>Return damaged</button>
                        </>
                      ) : null}
                      {(me.role === 'staff' || hold.member_id === me.id) && (hold.state === 'requested' || hold.state === 'approved') ? (
                        <button type="button" className="btn btn-quiet btn-tiny" data-testid={`cancel-${hold.id}`} disabled={busyHold === hold.id} onClick={() => runAction(hold, 'cancel')}>Cancel</button>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {holdData && holds.length === 0 ? <p className="empty-state">No holds in this view.</p> : null}
            {!holdData && holdsLoading ? <p className="empty-state">Loading holds…</p> : null}
          </div>

          <div className="pager">
            <button
              type="button"
              className="btn btn-quiet"
              data-testid="holds-prev"
              disabled={!holdData || holdData.page <= 1 || holdsLoading}
              onClick={() => setHoldPage((page) => Math.max(1, page - 1))}
            >
              ← Previous
            </button>
            <span className="pager-info" data-testid="holds-page-info">
              {holdData ? `Page ${holdData.page} of ${Math.max(1, holdData.total_pages)}` : 'Page —'}
            </span>
            <button
              type="button"
              className="btn btn-quiet"
              data-testid="holds-next"
              disabled={!holdData || !holdData.has_next || holdsLoading}
              onClick={() => setHoldPage((page) => page + 1)}
            >
              Next →
            </button>
          </div>
        </section>
      </main>

      <footer className="footer">
        <span>Alderwick Tool Library · fictional demo data</span>
        <span>Hold Desk v1.0</span>
      </footer>
    </div>
  );
}

export default App;
