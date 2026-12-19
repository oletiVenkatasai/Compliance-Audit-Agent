import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  BookOpen,
  Clock,
  FileSearch,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  auditsApi,
  controlsApi,
  extractApiError,
  gapsApi,
  memoryApi,
  regulationsApi,
  remediationsApi,
} from '../api/client';
import { EmptyState, ErrorState, LoadingState } from '../components/StatePanels';
import StatusBadge from '../components/StatusBadge';

const TEST_COLORS = {
  PASS: '#10b981',
  FAIL: '#f43f5e',
  PARTIAL: '#f59e0b',
  NOT_TESTED: '#64748b',
};

export default function DashboardPage() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [stats, setStats] = useState({
    requirementsCount: 0,
    activeControlsCount: 0,
    totalControlsCount: 0,
    findingsCount: 0,
    reportsCount: 0,
    pendingReviewsCount: 0,
    openGapsCount: 0,
    overdueRemediationsCount: 0,
  });
  const [gapChartData, setGapChartData] = useState([]);
  const [testChartData, setTestChartData] = useState([]);
  const [recentActivity, setRecentActivity] = useState([]);

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [frameworks, controls, reports, reviewQueue, gaps, remediations, memoryLogs] =
        await Promise.all([
          regulationsApi.listFrameworks(),
          controlsApi.listControls(),
          auditsApi.listAuditReports(),
          auditsApi.listReviewQueue(),
          gapsApi.listGaps(),
          remediationsApi.listRemediations(),
          memoryApi.listMemoryLogs(),
        ]);

      const reqLists = await Promise.all(
        frameworks.map((fw) => regulationsApi.listRequirements(fw.id))
      );
      const allRequirements = reqLists.flat();

      const testLists = await Promise.all(
        controls.map((ctrl) => controlsApi.listControlTests(ctrl.id))
      );
      const allTests = testLists.flat();

      // Only query extractFindings on reports already in EXTRACTED status (idempotent read-only lookup)
      const extractedReports = reports.filter(
        (rep) => rep.processing_status === 'EXTRACTED'
      );
      const extractedFindingsLists = await Promise.all(
        extractedReports.map((rep) =>
          auditsApi.extractFindings(rep.id).catch(() => [])
        )
      );
      const findingsById = new Map();
      [...reviewQueue, ...extractedFindingsLists.flat()].forEach((f) => {
        findingsById.set(f.id, f);
      });
      const allKnownFindings = Array.from(findingsById.values());

      const todayIso = new Date().toISOString().slice(0, 10);
      const overdueRemediations = remediations.filter(
        (t) =>
          t.status !== 'COMPLETED' &&
          t.status !== 'VERIFIED' &&
          t.due_date &&
          t.due_date < todayIso
      );

      const openGaps = gaps.filter(
        (g) => g.status === 'OPEN' || g.status === 'ACKNOWLEDGED'
      );

      setStats({
        requirementsCount: allRequirements.length,
        activeControlsCount: controls.filter((c) => c.status === 'ACTIVE').length,
        totalControlsCount: controls.length,
        findingsCount: allKnownFindings.length,
        reportsCount: reports.length,
        pendingReviewsCount: reviewQueue.length,
        openGapsCount: openGaps.length,
        overdueRemediationsCount: overdueRemediations.length,
      });

      // Gap distribution by type
      const gapByType = {};
      openGaps.forEach((gap) => {
        gapByType[gap.gap_type] = (gapByType[gap.gap_type] || 0) + 1;
      });
      setGapChartData(
        Object.entries(gapByType).map(([type, count]) => ({
          name: type.replace(/_/g, ' '),
          count,
        }))
      );

      // Control test summary (latest result per control or NOT_TESTED)
      const testCounts = { PASS: 0, FAIL: 0, PARTIAL: 0, NOT_TESTED: 0 };
      controls.forEach((ctrl, idx) => {
        const tests = testLists[idx] || [];
        if (tests.length === 0) {
          testCounts.NOT_TESTED += 1;
        } else {
          const latest = tests[0];
          testCounts[latest.result] = (testCounts[latest.result] || 0) + 1;
        }
      });
      setTestChartData(
        Object.entries(testCounts)
          .filter(([, value]) => value > 0)
          .map(([name, value]) => ({ name, value }))
      );

      // Recent compliance activity from real MySQL endpoints
      const activity = [
        ...reports.map((r) => ({
          id: `rep-${r.id}`,
          type: 'Audit Report',
          title: r.title,
          status: r.processing_status,
          timestamp: r.created_at,
          to: '/findings',
        })),
        ...remediations.map((t) => ({
          id: `rem-${t.id}`,
          type: 'Remediation',
          title: t.title,
          status: t.status,
          timestamp: t.updated_at,
          to: '/remediations',
        })),
        ...gaps.map((g) => ({
          id: `gap-${g.id}`,
          type: 'Compliance Gap',
          title: g.gap_title,
          status: g.status,
          timestamp: g.last_seen_at || g.detected_at,
          to: '/gaps',
        })),
        ...allTests.map((t) => ({
          id: `test-${t.id}`,
          type: 'Control Test',
          title: `Control #${t.control_id} tested by ${t.tested_by}`,
          status: t.result,
          timestamp: t.created_at,
          to: '/controls',
        })),
        ...memoryLogs.map((m) => ({
          id: `mem-${m.id}`,
          type: 'Hindsight Sync',
          title: m.event_key,
          status: m.sync_status,
          timestamp: m.created_at,
          to: '/',
        })),
      ]
        .sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp))
        .slice(0, 10);

      setRecentActivity(activity);
    } catch (err) {
      setError(extractApiError(err, 'Failed to load dashboard metrics.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  if (loading) {
    return <LoadingState label="Loading compliance dashboard..." />;
  }

  if (error) {
    return <ErrorState message={error} onRetry={loadDashboard} />;
  }

  const cards = [
    {
      label: 'Regulatory Requirements',
      value: stats.requirementsCount,
      icon: BookOpen,
      to: '/regulations',
      tone: 'text-indigo-600 dark:text-indigo-400',
    },
    {
      label: 'Active Controls',
      value: stats.activeControlsCount,
      sub: `${stats.totalControlsCount} total controls`,
      icon: ShieldCheck,
      to: '/controls',
      tone: 'text-emerald-600 dark:text-emerald-400',
    },
    {
      label: 'Audit Findings',
      value: stats.findingsCount,
      sub: `${stats.reportsCount} audit report(s)`,
      icon: FileSearch,
      to: '/findings',
      tone: 'text-sky-600 dark:text-sky-400',
    },
    {
      label: 'Pending Human Reviews',
      value: stats.pendingReviewsCount,
      icon: Clock,
      to: '/findings',
      tone: 'text-amber-600 dark:text-amber-400',
    },
    {
      label: 'Open Compliance Gaps',
      value: stats.openGapsCount,
      icon: AlertTriangle,
      to: '/gaps',
      tone: 'text-rose-600 dark:text-rose-400',
    },
    {
      label: 'Overdue Remediations',
      value: stats.overdueRemediationsCount,
      icon: Clock,
      to: '/remediations',
      tone: 'text-orange-600 dark:text-orange-400',
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">
            Compliance Overview
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Live metrics grounded in authoritative MySQL compliance records.
          </p>
        </div>
        <button
          type="button"
          onClick={loadDashboard}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {cards.map((card) => {
          const Icon = card.icon;
          return (
            <Link
              key={card.label}
              to={card.to}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-indigo-300 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-indigo-700"
            >
              <div className="flex items-center justify-between">
                <p className="text-sm font-medium text-slate-500 dark:text-slate-400">
                  {card.label}
                </p>
                <Icon className={`h-5 w-5 ${card.tone}`} />
              </div>
              <p className="mt-2 text-3xl font-bold">{card.value}</p>
              {card.sub && (
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {card.sub}
                </p>
              )}
            </Link>
          );
        })}
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-base font-semibold">Open Gap Distribution</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Active OPEN and ACKNOWLEDGED compliance gaps by category
          </p>
          <div className="mt-4 h-64">
            {gapChartData.length === 0 ? (
              <EmptyState
                title="No open compliance gaps"
                description="Run a deterministic gap scan in Compliance Gaps to detect risks."
              />
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={gapChartData} margin={{ top: 10, right: 16, left: -10, bottom: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.2} />
                  <XAxis
                    dataKey="name"
                    tick={{ fontSize: 11 }}
                    interval={0}
                    angle={-12}
                    textAnchor="end"
                  />
                  <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Bar dataKey="count" fill="#6366f1" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-base font-semibold">Control Testing Summary</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Latest recorded test outcome across all controls
          </p>
          <div className="mt-4 h-64">
            {testChartData.length === 0 ? (
              <EmptyState
                title="No controls registered"
                description="Create controls and record control tests to view testing coverage."
              />
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={testChartData}
                    dataKey="value"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    innerRadius={52}
                    outerRadius={88}
                    paddingAngle={3}
                    label={({ name, value }) => `${name}: ${value}`}
                  >
                    {testChartData.map((entry) => (
                      <Cell
                        key={entry.name}
                        fill={TEST_COLORS[entry.name] || '#6366f1'}
                      />
                    ))}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>
      </div>

      {/* Recent Compliance Activity */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <h2 className="text-base font-semibold">Recent Compliance Activity</h2>
        <p className="mb-4 text-xs text-slate-500 dark:text-slate-400">
          Latest audit reports, control tests, remediations, gaps, and memory sync events
        </p>

        {recentActivity.length === 0 ? (
          <EmptyState
            title="No compliance activity yet"
            description="Upload a PDF, register frameworks/controls, or run a gap scan to begin."
          />
        ) : (
          <div className="divide-y divide-slate-200 dark:divide-slate-800">
            {recentActivity.map((item) => (
              <div
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm"
              >
                <div className="min-w-0">
                  <span className="mr-2 text-xs font-semibold uppercase text-indigo-600 dark:text-indigo-400">
                    {item.type}
                  </span>
                  <Link
                    to={item.to}
                    className="font-medium text-slate-900 hover:underline dark:text-slate-100"
                  >
                    {item.title}
                  </Link>
                </div>
                <div className="flex items-center gap-3">
                  <StatusBadge value={item.status} />
                  <span className="text-xs text-slate-500 dark:text-slate-400">
                    {item.timestamp
                      ? new Date(item.timestamp).toLocaleString()
                      : ''}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
