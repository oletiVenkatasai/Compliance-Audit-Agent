import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Brain, Database, Play } from 'lucide-react';
import { extractApiError, gapsApi } from '../api/client';
import ConfirmDialog from '../components/ConfirmDialog';
import { EmptyState, ErrorState, LoadingState } from '../components/StatePanels';
import StatusBadge from '../components/StatusBadge';
import { useToast } from '../context/ToastContext';

const GAP_TYPES = [
  'UNMAPPED_REQUIREMENT',
  'STALE_CONTROL_TEST',
  'OVERDUE_REMEDIATION',
  'RECURRING_FINDING',
  'POLICY_DRIFT',
];
const RISK_LEVELS = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'];
const GAP_STATUSES = ['OPEN', 'ACKNOWLEDGED', 'RESOLVED', 'DISMISSED'];

export default function GapsPage() {
  const { notify } = useToast();
  const [gaps, setGaps] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [typeFilter, setTypeFilter] = useState('');
  const [riskFilter, setRiskFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [enrichHindsight, setEnrichHindsight] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [lastScan, setLastScan] = useState(null);

  const [noteById, setNoteById] = useState({});
  const [pendingAction, setPendingAction] = useState(null);
  const [updatingStatus, setUpdatingStatus] = useState(false);

  const loadGaps = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = await gapsApi.listGaps();
      setGaps(data);
    } catch (err) {
      setError(extractApiError(err, 'Failed to load compliance gaps.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadGaps();
  }, [loadGaps]);

  const handleScan = async () => {
    setScanning(true);
    try {
      const summary = await gapsApi.scanGaps({
        enrich_with_hindsight: enrichHindsight,
      });
      setLastScan(summary);
      await loadGaps();
      notify({
        type: 'success',
        title: 'Gap scan complete',
        message: `Created ${summary.created}, updated ${summary.updated}, reopened ${summary.reopened}, preserved closed ${summary.preserved_closed}.`,
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Gap scan failed',
        message: extractApiError(err),
      });
    } finally {
      setScanning(false);
    }
  };

  const applyStatusUpdate = async (gap, newStatus) => {
    setUpdatingStatus(true);
    try {
      const updated = await gapsApi.updateGapStatus(gap.id, {
        status: newStatus,
        status_note: (noteById[gap.id] || '').trim() || null,
      });
      setGaps((prev) => prev.map((g) => (g.id === updated.id ? updated : g)));
      notify({
        type: 'success',
        title: 'Gap status updated',
        message: `Gap #${updated.id} is now ${updated.status}.`,
      });
      setPendingAction(null);
    } catch (err) {
      notify({
        type: 'error',
        title: 'Status update failed',
        message: extractApiError(err),
      });
    } finally {
      setUpdatingStatus(false);
    }
  };

  const requestStatusChange = (gap, newStatus) => {
    if (newStatus === 'RESOLVED' || newStatus === 'DISMISSED') {
      setPendingAction({ gap, newStatus });
    } else {
      applyStatusUpdate(gap, newStatus);
    }
  };

  const categoryCounts = useMemo(() => {
    const counts = {};
    GAP_TYPES.forEach((t) => {
      counts[t] = 0;
    });
    gaps.forEach((g) => {
      if (g.status === 'OPEN' || g.status === 'ACKNOWLEDGED') {
        counts[g.gap_type] = (counts[g.gap_type] || 0) + 1;
      }
    });
    return counts;
  }, [gaps]);

  const filteredGaps = useMemo(() => {
    return gaps.filter((g) => {
      if (typeFilter && g.gap_type !== typeFilter) return false;
      if (riskFilter && g.risk_level !== riskFilter) return false;
      if (statusFilter && g.status !== statusFilter) return false;
      return true;
    });
  }, [gaps, typeFilter, riskFilter, statusFilter]);

  if (loading) return <LoadingState label="Loading compliance gaps..." />;
  if (error) return <ErrorState message={error} onRetry={loadGaps} />;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">
            Compliance Gap Management
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Deterministic MySQL gap detection with preserved resolution history and non-authoritative Hindsight enrichment.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <label className="inline-flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
            <input
              type="checkbox"
              checked={enrichHindsight}
              onChange={(e) => setEnrichHindsight(e.target.checked)}
            />
            Enrich with Hindsight context
          </label>
          <button
            type="button"
            onClick={handleScan}
            disabled={scanning}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <Play className="h-4 w-4" />
            {scanning ? 'Scanning MySQL...' : 'Run Gap Scan'}
          </button>
        </div>
      </div>

      {/* 5 Gap Category Cards */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {GAP_TYPES.map((type) => (
          <button
            key={type}
            type="button"
            onClick={() => setTypeFilter(typeFilter === type ? '' : type)}
            className={`rounded-xl border p-4 text-left transition ${
              typeFilter === type
                ? 'border-indigo-500 bg-indigo-50/70 dark:border-indigo-600 dark:bg-indigo-950/30'
                : 'border-slate-200 bg-white hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900'
            }`}
          >
            <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              {type.replace(/_/g, ' ')}
            </p>
            <p className="mt-1.5 text-2xl font-bold">{categoryCounts[type]}</p>
            <p className="text-[11px] text-slate-400">Active (OPEN/ACK)</p>
          </button>
        ))}
      </div>

      {lastScan && (
        <div className="rounded-xl border border-indigo-200 bg-indigo-50/60 px-4 py-3 text-xs text-indigo-900 dark:border-indigo-900 dark:bg-indigo-950/40 dark:text-indigo-200">
          Last scan: {lastScan.scanned_candidates} deterministic candidate(s) &bull;{' '}
          {lastScan.created} created &bull; {lastScan.updated} updated &bull;{' '}
          {lastScan.reopened} safely reopened &bull; {lastScan.preserved_closed} closed/dismissed preserved &bull;{' '}
          {lastScan.total_open} active total
        </div>
      )}

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Gap Types</option>
          {GAP_TYPES.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </select>
        <select
          value={riskFilter}
          onChange={(e) => setRiskFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Risk Levels</option>
          {RISK_LEVELS.map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Statuses (Incl. History)</option>
          {GAP_STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
        <span className="ml-auto text-xs text-slate-500">
          Showing {filteredGaps.length} of {gaps.length} record(s)
        </span>
      </div>

      {/* Gaps List */}
      {filteredGaps.length === 0 ? (
        <EmptyState
          title="No compliance gaps match the selected filters"
          description="Run a deterministic gap scan or adjust filters to view gap history."
        />
      ) : (
        <div className="space-y-4">
          {filteredGaps.map((gap) => (
            <div
              key={gap.id}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <AlertTriangle className="h-4 w-4 text-amber-500" />
                    <span className="font-mono text-xs font-semibold text-slate-500">
                      {gap.gap_key}
                    </span>
                    <StatusBadge value={gap.gap_type} />
                    <StatusBadge value={gap.risk_level} />
                    <StatusBadge value={gap.status} />
                  </div>
                  <h2 className="mt-2 text-base font-semibold">
                    {gap.gap_title}
                  </h2>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {gap.status === 'OPEN' && (
                    <button
                      type="button"
                      onClick={() => requestStatusChange(gap, 'ACKNOWLEDGED')}
                      className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-800 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200"
                    >
                      Acknowledge
                    </button>
                  )}
                  {(gap.status === 'OPEN' || gap.status === 'ACKNOWLEDGED') && (
                    <>
                      <button
                        type="button"
                        onClick={() => requestStatusChange(gap, 'RESOLVED')}
                        className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
                      >
                        Resolve
                      </button>
                      <button
                        type="button"
                        onClick={() => requestStatusChange(gap, 'DISMISSED')}
                        className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
                      >
                        Dismiss
                      </button>
                    </>
                  )}
                </div>
              </div>

              <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
                {gap.description}
              </p>

              {/* Authoritative MySQL Evidence */}
              <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50/50 p-3 text-xs dark:border-emerald-900 dark:bg-emerald-950/20">
                <div className="flex items-center gap-1.5 font-semibold text-emerald-800 dark:text-emerald-300">
                  <Database className="h-3.5 w-3.5" />
                  Authoritative MySQL Evidence
                </div>
                <p className="mt-1 text-slate-700 dark:text-slate-300">
                  {gap.evidence_summary}
                </p>
                <p className="mt-1 font-mono text-[11px] text-slate-500">
                  Fingerprint: {gap.evidence_fingerprint.slice(0, 16)}...
                </p>
              </div>

              {/* Contextual Hindsight Memory */}
              {gap.hindsight_context && (
                <div className="mt-2.5 rounded-lg border border-amber-200 bg-amber-50/60 p-3 text-xs dark:border-amber-900 dark:bg-amber-950/20">
                  <div className="flex items-center gap-1.5 font-semibold text-amber-800 dark:text-amber-300">
                    <Brain className="h-3.5 w-3.5" />
                    Contextual Hindsight Memory (Non-Authoritative)
                  </div>
                  <p className="mt-1 text-slate-700 dark:text-slate-300">
                    {gap.hindsight_context}
                  </p>
                </div>
              )}

              {(gap.status === 'OPEN' || gap.status === 'ACKNOWLEDGED') && (
                <div className="mt-3">
                  <input
                    type="text"
                    placeholder="Optional status note before acknowledging, resolving, or dismissing..."
                    value={noteById[gap.id] || ''}
                    onChange={(e) =>
                      setNoteById({ ...noteById, [gap.id]: e.target.value })
                    }
                    className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
              )}

              {/* Gap History Metadata */}
              <div className="mt-3 flex flex-wrap gap-4 text-xs text-slate-400">
                <span>Detected: {new Date(gap.detected_at).toLocaleString()}</span>
                <span>Last seen: {new Date(gap.last_seen_at).toLocaleString()}</span>
                {gap.resolved_at && (
                  <span className="text-emerald-600 dark:text-emerald-400">
                    Resolved: {new Date(gap.resolved_at).toLocaleString()}
                  </span>
                )}
                {gap.dismissed_at && (
                  <span>
                    Dismissed: {new Date(gap.dismissed_at).toLocaleString()}
                  </span>
                )}
                {gap.status_note && <span>Note: {gap.status_note}</span>}
              </div>
            </div>
          ))}
        </div>
      )}

      <ConfirmDialog
        open={Boolean(pendingAction)}
        title={`Mark Gap #${pendingAction?.gap.id} as ${pendingAction?.newStatus}?`}
        message={`This preserves the ${pendingAction?.newStatus} record in MySQL gap history. Future scans will not reopen it unless underlying MySQL evidence changes.`}
        confirmLabel={`Mark ${pendingAction?.newStatus}`}
        variant={pendingAction?.newStatus === 'DISMISSED' ? 'danger' : 'primary'}
        busy={updatingStatus}
        onConfirm={() =>
          applyStatusUpdate(pendingAction.gap, pendingAction.newStatus)
        }
        onCancel={() => setPendingAction(null)}
      />
    </div>
  );
}
