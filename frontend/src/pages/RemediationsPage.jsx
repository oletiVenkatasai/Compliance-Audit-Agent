import { useCallback, useEffect, useMemo, useState } from 'react';
import { CheckCircle2, Clock, Plus } from 'lucide-react';
import {
  auditsApi,
  documentsApi,
  extractApiError,
  remediationsApi,
} from '../api/client';
import ConfirmDialog from '../components/ConfirmDialog';
import { EmptyState, ErrorState, LoadingState } from '../components/StatePanels';
import StatusBadge from '../components/StatusBadge';
import { useToast } from '../context/ToastContext';

const PROGRESS_STATUSES = ['NOT_STARTED', 'IN_PROGRESS', 'BLOCKED'];

export default function RemediationsPage() {
  const { notify } = useToast();
  const [tasks, setTasks] = useState([]);
  const [knownFindings, setKnownFindings] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [filterTab, setFilterTab] = useState('ALL');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [createForm, setCreateForm] = useState({
    finding_id: '',
    title: '',
    action_plan: '',
    assignee: '',
    due_date: '',
  });
  const [submitting, setSubmitting] = useState(false);

  const [completeModalTask, setCompleteModalTask] = useState(null);
  const [completeForm, setCompleteForm] = useState({
    completed_by: '',
    verification_evidence_doc_id: '',
    verified: false,
    completion_notes: '',
  });
  const [confirmCompleteOpen, setConfirmCompleteOpen] = useState(false);
  const [completing, setCompleting] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [taskList, reports, queue, docList] = await Promise.all([
        remediationsApi.listRemediations(),
        auditsApi.listAuditReports(),
        auditsApi.listReviewQueue(),
        documentsApi.listDocuments(),
      ]);

      const extracted = await Promise.all(
        reports
          .filter((r) => r.processing_status === 'EXTRACTED')
          .map((r) => auditsApi.extractFindings(r.id).catch(() => []))
      );
      const map = new Map();
      [...queue, ...extracted.flat()].forEach((f) => map.set(f.id, f));

      setTasks(taskList);
      setKnownFindings(Array.from(map.values()));
      setDocuments(docList.map((d) => d.document));
    } catch (err) {
      setError(extractApiError(err, 'Failed to load remediation tasks.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const todayIso = new Date().toISOString().slice(0, 10);

  const isOverdue = (task) =>
    task.status !== 'COMPLETED' &&
    task.status !== 'VERIFIED' &&
    Boolean(task.due_date) &&
    task.due_date < todayIso;

  const filteredTasks = useMemo(() => {
    return tasks.filter((t) => {
      if (filterTab === 'OVERDUE') return isOverdue(t);
      if (filterTab === 'COMPLETED') {
        return t.status === 'COMPLETED' || t.status === 'VERIFIED';
      }
      if (filterTab === 'OPEN') {
        return t.status !== 'COMPLETED' && t.status !== 'VERIFIED';
      }
      return true;
    });
  }, [tasks, filterTab, todayIso]);

  const handleCreate = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const created = await remediationsApi.createRemediation({
        finding_id: Number(createForm.finding_id),
        title: createForm.title.trim(),
        action_plan: createForm.action_plan.trim(),
        assignee: createForm.assignee.trim(),
        due_date: createForm.due_date || null,
      });
      setTasks((prev) => [created, ...prev]);
      setCreateForm({
        finding_id: '',
        title: '',
        action_plan: '',
        assignee: '',
        due_date: '',
      });
      notify({
        type: 'success',
        title: 'Remediation task created',
        message: `Task #${created.id} assigned to ${created.assignee}.`,
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Create remediation failed',
        message: extractApiError(err),
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleProgressUpdate = async (taskId, nextStatus) => {
    try {
      const updated = await remediationsApi.updateRemediation(taskId, {
        status: nextStatus,
      });
      setTasks((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
      notify({
        type: 'success',
        title: 'Progress updated',
        message: `Task #${updated.id} is now ${updated.status}.`,
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Status update failed',
        message: extractApiError(err),
      });
    }
  };

  const handleCompleteSubmit = (e) => {
    e.preventDefault();
    if (!completeForm.completed_by.trim()) return;
    setConfirmCompleteOpen(true);
  };

  const executeComplete = async () => {
    if (!completeModalTask) return;
    setCompleting(true);
    try {
      const res = await remediationsApi.completeRemediation(completeModalTask.id, {
        completed_by: completeForm.completed_by.trim(),
        verification_evidence_doc_id: completeForm.verification_evidence_doc_id
          ? Number(completeForm.verification_evidence_doc_id)
          : null,
        verified: completeForm.verified,
        completion_notes: completeForm.completion_notes.trim() || null,
      });
      setTasks((prev) =>
        prev.map((t) => (t.id === res.remediation.id ? res.remediation : t))
      );
      notify({
        type: 'success',
        title: res.already_completed
          ? 'Already completed (idempotent)'
          : 'Remediation completed',
        message: res.already_completed
          ? `Task #${res.remediation.id} was already completed; no duplicate memory retained.`
          : `Task #${res.remediation.id} marked ${res.remediation.status} (Hindsight sync: ${res.memory_sync_status}).`,
      });
      setConfirmCompleteOpen(false);
      setCompleteModalTask(null);
      setCompleteForm({
        completed_by: '',
        verification_evidence_doc_id: '',
        verified: false,
        completion_notes: '',
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Completion failed',
        message: extractApiError(err),
      });
    } finally {
      setCompleting(false);
    }
  };

  if (loading) return <LoadingState label="Loading remediation tasks..." />;
  if (error) return <ErrorState message={error} onRetry={loadData} />;

  const overdueCount = tasks.filter(isOverdue).length;
  const completedCount = tasks.filter(
    (t) => t.status === 'COMPLETED' || t.status === 'VERIFIED'
  ).length;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">
          Remediation Management
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Assign remediation plans, track deadlines, and complete tasks idempotently with evidence linkage.
        </p>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <p className="text-xs font-medium text-slate-500">Total Tasks</p>
          <p className="mt-1 text-2xl font-bold">{tasks.length}</p>
        </div>
        <div className="rounded-xl border border-rose-200 bg-rose-50/50 p-4 dark:border-rose-900 dark:bg-rose-950/30">
          <p className="text-xs font-medium text-rose-700 dark:text-rose-300">
            Overdue Tasks
          </p>
          <p className="mt-1 text-2xl font-bold text-rose-700 dark:text-rose-300">
            {overdueCount}
          </p>
        </div>
        <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-4 dark:border-emerald-900 dark:bg-emerald-950/30">
          <p className="text-xs font-medium text-emerald-700 dark:text-emerald-300">
            Completed / Verified
          </p>
          <p className="mt-1 text-2xl font-bold text-emerald-700 dark:text-emerald-300">
            {completedCount}
          </p>
        </div>
      </div>

      {/* Create Remediation Form */}
      <form
        onSubmit={handleCreate}
        className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
      >
        <h2 className="text-base font-semibold">Create Remediation Task</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
          {knownFindings.length > 0 ? (
            <select
              required
              value={createForm.finding_id}
              onChange={(e) =>
                setCreateForm({ ...createForm, finding_id: e.target.value })
              }
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="">Select Finding...</option>
              {knownFindings.map((f) => (
                <option key={f.id} value={f.id}>
                  #{f.id} {f.finding_code} ({f.review_status})
                </option>
              ))}
            </select>
          ) : (
            <input
              type="number"
              min={1}
              required
              placeholder="Finding ID"
              value={createForm.finding_id}
              onChange={(e) =>
                setCreateForm({ ...createForm, finding_id: e.target.value })
              }
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
          )}
          <input
            required
            placeholder="Task Title"
            value={createForm.title}
            onChange={(e) =>
              setCreateForm({ ...createForm, title: e.target.value })
            }
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
          />
          <input
            required
            placeholder="Assignee"
            value={createForm.assignee}
            onChange={(e) =>
              setCreateForm({ ...createForm, assignee: e.target.value })
            }
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
          />
          <input
            type="date"
            value={createForm.due_date}
            onChange={(e) =>
              setCreateForm({ ...createForm, due_date: e.target.value })
            }
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
          />
        </div>
        <textarea
          required
          rows={2}
          placeholder="Remediation action plan..."
          value={createForm.action_plan}
          onChange={(e) =>
            setCreateForm({ ...createForm, action_plan: e.target.value })
          }
          className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
        />
        <button
          type="submit"
          disabled={submitting}
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          <Plus className="h-4 w-4" />
          {submitting ? 'Creating...' : 'Create Remediation Task'}
        </button>
      </form>

      {/* Filter Tabs */}
      <div className="flex flex-wrap gap-2">
        {['ALL', 'OPEN', 'OVERDUE', 'COMPLETED'].map((tab) => (
          <button
            key={tab}
            type="button"
            onClick={() => setFilterTab(tab)}
            className={`rounded-lg px-3.5 py-1.5 text-xs font-medium ${
              filterTab === tab
                ? 'bg-indigo-600 text-white'
                : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300'
            }`}
          >
            {tab}
          </button>
        ))}
      </div>

      {/* Tasks List */}
      {filteredTasks.length === 0 ? (
        <EmptyState
          title="No remediation tasks match this filter"
          description="Create a remediation task linked to a finding above."
        />
      ) : (
        <div className="space-y-3">
          {filteredTasks.map((task) => {
            const overdue = isOverdue(task);
            const done =
              task.status === 'COMPLETED' || task.status === 'VERIFIED';
            return (
              <div
                key={task.id}
                className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs font-bold text-indigo-600 dark:text-indigo-400">
                        REM #{task.id} (Finding #{task.finding_id})
                      </span>
                      <StatusBadge value={task.status} />
                      {overdue && (
                        <span className="inline-flex items-center gap-1 rounded bg-rose-100 px-2 py-0.5 text-xs font-semibold text-rose-700 dark:bg-rose-950 dark:text-rose-300">
                          <Clock className="h-3 w-3" />
                          OVERDUE
                        </span>
                      )}
                    </div>
                    <h3 className="mt-1.5 text-base font-semibold">
                      {task.title}
                    </h3>
                  </div>

                  {!done && (
                    <div className="flex flex-wrap items-center gap-2">
                      <select
                        value={task.status}
                        onChange={(e) =>
                          handleProgressUpdate(task.id, e.target.value)
                        }
                        className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
                      >
                        {PROGRESS_STATUSES.map((s) => (
                          <option key={s} value={s}>
                            {s}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        onClick={() => setCompleteModalTask(task)}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Complete
                      </button>
                    </div>
                  )}
                </div>

                <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
                  {task.action_plan}
                </p>

                <div className="mt-3 flex flex-wrap gap-4 text-xs text-slate-500">
                  <span>Assignee: {task.assignee}</span>
                  <span>Due: {task.due_date || 'Not set'}</span>
                  {task.verification_evidence_doc_id && (
                    <span>
                      Evidence Doc #{task.verification_evidence_doc_id}
                    </span>
                  )}
                  {task.completed_at && (
                    <span>
                      Completed: {new Date(task.completed_at).toLocaleString()}
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Complete Remediation Modal */}
      {completeModalTask && (
        <div
          className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/60 p-4"
          role="dialog"
          aria-modal="true"
        >
          <form
            onSubmit={handleCompleteSubmit}
            className="w-full max-w-md space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-xl dark:border-slate-800 dark:bg-slate-900"
          >
            <h3 className="text-base font-semibold">
              Complete Remediation #{completeModalTask.id}
            </h3>
            <input
              required
              placeholder="Completed By (required)"
              value={completeForm.completed_by}
              onChange={(e) =>
                setCompleteForm({
                  ...completeForm,
                  completed_by: e.target.value,
                })
              }
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <select
              value={completeForm.verification_evidence_doc_id}
              onChange={(e) =>
                setCompleteForm({
                  ...completeForm,
                  verification_evidence_doc_id: e.target.value,
                })
              }
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="">Verification Evidence Doc (optional)</option>
              {documents.map((d) => (
                <option key={d.id} value={d.id}>
                  #{d.id} {d.file_name}
                </option>
              ))}
            </select>
            <textarea
              rows={2}
              placeholder="Completion notes (optional)"
              value={completeForm.completion_notes}
              onChange={(e) =>
                setCompleteForm({
                  ...completeForm,
                  completion_notes: e.target.value,
                })
              }
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
              <input
                type="checkbox"
                checked={completeForm.verified}
                onChange={(e) =>
                  setCompleteForm({
                    ...completeForm,
                    verified: e.target.checked,
                  })
                }
              />
              Mark as VERIFIED (otherwise COMPLETED)
            </label>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setCompleteModalTask(null)}
                className="rounded-lg border border-slate-300 px-4 py-2 text-sm dark:border-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700"
              >
                Review &amp; Complete
              </button>
            </div>
          </form>
        </div>
      )}

      <ConfirmDialog
        open={confirmCompleteOpen}
        title="Confirm Remediation Completion?"
        message={`Mark task #${completeModalTask?.id} (${completeModalTask?.title}) as ${
          completeForm.verified ? 'VERIFIED' : 'COMPLETED'
        } by ${completeForm.completed_by}? This will close the linked finding if no other tasks remain open and sync to Hindsight memory.`}
        confirmLabel="Complete Task"
        busy={completing}
        onConfirm={executeComplete}
        onCancel={() => setConfirmCompleteOpen(false)}
      />
    </div>
  );
}
