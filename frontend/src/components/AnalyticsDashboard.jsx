import { useState, useEffect } from 'react';
import { X, BarChart3, MessageSquare, BookOpen, Clock, Globe, Loader2 } from 'lucide-react';
import { useAuth } from '../context/AuthContext';

const API = import.meta.env.VITE_API_URL || 'http://localhost:8000';

/**
 * AnalyticsDashboard — DHRUVA AI RAG, ASR, and Latency statistics panel.
 */
export default function AnalyticsDashboard({ onClose }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const { token } = useAuth();

  useEffect(() => {
    const fetchAnalytics = async () => {
      try {
        const res = await fetch(`${API}/api/v1/analytics/summary`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (res.ok) setData(await res.json());
      } catch { /* silent */ }
      finally { setLoading(false); }
    };
    fetchAnalytics();
  }, [token]);

  if (loading) {
    return (
      <div className="flex flex-col h-full items-center justify-center gap-3 text-textMuted">
        <Loader2 className="w-6 h-6 animate-spin text-primary" />
        <span className="text-sm">Loading analytics...</span>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="flex flex-col h-full items-center justify-center gap-2 text-textMuted">
        <BarChart3 className="w-8 h-8 opacity-40" />
        <span className="text-sm">Unable to load analytics</span>
      </div>
    );
  }

  const languages = Object.entries(data.language_distribution || {});
  const totalLangs = languages.reduce((acc, [, count]) => acc + count, 0);

  return (
    <div className="flex flex-col h-full bg-background overflow-y-auto">
      <div className="sticky top-0 z-10 bg-surface/90 backdrop-blur-xl border-b border-borderMuted px-5 py-4 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <BarChart3 className="w-5 h-5 text-primary" />
          <h2 className="font-semibold text-textMain">DHRUVA AI Analytics</h2>
        </div>
        {onClose && (
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-white/10 text-textMuted hover:text-textMain">
            <X className="w-4 h-4" />
          </button>
        )}
      </div>

      <div className="p-5 space-y-5">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div className="p-4 rounded-xl bg-surface border border-borderMuted">
            <div className="flex items-center gap-2 text-xs text-textMuted mb-1">
              <MessageSquare className="w-3.5 h-3.5" /> Queries
            </div>
            <div className="text-2xl font-bold text-textMain">{data.total_queries}</div>
            <div className="text-xs text-textMuted mt-1">
              {data.text_queries} text · {data.audio_queries} audio
            </div>
          </div>

          <div className="p-4 rounded-xl bg-surface border border-borderMuted">
            <div className="flex items-center gap-2 text-xs text-textMuted mb-1">
              <Clock className="w-3.5 h-3.5" /> Avg Latency
            </div>
            <div className="text-2xl font-bold text-textMain">{data.avg_latency_ms} ms</div>
            <div className="text-xs text-textMuted mt-1">
              Cache hit: {Math.round((data.cache_hit_rate || 0) * 100)}%
            </div>
          </div>

          <div className="p-4 rounded-xl bg-surface border border-borderMuted">
            <div className="flex items-center gap-2 text-xs text-textMuted mb-1">
              <BookOpen className="w-3.5 h-3.5" /> Avg Citations
            </div>
            <div className="text-2xl font-bold text-textMain">{data.avg_citations_per_query}</div>
            <div className="text-xs text-textMuted mt-1">Hybrid RAG chunks</div>
          </div>

          <div className="p-4 rounded-xl bg-surface border border-borderMuted">
            <div className="flex items-center gap-2 text-xs text-textMuted mb-1">
              <Globe className="w-3.5 h-3.5" /> Sessions
            </div>
            <div className="text-2xl font-bold text-textMain">{data.total_sessions}</div>
            <div className="text-xs text-textMuted mt-1">{data.total_messages} messages</div>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-surface border border-borderMuted">
          <h3 className="text-sm font-medium text-textMain mb-3">Detected Languages</h3>
          {languages.length === 0 ? (
            <p className="text-xs text-textMuted">No queries recorded yet.</p>
          ) : (
            <div className="space-y-2.5">
              {languages.map(([lang, count]) => {
                const pct = totalLangs > 0 ? Math.round((count / totalLangs) * 100) : 0;
                return (
                  <div key={lang} className="space-y-1">
                    <div className="flex justify-between text-xs">
                      <span className="uppercase font-medium text-textMain">{lang}</span>
                      <span className="text-textMuted">{count} ({pct}%)</span>
                    </div>
                    <div className="h-2 rounded-full bg-white/5 overflow-hidden">
                      <div className="h-full bg-primary rounded-full" style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
