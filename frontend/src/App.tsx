import { FormEvent, useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { ApiError, api, Credentials } from './services/api';
import type {
  ApiKey,
  Health,
  LoadResult,
  Metrics,
  Subscription,
  Tier,
  Violation,
} from './types';
import { MetricCard } from './components/MetricCard';
import { LoadingError } from './components/LoadingError';

function errorText(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Authentication failed. Check the API key or administrator token.';
    if (error.status === 403) return 'You do not have permission to perform this operation.';
    return error.message;
  }
  return 'Unable to connect to the backend.';
}

export default function App() {
  const [apiKey, setApiKey] = useState('');
  const [adminToken, setAdminToken] = useState('');
  const [submittedKey, setSubmittedKey] = useState('');
  const [health, setHealth] = useState<Health | null>(null);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [subscription, setSubscription] = useState<Subscription | null>(null);
  const [keys, setKeys] = useState<ApiKey[]>([]);
  const [tiers, setTiers] = useState<Tier[]>([]);
  const [violations, setViolations] = useState<Violation[]>([]);
  const [loadResults, setLoadResults] = useState<LoadResult[]>([]);
  const [newKey, setNewKey] = useState('');
  const [loading, setLoading] = useState(false);
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const credentials: Credentials = {
    apiKey: submittedKey || undefined,
    adminToken: adminToken || undefined,
  };

  const refreshPublic = async () => {
    try {
      const [healthValue, tierValue] = await Promise.all([
        api.health(),
        api.tiers(),
      ]);
      setHealth(healthValue);
      setTiers(tierValue);
    } catch (caught) {
      setError(errorText(caught));
    }
  };

  const refreshAuthenticated = async (key = submittedKey) => {
    if (!key) return;
    setLoading(true);
    setError(null);
    const authenticated: Credentials = {
      apiKey: key,
      adminToken: adminToken || undefined,
    };
    try {
      const [metricsValue, subscriptionValue, keysValue, violationsValue] =
        await Promise.all([
          api.metrics(authenticated),
          api.subscription(authenticated),
          api.keys(authenticated),
          api.violations(authenticated),
        ]);
      setMetrics(metricsValue);
      setSubscription(subscriptionValue);
      setKeys(keysValue);
      setViolations(violationsValue);
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refreshPublic();
  }, []);

  useEffect(() => {
    if (!submittedKey) return;
    refreshAuthenticated(submittedKey);
  }, [submittedKey]);

  const connectKey = (event: FormEvent) => {
    event.preventDefault();
    if (!apiKey.trim()) {
      setError('Enter a valid API key.');
      return;
    }
    setSubmittedKey(apiKey.trim());
  };

  const createKey = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!adminToken) {
      setError('Administrator token required.');
      return;
    }
    const form = new FormData(event.currentTarget);
    try {
      setLoading(true);
      setError(null);
      const created = await api.createKey(credentials, {
        owner_id: String(form.get('owner') ?? ''),
        label: String(form.get('label') ?? '') || undefined,
        tier: String(form.get('tier') ?? 'free'),
      });
      setNewKey(created.raw_key);
      if (submittedKey) await refreshAuthenticated(submittedKey);
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setLoading(false);
    }
  };

  const revokeKey = async (id: number) => {
    if (!submittedKey) return;
    try {
      await api.revokeKey(id, credentials);
      await refreshAuthenticated(submittedKey);
    } catch (caught) {
      setError(errorText(caught));
    }
  };

  const rotateKey = async (id: number) => {
    if (!submittedKey) return;
    try {
      const rotated = await api.rotateKey(id, credentials);
      setNewKey(rotated.raw_key);
      setSubmittedKey(rotated.raw_key);
      setApiKey(rotated.raw_key);
    } catch (caught) {
      setError(errorText(caught));
    }
  };

  const updateTier = async (tier: Tier) => {
    if (!adminToken) {
      setError('Administrator token required.');
      return;
    }
    const limit = window.prompt(
      `Requests per window for ${tier.tier_name}`,
      String(tier.requests_limit),
    );
    const seconds = window.prompt(
      `Window seconds for ${tier.tier_name}`,
      String(tier.window_seconds),
    );
    if (!limit || !seconds) return;
    try {
      await api.updateTier(credentials, tier.tier_name, {
        requests_limit: Number(limit),
        window_seconds: Number(seconds),
      });
      await refreshPublic();
      if (submittedKey) await refreshAuthenticated(submittedKey);
    } catch (caught) {
      setError(errorText(caught));
    }
  };

  const runLoadTest = async () => {
    if (!submittedKey) return;
    setTesting(true);
    setLoadResults([]);
    const results: LoadResult[] = [];
    for (let request = 1; request <= 105; request += 1) {
      try {
        const result = await api.runTestRequest(credentials);
        results.push({
          request,
          ...result,
          timestamp: new Date().toISOString(),
        });
      } catch (caught) {
        setError(errorText(caught));
        break;
      }
      setLoadResults([...results]);
      await new Promise((resolve) => window.setTimeout(resolve, 20));
    }
    setTesting(false);
    await refreshAuthenticated(submittedKey);
  };

  const allowed = metrics?.allowed_requests ?? 0;
  const rejected = metrics?.rejected_requests ?? 0;
  const avgLatency =
    loadResults.length
      ? (
          loadResults.reduce((sum, result) => sum + result.latency, 0) /
          loadResults.length
        ).toFixed(1)
      : 'N/A';

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand"><strong>RateGuard</strong><span>API Protection</span></div>
        {health ? (
          <div className={`health-pill ${health.status}`}>
            <span className="health-dot" />
            System {health.status}
          </div>
        ) : null}
      </header>

      <aside className="sidebar">
        <nav aria-label="Dashboard navigation">
          <a href="#overview">Overview</a>
          <a href="#keys">API keys</a>
          <a href="#subscription">Subscription</a>
          <a href="#analytics">Analytics</a>
          <a href="#administration">Administration</a>
          <a href="#health">Health</a>
        </nav>
      </aside>

      <main className="main-content">
        <section className="page-header">
          <div>
            <p className="eyebrow">Dashboard</p>
            <h1>API rate limiting</h1>
          </div>
          <button className="button secondary" onClick={() => {
            refreshPublic();
            if (submittedKey) refreshAuthenticated(submittedKey);
          }}>
            Refresh
          </button>
        </section>

        <section className="credential-panel" aria-label="Credentials">
          <form onSubmit={connectKey}>
            <label>
              API key
              <input
                type="password"
                value={apiKey}
                onChange={(event) => setApiKey(event.target.value)}
                placeholder="rl_..."
                autoComplete="off"
              />
            </label>
            <label>
              Admin token
              <input
                type="password"
                value={adminToken}
                onChange={(event) => setAdminToken(event.target.value)}
                placeholder="Optional"
                autoComplete="off"
              />
            </label>
            <button className="button primary" type="submit">Connect</button>
          </form>
          <p className="credential-note">Credentials are kept in memory only and are never written to browser storage.</p>
        </section>

        {error ? <p className="state state-error">{error}</p> : null}

        <section id="overview">
          <h2>Overview</h2>
          {!submittedKey ? (
            <LoadingError empty emptyText="Configure an API key to load usage metrics." />
          ) : (
            <LoadingError
              loading={loading}
              empty={!metrics}
              emptyText="No usage metrics are available."
            />
          )}
          {metrics ? (
            <div className="metric-grid">
              <MetricCard label="Total requests" value={metrics.total_requests} />
              <MetricCard label="Allowed" value={allowed} />
              <MetricCard label="Rejected" value={rejected} />
              <MetricCard label="Remaining quota" value={metrics.remaining} detail={`of ${metrics.requests_limit}`} />
              <MetricCard label="Reset in" value={`${metrics.time_until_reset}s`} />
              <MetricCard label="Current tier" value={metrics.tier} />
            </div>
          ) : null}
        </section>

        <section id="keys">
          <div className="section-heading">
            <h2>API key management</h2>
          </div>
          {newKey ? (
            <div className="raw-key">
              <strong>New raw key - shown once:</strong>
              <code>{newKey}</code>
              <button className="button secondary" onClick={() => setNewKey('')}>Clear</button>
            </div>
          ) : null}
          <form className="inline-form" onSubmit={createKey}>
            <input name="owner" required placeholder="Owner ID" />
            <input name="label" placeholder="Label" />
            <select name="tier" defaultValue="free">
              <option value="free">Free</option>
              <option value="pro">Pro</option>
              <option value="enterprise">Enterprise</option>
            </select>
            <button className="button primary" type="submit">Create key</button>
          </form>
          {!submittedKey ? (
            <LoadingError empty emptyText="Connect with an API key to list keys." />
          ) : (
            <LoadingError
              loading={loading}
              empty={keys.length === 0}
              emptyText="No API keys found."
            />
          )}
          {keys.length ? (
            <div className="table-wrap">
              <table>
                <thead><tr><th>ID</th><th>Label</th><th>Tier</th><th>Status</th><th>Expires</th><th>Actions</th></tr></thead>
                <tbody>
                  {keys.map((key) => (
                    <tr key={key.id}>
                      <td>{key.id}</td>
                      <td>{key.label ?? '-'}</td>
                      <td>{key.tier}</td>
                      <td>{key.is_active ? 'Active' : 'Revoked'}</td>
                      <td>{key.expires_at ? new Date(key.expires_at).toLocaleString() : 'Never'}</td>
                      <td className="actions">
                        <button className="button danger" disabled={!key.is_active} onClick={() => revokeKey(key.id)}>Revoke</button>
                        <button className="button secondary" disabled={!key.is_active} onClick={() => rotateKey(key.id)}>Rotate</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </section>

        <section id="subscription">
          <h2>Subscription</h2>
          {subscription ? (
            <div className="subscription-grid">
              <MetricCard label="Tier" value={subscription.tier} />
              <MetricCard label="Limit" value={`${subscription.requests_limit} / ${subscription.window_seconds}s`} />
              <MetricCard label="Used" value={subscription.requests_made} />
              <MetricCard label="Reset" value={`${subscription.time_until_reset}s`} />
            </div>
          ) : (
            <LoadingError empty emptyText="Configure an API key to view subscription details." />
          )}
        </section>

        <section id="analytics">
          <h2>Analytics</h2>
          <div className="analytics-grid">
            <article className="panel">
              <h3>Allowed and rejected</h3>
              {metrics ? (
                <ResponsiveContainer width="100%" height={260}>
                  <BarChart data={[{ name: 'Requests', allowed, rejected }]}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="name" />
                    <YAxis />
                    <Tooltip />
                    <Bar dataKey="allowed" fill="#10b981" />
                    <Bar dataKey="rejected" fill="#ef4444" />
                  </BarChart>
                </ResponsiveContainer>
              ) : <LoadingError empty emptyText="No metrics available." />}
            </article>
            <article className="panel">
              <h3>Measured load-test latency</h3>
              <p className="panel-stat">{avgLatency}{avgLatency === 'N/A' ? '' : ' ms average'}</p>
              {loadResults.length ? (
                <ResponsiveContainer width="100%" height={260}>
                  <LineChart data={loadResults}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="request" />
                    <YAxis />
                    <Tooltip />
                    <Line type="monotone" dataKey="latency" stroke="#3b82f6" />
                  </LineChart>
                </ResponsiveContainer>
              ) : <p className="muted">Run the test to collect actual browser-measured latency.</p>}
              <button className="button primary" disabled={!submittedKey || testing} onClick={runLoadTest}>
                {testing ? 'Running...' : 'Run 105-request test'}
              </button>
            </article>
          </div>
          <article className="panel">
            <h3>Violation history</h3>
            {violations.length ? (
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Time</th><th>Endpoint</th><th>Tier</th><th>Count</th><th>Exceeded</th></tr></thead>
                  <tbody>
                    {violations.map((violation) => (
                      <tr key={violation.id}>
                        <td>{new Date(violation.timestamp).toLocaleString()}</td>
                        <td>{violation.endpoint}</td>
                        <td>{violation.tier}</td>
                        <td>{violation.request_count}</td>
                        <td>{violation.limit_exceeded}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <LoadingError empty emptyText="No violations recorded." />}
          </article>
        </section>

        <section id="administration">
          <h2>Administration</h2>
          <div className="tier-grid">
            {tiers.map((tier) => (
              <article className="tier-card" key={tier.tier_name}>
                <h3>{tier.tier_name}</h3>
                <p>{tier.requests_limit} requests / {tier.window_seconds}s</p>
                <p className="muted">{tier.description ?? 'No description'}</p>
                <button className="button secondary" onClick={() => updateTier(tier)}>Configure</button>
              </article>
            ))}
          </div>
        </section>

        <section id="health">
          <h2>System health</h2>
          {health ? (
            <div className="health-grid">
              <MetricCard label="Backend" value={health.backend} />
              <MetricCard label="Redis" value={health.redis} />
              <MetricCard label="PostgreSQL" value={health.database} />
            </div>
          ) : <LoadingError loading={!health} />}
        </section>
      </main>
    </div>
  );
}
