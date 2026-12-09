import type { HealthStatus } from "../types/health";

interface HealthStatusCardProps {
  apiBaseUrl: string;
  health: HealthStatus | null;
  loading: boolean;
  error: string | null;
  lastCheckedAt: string | null;
  onRefresh: () => void;
}

export function HealthStatusCard({
  apiBaseUrl,
  health,
  loading,
  error,
  lastCheckedAt,
  onRefresh,
}: HealthStatusCardProps) {
  const isHealthy = health?.status === "ok" && health.database === "connected";

  return (
    <section className="rounded-2xl border border-slate-800 bg-slate-900/80 p-6 shadow-xl">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
            Backend Connectivity
          </p>
          <h2 className="mt-1 text-xl font-semibold text-slate-100">
            FastAPI &amp; PostgreSQL Health Status
          </h2>
          <p className="mt-1 text-sm text-slate-400">
            Endpoint: <code className="text-slate-200">{apiBaseUrl}/api/v1/health</code>
          </p>
        </div>

        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          className="rounded-lg border border-indigo-500/40 bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {loading ? "Checking..." : "Check Health"}
        </button>
      </div>

      <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
          <span className="text-xs text-slate-400">API Status</span>
          <div className="mt-2 flex items-center gap-2">
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                loading
                  ? "bg-amber-400"
                  : isHealthy
                    ? "bg-emerald-400"
                    : "bg-rose-500"
              }`}
            />
            <span className="text-sm font-semibold text-slate-100">
              {loading ? "Checking" : health ? health.status.toUpperCase() : "UNREACHABLE"}
            </span>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
          <span className="text-xs text-slate-400">Database</span>
          <p className="mt-2 text-sm font-semibold text-slate-100">
            {health ? health.database.toUpperCase() : "UNKNOWN"}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
          <span className="text-xs text-slate-400">Service Version</span>
          <p className="mt-2 text-sm font-semibold text-slate-100">
            {health?.version ?? "—"}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
          <span className="text-xs text-slate-400">Environment</span>
          <p className="mt-2 text-sm font-semibold text-slate-100">
            {health?.environment ?? "—"}
          </p>
        </div>
      </div>

      {error && (
        <div className="mt-4 rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {lastCheckedAt && (
        <p className="mt-4 text-xs text-slate-500">Last checked: {lastCheckedAt}</p>
      )}
    </section>
  );
}
