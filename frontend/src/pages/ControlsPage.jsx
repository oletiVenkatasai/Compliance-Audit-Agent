import { useCallback, useEffect, useState } from 'react';
import { Info, Plus, ShieldCheck } from 'lucide-react';
import {
  controlsApi,
  documentsApi,
  extractApiError,
  regulationsApi,
} from '../api/client';
import { EmptyState, ErrorState, LoadingState } from '../components/StatePanels';
import StatusBadge from '../components/StatusBadge';
import { useToast } from '../context/ToastContext';

export default function ControlsPage() {
  const { notify } = useToast();
  const [controls, setControls] = useState([]);
  const [selectedControlId, setSelectedControlId] = useState(null);
  const [tests, setTests] = useState([]);
  const [requirements, setRequirements] = useState([]);
  const [documents, setDocuments] = useState([]);

  const [loading, setLoading] = useState(true);
  const [loadingTests, setLoadingTests] = useState(false);
  const [error, setError] = useState('');

  const [controlForm, setControlForm] = useState({
    control_code: '',
    name: '',
    description: '',
    owner: '',
    test_frequency_days: 90,
    status: 'ACTIVE',
    requirement_ids: [],
  });
  const [testForm, setTestForm] = useState({
    tested_by: '',
    test_date: new Date().toISOString().slice(0, 10),
    result: 'PASS',
    notes: '',
    evidence_document_id: '',
    next_due_date: '',
  });
  const [savingControl, setSavingControl] = useState(false);
  const [savingTest, setSavingTest] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [ctrlList, fwList, docList] = await Promise.all([
        controlsApi.listControls(),
        regulationsApi.listFrameworks(),
        documentsApi.listDocuments(),
      ]);
      const reqLists = await Promise.all(
        fwList.map((fw) => regulationsApi.listRequirements(fw.id))
      );
      setControls(ctrlList);
      setRequirements(reqLists.flat());
      setDocuments(docList.map((d) => d.document));
      if (ctrlList.length > 0 && !selectedControlId) {
        setSelectedControlId(ctrlList[0].id);
      }
    } catch (err) {
      setError(extractApiError(err, 'Failed to load controls.'));
    } finally {
      setLoading(false);
    }
  }, [selectedControlId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  useEffect(() => {
    if (!selectedControlId) {
      setTests([]);
      return;
    }
    let active = true;
    setLoadingTests(true);
    controlsApi
      .listControlTests(selectedControlId)
      .then((data) => {
        if (active) setTests(data);
      })
      .catch((err) => {
        if (active) {
          notify({
            type: 'error',
            title: 'Failed to load control tests',
            message: extractApiError(err),
          });
        }
      })
      .finally(() => {
        if (active) setLoadingTests(false);
      });
    return () => {
      active = false;
    };
  }, [selectedControlId, notify]);

  const toggleRequirement = (reqId) => {
    setControlForm((prev) => {
      const exists = prev.requirement_ids.includes(reqId);
      return {
        ...prev,
        requirement_ids: exists
          ? prev.requirement_ids.filter((id) => id !== reqId)
          : [...prev.requirement_ids, reqId],
      };
    });
  };

  const handleCreateControl = async (e) => {
    e.preventDefault();
    setSavingControl(true);
    try {
      const created = await controlsApi.createControl({
        ...controlForm,
        control_code: controlForm.control_code.trim(),
        name: controlForm.name.trim(),
        description: controlForm.description.trim(),
        owner: controlForm.owner.trim(),
        test_frequency_days: Number(controlForm.test_frequency_days) || 90,
      });
      setControls((prev) => [...prev, created]);
      setSelectedControlId(created.id);
      setControlForm({
        control_code: '',
        name: '',
        description: '',
        owner: '',
        test_frequency_days: 90,
        status: 'ACTIVE',
        requirement_ids: [],
      });
      notify({
        type: 'success',
        title: 'Control created',
        message: `${created.control_code} saved with mapped requirements.`,
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Create control failed',
        message: extractApiError(err),
      });
    } finally {
      setSavingControl(false);
    }
  };

  const handleCreateTest = async (e) => {
    e.preventDefault();
    if (!selectedControlId) return;
    setSavingTest(true);
    try {
      const created = await controlsApi.createControlTest(selectedControlId, {
        tested_by: testForm.tested_by.trim(),
        test_date: testForm.test_date,
        result: testForm.result,
        notes: testForm.notes.trim() || null,
        evidence_document_id: testForm.evidence_document_id
          ? Number(testForm.evidence_document_id)
          : null,
        next_due_date: testForm.next_due_date || null,
      });
      setTests((prev) => [created, ...prev]);
      setTestForm({
        tested_by: '',
        test_date: new Date().toISOString().slice(0, 10),
        result: 'PASS',
        notes: '',
        evidence_document_id: '',
        next_due_date: '',
      });
      notify({
        type: 'success',
        title: 'Control test recorded',
        message: `Test result ${created.result} persisted in MySQL and queued for Hindsight sync.`,
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Record test failed',
        message: extractApiError(err),
      });
    } finally {
      setSavingTest(false);
    }
  };

  const selectedControl = controls.find((c) => c.id === selectedControlId);

  if (loading) return <LoadingState label="Loading controls & tests..." />;
  if (error) return <ErrorState message={error} onRetry={loadData} />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">
          Controls &amp; Testing
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Create compliance controls mapped to requirements and record control test histories.
        </p>
      </div>

      <div className="flex items-start gap-2.5 rounded-xl border border-sky-200 bg-sky-50/70 p-3.5 text-xs text-sky-900 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-200">
        <Info className="mt-0.5 h-4 w-4 shrink-0" />
        <div>
          Requirement mappings are attached during control creation (<code>POST /api/controls</code>). Editing existing controls after creation is not exposed by the current backend API (<code>GET</code>/<code>POST /api/controls</code> only).
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Controls List & Create */}
        <div className="space-y-4 lg:col-span-5">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <h2 className="mb-3 text-sm font-semibold">
              Controls ({controls.length})
            </h2>
            {controls.length === 0 ? (
              <p className="text-xs text-slate-500">No controls created yet.</p>
            ) : (
              <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
                {controls.map((ctrl) => (
                  <button
                    key={ctrl.id}
                    type="button"
                    onClick={() => setSelectedControlId(ctrl.id)}
                    className={`w-full rounded-lg border p-3 text-left text-sm transition ${
                      ctrl.id === selectedControlId
                        ? 'border-indigo-500 bg-indigo-50/60 dark:border-indigo-600 dark:bg-indigo-950/30'
                        : 'border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-bold text-indigo-600 dark:text-indigo-400">
                        {ctrl.control_code}
                      </span>
                      <StatusBadge value={ctrl.status} />
                    </div>
                    <p className="mt-1 font-medium">{ctrl.name}</p>
                    <p className="mt-0.5 text-xs text-slate-500">
                      Owner: {ctrl.owner} &bull; Every {ctrl.test_frequency_days}d
                    </p>
                  </button>
                ))}
              </div>
            )}
          </div>

          <form
            onSubmit={handleCreateControl}
            className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
          >
            <h3 className="text-sm font-semibold">Create Control</h3>
            <div className="grid grid-cols-2 gap-2">
              <input
                required
                placeholder="Control Code (e.g. CTRL-IAM-01)"
                value={controlForm.control_code}
                onChange={(e) =>
                  setControlForm({ ...controlForm, control_code: e.target.value })
                }
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              />
              <input
                required
                placeholder="Owner"
                value={controlForm.owner}
                onChange={(e) =>
                  setControlForm({ ...controlForm, owner: e.target.value })
                }
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              />
            </div>
            <input
              required
              placeholder="Control Name"
              value={controlForm.name}
              onChange={(e) =>
                setControlForm({ ...controlForm, name: e.target.value })
              }
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <textarea
              required
              rows={2}
              placeholder="Control description..."
              value={controlForm.description}
              onChange={(e) =>
                setControlForm({ ...controlForm, description: e.target.value })
              }
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="mb-1 block text-xs text-slate-500">
                  Frequency (days)
                </label>
                <input
                  type="number"
                  min={1}
                  required
                  value={controlForm.test_frequency_days}
                  onChange={(e) =>
                    setControlForm({
                      ...controlForm,
                      test_frequency_days: e.target.value,
                    })
                  }
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-500">
                  Status
                </label>
                <select
                  value={controlForm.status}
                  onChange={(e) =>
                    setControlForm({ ...controlForm, status: e.target.value })
                  }
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                >
                  <option value="ACTIVE">ACTIVE</option>
                  <option value="DRAFT">DRAFT</option>
                  <option value="DEPRECATED">DEPRECATED</option>
                </select>
              </div>
            </div>

            {requirements.length > 0 && (
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300">
                  Map Regulatory Requirements ({controlForm.requirement_ids.length} selected)
                </label>
                <div className="max-h-32 space-y-1 overflow-y-auto rounded-lg border border-slate-200 p-2 dark:border-slate-700">
                  {requirements.map((req) => (
                    <label
                      key={req.id}
                      className="flex cursor-pointer items-center gap-2 text-xs"
                    >
                      <input
                        type="checkbox"
                        checked={controlForm.requirement_ids.includes(req.id)}
                        onChange={() => toggleRequirement(req.id)}
                      />
                      <span className="font-mono font-semibold">
                        {req.clause_code}
                      </span>
                      <span className="truncate text-slate-500">{req.title}</span>
                    </label>
                  ))}
                </div>
              </div>
            )}

            <button
              type="submit"
              disabled={savingControl}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Plus className="h-4 w-4" />
              {savingControl ? 'Creating...' : 'Create Control'}
            </button>
          </form>
        </div>

        {/* Selected Control Details & Tests */}
        <div className="space-y-4 lg:col-span-7">
          {selectedControl ? (
            <>
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <ShieldCheck className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
                    <h2 className="text-base font-semibold">
                      {selectedControl.control_code} — {selectedControl.name}
                    </h2>
                  </div>
                  <StatusBadge value={selectedControl.status} />
                </div>
                <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
                  {selectedControl.description}
                </p>
                <p className="mt-2 text-xs text-slate-500">
                  Owner: {selectedControl.owner} &bull; Test Frequency: every{' '}
                  {selectedControl.test_frequency_days} days
                </p>
              </div>

              <form
                onSubmit={handleCreateTest}
                className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
              >
                <h3 className="text-sm font-semibold">Record Control Test</h3>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <input
                    required
                    placeholder="Tested By"
                    value={testForm.tested_by}
                    onChange={(e) =>
                      setTestForm({ ...testForm, tested_by: e.target.value })
                    }
                    className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                  />
                  <input
                    type="date"
                    required
                    value={testForm.test_date}
                    onChange={(e) =>
                      setTestForm({ ...testForm, test_date: e.target.value })
                    }
                    className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                  />
                  <select
                    value={testForm.result}
                    onChange={(e) =>
                      setTestForm({ ...testForm, result: e.target.value })
                    }
                    className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                  >
                    <option value="PASS">PASS</option>
                    <option value="FAIL">FAIL</option>
                    <option value="PARTIAL">PARTIAL</option>
                    <option value="NOT_TESTED">NOT_TESTED</option>
                  </select>
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <select
                    value={testForm.evidence_document_id}
                    onChange={(e) =>
                      setTestForm({
                        ...testForm,
                        evidence_document_id: e.target.value,
                      })
                    }
                    className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                  >
                    <option value="">Evidence Document (optional)</option>
                    {documents.map((doc) => (
                      <option key={doc.id} value={doc.id}>
                        #{doc.id} {doc.file_name}
                      </option>
                    ))}
                  </select>
                  <input
                    type="date"
                    value={testForm.next_due_date}
                    onChange={(e) =>
                      setTestForm({
                        ...testForm,
                        next_due_date: e.target.value,
                      })
                    }
                    placeholder="Next due date"
                    className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
                <textarea
                  rows={2}
                  placeholder="Testing notes & observations..."
                  value={testForm.notes}
                  onChange={(e) =>
                    setTestForm({ ...testForm, notes: e.target.value })
                  }
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                />
                <button
                  type="submit"
                  disabled={savingTest}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  <Plus className="h-4 w-4" />
                  {savingTest ? 'Recording...' : 'Record Control Test'}
                </button>
              </form>

              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                <h3 className="mb-3 text-sm font-semibold">
                  Test History ({tests.length})
                </h3>
                {loadingTests ? (
                  <LoadingState label="Loading test history..." />
                ) : tests.length === 0 ? (
                  <EmptyState
                    title="No tests recorded"
                    description="Record a control test above to establish audit evidence."
                  />
                ) : (
                  <div className="space-y-2.5">
                    {tests.map((test) => (
                      <div
                        key={test.id}
                        className="rounded-lg border border-slate-200 p-3.5 text-sm dark:border-slate-800"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-medium">
                            {test.test_date} &bull; Tested by {test.tested_by}
                          </span>
                          <StatusBadge value={test.result} />
                        </div>
                        {test.notes && (
                          <p className="mt-1.5 text-xs text-slate-600 dark:text-slate-300">
                            {test.notes}
                          </p>
                        )}
                        <div className="mt-1.5 flex flex-wrap gap-3 text-xs text-slate-400">
                          {test.evidence_document_id && (
                            <span>Evidence Doc #{test.evidence_document_id}</span>
                          )}
                          {test.next_due_date && (
                            <span>Next due: {test.next_due_date}</span>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          ) : (
            <EmptyState
              title="Select a control"
              description="Choose a control from the list or create one to record tests."
            />
          )}
        </div>
      </div>
    </div>
  );
}
