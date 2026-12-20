import { useState } from 'react';
import { Shield, RefreshCw, AlertCircle, CheckCircle2, Database, LogOut } from 'lucide-react';

const API_BASE = import.meta.env.VITE_API_URL || 'http://localhost:8001';

export default function AdminDashboardPage() {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [token, setToken] = useState(null);
  const [role, setRole] = useState('');
  const [coverage, setCoverage] = useState(null);
  const [metrics, setMetrics] = useState(null);
  const [conflicts, setConflicts] = useState([]);
  const [audit, setAudit] = useState([]);
  const [scopeVersion, setScopeVersion] = useState('au-bank-in-proposed-v1');
  const [statusMsg, setStatusMsg] = useState('');

  const loadDashboard = async (tok) => {
    const headers = { Authorization: `Bearer ${tok}` };
    const [covRes, metRes, confRes, audRes] = await Promise.all([
      fetch(`${API_BASE}/api/v1/admin/coverage`, { headers }),
      fetch(`${API_BASE}/api/v1/admin/metrics`, { headers }),
      fetch(`${API_BASE}/api/v1/admin/conflicts`, { headers }),
      fetch(`${API_BASE}/api/v1/admin/audit`, { headers }),
    ]);
    if (covRes.ok) setCoverage(await covRes.json());
    if (metRes.ok) setMetrics(await metRes.json());
    if (confRes.ok) setConflicts(await confRes.json());
    if (audRes.ok) setAudit(await audRes.json());
  };

  const handleLogin = async (e) => {
    e.preventDefault();
    setStatusMsg('');
    try {
      const res = await fetch(`${API_BASE}/api/v1/admin/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
      });
      if (!res.ok) {
        setStatusMsg(`Admin login failed (${res.status}). Check credentials or bootstrap status.`);
        return;
      }
      const data = await res.json();
      setToken(data.token);
      setRole(data.role);
      setPassword('');
      await loadDashboard(data.token);
    } catch {
      setStatusMsg('Unable to reach backend API (check CORS_ORIGINS and VITE_API_URL).');
    }
  };

  const handleLogout = async () => {
    if (token) {
      await fetch(`${API_BASE}/api/v1/admin/logout`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      }).catch(() => {});
    }
    setToken(null);
    setRole('');
    setCoverage(null);
    setMetrics(null);
  };

  const handleRefresh = async () => {
    setStatusMsg('');
    const res = await fetch(`${API_BASE}/api/v1/admin/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify({ scope_version: scopeVersion }),
    });
    const data = await res.json().catch(() => ({}));
    setStatusMsg(res.ok ? `Refresh queued: ${data.job_id}` : (data.detail || 'Refresh failed'));
    await loadDashboard(token);
  };

  if (!token) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-4">
        <form onSubmit={handleLogin} className="w-full max-w-sm bg-slate-900 border border-slate-800 rounded-2xl p-6 space-y-4">
          <div className="flex items-center gap-2">
            <Shield className="w-5 h-5 text-indigo-400" />
            <h1 className="text-base font-semibold">DHRUVA AI Admin Console</h1>
          </div>
          <input
            type="text"
            placeholder="Admin username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-sm"
            required
          />
          <input
            type="password"
            placeholder="Password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-sm"
            required
          />
          {statusMsg && <p className="text-xs text-red-400">{statusMsg}</p>}
          <button type="submit" className="w-full py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-sm font-medium">
            Sign In
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 p-6 max-w-5xl mx-auto space-y-6">
      <div className="flex items-center justify-between border-b border-slate-800 pb-4">
        <div className="flex items-center gap-2">
          <Database className="w-5 h-5 text-indigo-400" />
          <h1 className="text-lg font-semibold">DHRUVA AI Control Plane ({role})</h1>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" onClick={() => loadDashboard(token)} className="text-xs px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800">
            Reload
          </button>
          <button type="button" onClick={handleLogout} className="text-xs px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 flex items-center gap-1">
            <LogOut className="w-3.5 h-3.5" /> Logout
          </button>
        </div>
      </div>

      {metrics && metrics.health_alerts?.length > 0 && (
        <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-300">
          Health Alerts: {metrics.health_alerts.join(' · ')}
        </div>
      )}

      {coverage && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <div className="p-4 rounded-xl bg-slate-900 border border-slate-800">
            <div className="text-xs text-slate-400">Inventory URLs</div>
            <div className="text-2xl font-bold mt-1">{coverage.inventory_urls}</div>
            <div className="text-[11px] text-slate-400 mt-1">Failed: {coverage.failed_urls} · Overdue: {coverage.overdue_urls}</div>
          </div>
          <div className="p-4 rounded-xl bg-slate-900 border border-slate-800">
            <div className="text-xs text-slate-400">Document Versions</div>
            <div className="text-2xl font-bold mt-1">{coverage.document_versions}</div>
            <div className="text-[11px] text-slate-400 mt-1">Stale (&gt;24h): {coverage.stale_documents}</div>
          </div>
          <div className="p-4 rounded-xl bg-slate-900 border border-slate-800">
            <div className="text-xs text-slate-400">Open Conflicts</div>
            <div className="text-2xl font-bold mt-1">{coverage.open_conflicts}</div>
            <div className="text-[11px] text-slate-400 mt-1">Last refresh: {coverage.last_successful_full_refresh || 'Never'}</div>
          </div>
          <div className="p-4 rounded-xl bg-slate-900 border border-slate-800">
            <div className="text-xs text-slate-400">Active Release</div>
            <div className="text-sm font-mono mt-2 truncate">{coverage.active_release || 'None'}</div>
          </div>
        </div>
      )}

      <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 flex flex-wrap items-center gap-3">
        <input
          type="text"
          value={scopeVersion}
          onChange={(e) => setScopeVersion(e.target.value)}
          className="flex-1 min-w-[200px] bg-slate-950 border border-slate-700 rounded-lg px-3 py-1.5 text-sm"
        />
        <button type="button" onClick={handleRefresh} className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-sm flex items-center gap-1.5">
          <RefreshCw className="w-4 h-4" /> Trigger Refresh
        </button>
        {statusMsg && <span className="text-xs text-emerald-400">{statusMsg}</span>}
      </div>

      <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 space-y-2">
        <h2 className="text-sm font-semibold">Conflicts ({conflicts.length})</h2>
        {conflicts.length === 0 ? (
          <p className="text-xs text-slate-400 flex items-center gap-1.5"><CheckCircle2 className="w-4 h-4 text-emerald-400" /> No conflicts recorded.</p>
        ) : (
          conflicts.map((c) => (
            <div key={c.id} className="text-xs p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-1">
              <div className="flex justify-between font-medium">
                <span>{c.product_variant} · {c.field_name}</span>
                <span className="text-amber-300 flex items-center gap-1"><AlertCircle className="w-3.5 h-3.5" /> {c.status}</span>
              </div>
              {c.fact_a && <div>A [{c.evidence_id_a}]: {c.fact_a.value} {c.fact_a.unit} {c.fact_a.periodicity}</div>}
              {c.fact_b && <div>B [{c.evidence_id_b}]: {c.fact_b.value} {c.fact_b.unit} {c.fact_b.periodicity}</div>}
            </div>
          ))
        )}
      </div>

      <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 space-y-2">
        <h2 className="text-sm font-semibold">Recent Audit Events ({audit.length})</h2>
        <div className="space-y-1 max-h-48 overflow-y-auto">
          {audit.map((a) => (
            <div key={a.id} className="text-xs text-slate-300 font-mono">
              [{a.created_at}] {a.actor} ({a.role}) &rarr; {a.action} {a.release_id || ''} {a.reason}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
