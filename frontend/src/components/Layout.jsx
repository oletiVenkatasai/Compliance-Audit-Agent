import { useEffect, useState } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  BookOpen,
  CheckSquare,
  FileSearch,
  FileText,
  LayoutDashboard,
  Menu,
  MessageSquare,
  Moon,
  RefreshCw,
  ScrollText,
  ShieldCheck,
  Sun,
  X,
} from 'lucide-react';
import { extractApiError, healthApi, memoryApi } from '../api/client';
import { useTheme } from '../context/ThemeContext';
import { useToast } from '../context/ToastContext';
import StatusBadge from './StatusBadge';

const NAV_ITEMS = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/documents', label: 'Documents', icon: FileText },
  { to: '/regulations', label: 'Regulations', icon: BookOpen },
  { to: '/controls', label: 'Controls & Testing', icon: ShieldCheck },
  { to: '/findings', label: 'Findings & Review', icon: FileSearch },
  { to: '/remediations', label: 'Remediations', icon: CheckSquare },
  { to: '/policies', label: 'Policies', icon: ScrollText },
  { to: '/gaps', label: 'Compliance Gaps', icon: AlertTriangle },
  { to: '/chat', label: 'AI Compliance Chat', icon: MessageSquare },
];

export default function Layout() {
  const { theme, toggleTheme } = useTheme();
  const { notify } = useToast();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [health, setHealth] = useState(null);
  const [systemModalOpen, setSystemModalOpen] = useState(false);
  const [memoryLogs, setMemoryLogs] = useState([]);
  const [loadingSystem, setLoadingSystem] = useState(false);

  const loadHealth = async (live = false) => {
    try {
      const data = await healthApi.getHealth(live);
      setHealth(data);
    } catch {
      setHealth(null);
    }
  };

  useEffect(() => {
    loadHealth(false);
  }, []);

  const openSystemDrawer = async () => {
    setSystemModalOpen(true);
    setLoadingSystem(true);
    try {
      const [hData, logs] = await Promise.all([
        healthApi.getHealth(true),
        memoryApi.listMemoryLogs(),
      ]);
      setHealth(hData);
      setMemoryLogs(logs);
    } catch (err) {
      notify({
        type: 'error',
        title: 'System check failed',
        message: extractApiError(err),
      });
    } finally {
      setLoadingSystem(false);
    }
  };

  const handleRetrySync = async () => {
    setLoadingSystem(true);
    try {
      const result = await memoryApi.retryPending();
      const logs = await memoryApi.listMemoryLogs();
      setMemoryLogs(logs);
      notify({
        type: 'success',
        title: 'Memory sync reconciliation complete',
        message: `Processed ${result.processed}: ${result.synced} synced, ${result.reconciled} reconciled, ${result.failed} failed.`,
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Retry failed',
        message: extractApiError(err),
      });
    } finally {
      setLoadingSystem(false);
    }
  };

  const mysqlConnected = health?.mysql?.status === 'connected';

  const SidebarContent = () => (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2.5 border-b border-slate-200 px-5 py-4 dark:border-slate-800">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-white">
          <ShieldCheck className="h-5 w-5" />
        </div>
        <div className="min-w-0">
          <p className="truncate text-sm font-bold text-slate-900 dark:text-white">
            Compliance Agent
          </p>
          <p className="truncate text-xs text-slate-500 dark:text-slate-400">
            Pre-Audit Readiness
          </p>
        </div>
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
        {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            onClick={() => setSidebarOpen(false)}
            className={({ isActive }) =>
              `flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${
                isActive
                  ? 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300'
                  : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800/70 dark:hover:text-white'
              }`
            }
          >
            <Icon className="h-4 w-4 shrink-0" />
            <span className="truncate">{label}</span>
          </NavLink>
        ))}
      </nav>

      <div className="border-t border-slate-200 p-3 dark:border-slate-800">
        <button
          type="button"
          onClick={openSystemDrawer}
          className="flex w-full items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left text-xs hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-900 dark:hover:bg-slate-800"
        >
          <span className="flex items-center gap-2 font-medium text-slate-700 dark:text-slate-200">
            <Activity className="h-3.5 w-3.5 text-indigo-500" />
            System &amp; Sync
          </span>
          <span
            className={`h-2 w-2 rounded-full ${
              mysqlConnected ? 'bg-emerald-500' : 'bg-rose-500'
            }`}
          />
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 border-r border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900 lg:block">
        <div className="sticky top-0 h-screen">
          <SidebarContent />
        </div>
      </aside>

      {/* Mobile Drawer */}
      {sidebarOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-950/60"
            onClick={() => setSidebarOpen(false)}
          />
          <aside className="relative z-50 w-64 bg-white dark:bg-slate-900">
            <SidebarContent />
          </aside>
        </div>
      )}

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 bg-white/95 px-4 py-3 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95 sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              className="rounded-lg border border-slate-200 p-2 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800 lg:hidden"
              aria-label="Open navigation"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="text-xs text-slate-500 dark:text-slate-400">
              MySQL Source of Truth &bull; Human-in-the-Loop Gate &bull; Hindsight Memory
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={openSystemDrawer}
              className="hidden items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800 sm:inline-flex"
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  mysqlConnected ? 'bg-emerald-500' : 'bg-amber-500'
                }`}
              />
              {mysqlConnected ? 'MySQL Connected' : 'Check Health'}
            </button>
            <button
              type="button"
              onClick={toggleTheme}
              className="rounded-lg border border-slate-200 p-2 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              aria-label="Toggle color theme"
              title={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
            >
              {theme === 'dark' ? (
                <Sun className="h-4 w-4" />
              ) : (
                <Moon className="h-4 w-4" />
              )}
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
          <Outlet />
        </main>
      </div>

      {/* System Health & Memory Sync Modal */}
      {systemModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="flex max-h-[85vh] w-full max-w-2xl flex-col rounded-xl border border-slate-200 bg-white shadow-xl dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4 dark:border-slate-800">
              <div>
                <h2 className="text-base font-semibold">
                  System Health &amp; Hindsight Sync Log
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Live diagnostics from /api/health?live=true and /api/memory/logs
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSystemModalOpen(false)}
                className="rounded p-1 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-5 overflow-y-auto p-6">
              {health && (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  {['mysql', 'groq', 'hindsight'].map((key) => {
                    const svc = health[key];
                    return (
                      <div
                        key={key}
                        className="rounded-lg border border-slate-200 p-3 dark:border-slate-800"
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-semibold uppercase text-slate-500">
                            {key}
                          </span>
                          <StatusBadge
                            value={
                              svc?.status === 'connected' ? 'ACTIVE' : 'FAILED'
                            }
                          />
                        </div>
                        <p className="mt-1.5 text-sm font-medium">
                          {svc?.status || 'unknown'}
                        </p>
                        {svc?.details?.database && (
                          <p className="text-xs text-slate-500">
                            {svc.details.database} ({svc.details.table_count} tables)
                          </p>
                        )}
                        {svc?.details?.model && (
                          <p className="truncate text-xs text-slate-500">
                            {svc.details.model}
                          </p>
                        )}
                        {svc?.details?.bank_id && (
                          <p className="truncate text-xs text-slate-500">
                            bank: {svc.details.bank_id}
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              <div>
                <div className="mb-2 flex items-center justify-between">
                  <h3 className="text-sm font-semibold">
                    Hindsight Memory Outbox ({memoryLogs.length})
                  </h3>
                  <button
                    type="button"
                    onClick={handleRetrySync}
                    disabled={loadingSystem}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${loadingSystem ? 'animate-spin' : ''}`}
                    />
                    Retry Pending / Reconcile
                  </button>
                </div>

                {memoryLogs.length === 0 ? (
                  <p className="rounded-lg border border-dashed border-slate-300 p-4 text-center text-xs text-slate-500 dark:border-slate-700">
                    No Hindsight memory logs recorded yet.
                  </p>
                ) : (
                  <div className="max-h-60 space-y-2 overflow-y-auto">
                    {memoryLogs.slice(0, 20).map((entry) => (
                      <div
                        key={entry.id}
                        className="rounded-lg border border-slate-200 p-3 text-xs dark:border-slate-800"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-mono font-medium">
                            {entry.event_key}
                          </span>
                          <StatusBadge value={entry.sync_status} />
                        </div>
                        <p className="mt-1 line-clamp-2 text-slate-600 dark:text-slate-300">
                          {entry.event_summary}
                        </p>
                        {entry.last_error && (
                          <p className="mt-1 text-rose-600 dark:text-rose-400">
                            {entry.last_error}
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
