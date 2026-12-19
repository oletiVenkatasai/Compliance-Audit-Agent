import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, GitCompare, Plus, ScrollText } from 'lucide-react';
import { documentsApi, extractApiError, policiesApi } from '../api/client';
import ConfirmDialog from '../components/ConfirmDialog';
import { EmptyState, ErrorState, LoadingState } from '../components/StatePanels';
import StatusBadge from '../components/StatusBadge';
import { useToast } from '../context/ToastContext';

export default function PoliciesPage() {
  const { notify } = useToast();
  const [policies, setPolicies] = useState([]);
  const [selectedPolicyId, setSelectedPolicyId] = useState(null);
  const [versions, setVersions] = useState([]);
  const [documents, setDocuments] = useState([]);

  const [loading, setLoading] = useState(true);
  const [loadingVersions, setLoadingVersions] = useState(false);
  const [error, setError] = useState('');

  const [policyForm, setPolicyForm] = useState({
    policy_code: '',
    title: '',
    owner: '',
  });
  const [versionForm, setVersionForm] = useState({
    version_number: '',
    document_id: '',
    extracted_text: '',
    effective_date: '',
  });
  const [fromVerId, setFromVerId] = useState('');
  const [toVerId, setToVerId] = useState('');
  const [comparison, setComparison] = useState(null);
  const [comparing, setComparing] = useState(false);

  const [approveModalVer, setApproveModalVer] = useState(null);
  const [approveForm, setApproveForm] = useState({
    approved_by: '',
    effective_date: '',
    approval_notes: '',
  });
  const [confirmApproveOpen, setConfirmApproveOpen] = useState(false);
  const [approving, setApproving] = useState(false);

  const loadPolicies = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [polList, docList] = await Promise.all([
        policiesApi.listPolicies(),
        documentsApi.listDocuments(),
      ]);
      setPolicies(polList);
      setDocuments(docList.map((d) => d.document));
      if (polList.length > 0 && !selectedPolicyId) {
        setSelectedPolicyId(polList[0].id);
      }
    } catch (err) {
      setError(extractApiError(err, 'Failed to load policies.'));
    } finally {
      setLoading(false);
    }
  }, [selectedPolicyId]);

  useEffect(() => {
    loadPolicies();
  }, [loadPolicies]);

  const loadVersions = useCallback(
    async (policyId) => {
      if (!policyId) {
        setVersions([]);
        return;
      }
      setLoadingVersions(true);
      setComparison(null);
      try {
        const list = await policiesApi.listPolicyVersions(policyId);
        setVersions(list);
        if (list.length >= 2) {
          setFromVerId(String(list[1].id));
          setToVerId(String(list[0].id));
        } else {
          setFromVerId('');
          setToVerId('');
        }
      } catch (err) {
        notify({
          type: 'error',
          title: 'Failed to load policy versions',
          message: extractApiError(err),
        });
      } finally {
        setLoadingVersions(false);
      }
    },
    [notify]
  );

  useEffect(() => {
    loadVersions(selectedPolicyId);
  }, [selectedPolicyId, loadVersions]);

  const handleCreatePolicy = async (e) => {
    e.preventDefault();
    try {
      const created = await policiesApi.createPolicy({
        policy_code: policyForm.policy_code.trim(),
        title: policyForm.title.trim(),
        owner: policyForm.owner.trim(),
      });
      setPolicies((prev) => [...prev, created]);
      setSelectedPolicyId(created.id);
      setPolicyForm({ policy_code: '', title: '', owner: '' });
      notify({
        type: 'success',
        title: 'Policy created',
        message: `${created.policy_code} — ${created.title}`,
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Create policy failed',
        message: extractApiError(err),
      });
    }
  };

  const handleCreateVersion = async (e) => {
    e.preventDefault();
    if (!selectedPolicyId) return;
    try {
      await policiesApi.createPolicyVersion(selectedPolicyId, {
        version_number: versionForm.version_number.trim(),
        document_id: versionForm.document_id
          ? Number(versionForm.document_id)
          : null,
        extracted_text: versionForm.extracted_text.trim() || null,
        effective_date: versionForm.effective_date || null,
      });
      setVersionForm({
        version_number: '',
        document_id: '',
        extracted_text: '',
        effective_date: '',
      });
      await loadVersions(selectedPolicyId);
      notify({
        type: 'success',
        title: 'Policy version added',
        message: 'Version created in PENDING_REVIEW awaiting human approval.',
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Create version failed',
        message: extractApiError(err),
      });
    }
  };

  const handleCompare = async () => {
    if (!selectedPolicyId || !fromVerId || !toVerId) return;
    setComparing(true);
    try {
      const data = await policiesApi.comparePolicyVersions(selectedPolicyId, {
        from_version_id: Number(fromVerId),
        to_version_id: Number(toVerId),
      });
      setComparison(data);
    } catch (err) {
      notify({
        type: 'error',
        title: 'Comparison failed',
        message: extractApiError(err),
      });
    } finally {
      setComparing(false);
    }
  };

  const handleApproveSubmit = (e) => {
    e.preventDefault();
    if (!approveForm.approved_by.trim()) return;
    setConfirmApproveOpen(true);
  };

  const executeApprove = async () => {
    if (!selectedPolicyId || !approveModalVer) return;
    setApproving(true);
    try {
      const res = await policiesApi.approvePolicyVersion(
        selectedPolicyId,
        approveModalVer.id,
        {
          approved_by: approveForm.approved_by.trim(),
          effective_date: approveForm.effective_date || null,
          approval_notes: approveForm.approval_notes.trim() || null,
        }
      );
      setPolicies((prev) =>
        prev.map((p) => (p.id === res.policy.id ? res.policy : p))
      );
      await loadVersions(selectedPolicyId);
      notify({
        type: 'success',
        title: 'Policy version approved',
        message: `Version ${res.approved_version.version_number} active (Hindsight sync: ${res.memory_sync_status}).`,
      });
      setConfirmApproveOpen(false);
      setApproveModalVer(null);
      setApproveForm({
        approved_by: '',
        effective_date: '',
        approval_notes: '',
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Approval failed',
        message: extractApiError(err),
      });
    } finally {
      setApproving(false);
    }
  };

  const selectedPolicy = policies.find((p) => p.id === selectedPolicyId);

  if (loading) return <LoadingState label="Loading policies..." />;
  if (error) return <ErrorState message={error} onRetry={loadPolicies} />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">
          Policy Management
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Author policies, compare version diffs deterministically, and approve versions with audit history.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Policies List & Create */}
        <div className="space-y-4 lg:col-span-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <h2 className="mb-3 text-sm font-semibold">
              Policies ({policies.length})
            </h2>
            {policies.length === 0 ? (
              <p className="text-xs text-slate-500">No policies yet.</p>
            ) : (
              <div className="space-y-2">
                {policies.map((pol) => (
                  <button
                    key={pol.id}
                    type="button"
                    onClick={() => setSelectedPolicyId(pol.id)}
                    className={`w-full rounded-lg border p-3 text-left text-sm transition ${
                      pol.id === selectedPolicyId
                        ? 'border-indigo-500 bg-indigo-50/60 dark:border-indigo-600 dark:bg-indigo-950/30'
                        : 'border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-bold text-indigo-600 dark:text-indigo-400">
                        {pol.policy_code}
                      </span>
                      <span className="text-xs text-slate-400">
                        {pol.current_version_id
                          ? `Active Ver #${pol.current_version_id}`
                          : 'No active version'}
                      </span>
                    </div>
                    <p className="mt-1 font-medium">{pol.title}</p>
                    <p className="text-xs text-slate-500">Owner: {pol.owner}</p>
                  </button>
                ))}
              </div>
            )}
          </div>

          <form
            onSubmit={handleCreatePolicy}
            className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
          >
            <h3 className="text-sm font-semibold">Create Policy</h3>
            <input
              required
              placeholder="Policy Code (e.g. POL-SEC-01)"
              value={policyForm.policy_code}
              onChange={(e) =>
                setPolicyForm({ ...policyForm, policy_code: e.target.value })
              }
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <input
              required
              placeholder="Policy Title"
              value={policyForm.title}
              onChange={(e) =>
                setPolicyForm({ ...policyForm, title: e.target.value })
              }
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <input
              required
              placeholder="Owner"
              value={policyForm.owner}
              onChange={(e) =>
                setPolicyForm({ ...policyForm, owner: e.target.value })
              }
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <button
              type="submit"
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700"
            >
              <Plus className="h-4 w-4" />
              Create Policy
            </button>
          </form>
        </div>

        {/* Versions, Comparison & Approval */}
        <div className="space-y-5 lg:col-span-8">
          {!selectedPolicy ? (
            <EmptyState
              title="Select or create a policy"
              description="Choose a policy on the left to manage versions and view diffs."
            />
          ) : (
            <>
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                <div className="flex items-center gap-2">
                  <ScrollText className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
                  <h2 className="text-base font-semibold">
                    {selectedPolicy.policy_code} — {selectedPolicy.title}
                  </h2>
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  Owner: {selectedPolicy.owner} &bull;{' '}
                  {versions.length} version(s)
                </p>

                {/* Version Comparison Tool */}
                {versions.length >= 2 && (
                  <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/60">
                    <div className="flex flex-wrap items-center gap-2">
                      <GitCompare className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
                      <span className="text-xs font-semibold">
                        Compare Policy Versions
                      </span>
                    </div>
                    <div className="mt-2.5 flex flex-wrap items-center gap-2">
                      <select
                        value={fromVerId}
                        onChange={(e) => setFromVerId(e.target.value)}
                        className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
                      >
                        {versions.map((v) => (
                          <option key={v.id} value={v.id}>
                            From v{v.version_number} ({v.review_status})
                          </option>
                        ))}
                      </select>
                      <span className="text-xs text-slate-400">&rarr;</span>
                      <select
                        value={toVerId}
                        onChange={(e) => setToVerId(e.target.value)}
                        className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
                      >
                        {versions.map((v) => (
                          <option key={v.id} value={v.id}>
                            To v{v.version_number} ({v.review_status})
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        onClick={handleCompare}
                        disabled={comparing}
                        className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                      >
                        {comparing ? 'Comparing...' : 'Compare'}
                      </button>
                    </div>

                    {comparison && (
                      <div className="mt-4 space-y-2">
                        <div className="flex flex-wrap items-center gap-3 text-xs">
                          <span className="font-medium">
                            {comparison.diff_summary}
                          </span>
                          <span className="text-emerald-600 dark:text-emerald-400">
                            +{comparison.added_lines} added
                          </span>
                          <span className="text-rose-600 dark:text-rose-400">
                            -{comparison.removed_lines} removed
                          </span>
                        </div>
                        <div className="max-h-64 overflow-auto rounded-lg border border-slate-200 bg-white p-3 font-mono text-xs dark:border-slate-800 dark:bg-slate-900">
                          {comparison.unified_diff ? (
                            comparison.unified_diff.split('\n').map((line, i) => {
                              const cls = line.startsWith('+') && !line.startsWith('+++')
                                ? 'bg-emerald-50 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300'
                                : line.startsWith('-') && !line.startsWith('---')
                                ? 'bg-rose-50 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300'
                                : line.startsWith('@@')
                                ? 'text-indigo-600 dark:text-indigo-400'
                                : 'text-slate-600 dark:text-slate-300';
                              return (
                                <div key={i} className={`whitespace-pre-wrap px-1 ${cls}`}>
                                  {line || ' '}
                                </div>
                              );
                            })
                          ) : (
                            <span className="text-slate-400">
                              No textual differences.
                            </span>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Approval History / Versions List */}
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                <h3 className="mb-3 text-sm font-semibold">
                  Version &amp; Approval History
                </h3>
                {loadingVersions ? (
                  <LoadingState label="Loading versions..." />
                ) : versions.length === 0 ? (
                  <EmptyState
                    title="No versions yet"
                    description="Create the first policy version below."
                  />
                ) : (
                  <div className="space-y-3">
                    {versions.map((ver) => (
                      <div
                        key={ver.id}
                        className="rounded-lg border border-slate-200 p-4 dark:border-slate-800"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-sm font-bold">
                              v{ver.version_number}
                            </span>
                            <StatusBadge value={ver.review_status} />
                            {ver.effective_date && (
                              <span className="text-xs text-slate-500">
                                Effective: {ver.effective_date}
                              </span>
                            )}
                          </div>
                          {ver.review_status === 'PENDING_REVIEW' && (
                            <button
                              type="button"
                              onClick={() => setApproveModalVer(ver)}
                              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              Approve Version
                            </button>
                          )}
                        </div>
                        {ver.diff_summary && (
                          <p className="mt-1.5 text-xs text-indigo-600 dark:text-indigo-400">
                            {ver.diff_summary}
                          </p>
                        )}
                        <pre className="mt-2 max-h-36 overflow-y-auto whitespace-pre-wrap rounded bg-slate-50 p-2.5 font-sans text-xs text-slate-700 dark:bg-slate-950/60 dark:text-slate-300">
                          {ver.extracted_text}
                        </pre>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Create Policy Version Form */}
              <form
                onSubmit={handleCreateVersion}
                className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
              >
                <h3 className="text-sm font-semibold">
                  Add Policy Version to {selectedPolicy.policy_code}
                </h3>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <input
                    required
                    placeholder="Version (e.g. 1.0 or 2.0)"
                    value={versionForm.version_number}
                    onChange={(e) =>
                      setVersionForm({
                        ...versionForm,
                        version_number: e.target.value,
                      })
                    }
                    className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                  />
                  <select
                    value={versionForm.document_id}
                    onChange={(e) =>
                      setVersionForm({
                        ...versionForm,
                        document_id: e.target.value,
                      })
                    }
                    className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                  >
                    <option value="">Source PDF (optional)</option>
                    {documents.map((d) => (
                      <option key={d.id} value={d.id}>
                        #{d.id} {d.file_name}
                      </option>
                    ))}
                  </select>
                  <input
                    type="date"
                    value={versionForm.effective_date}
                    onChange={(e) =>
                      setVersionForm({
                        ...versionForm,
                        effective_date: e.target.value,
                      })
                    }
                    className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
                <textarea
                  rows={3}
                  placeholder="Policy text (required if no extracted PDF document_id selected)..."
                  value={versionForm.extracted_text}
                  onChange={(e) =>
                    setVersionForm({
                      ...versionForm,
                      extracted_text: e.target.value,
                    })
                  }
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                />
                <button
                  type="submit"
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
                >
                  <Plus className="h-4 w-4" />
                  Create Version
                </button>
              </form>
            </>
          )}
        </div>
      </div>

      {/* Approve Version Modal */}
      {approveModalVer && (
        <div
          className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/60 p-4"
          role="dialog"
          aria-modal="true"
        >
          <form
            onSubmit={handleApproveSubmit}
            className="w-full max-w-md space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-xl dark:border-slate-800 dark:bg-slate-900"
          >
            <h3 className="text-base font-semibold">
              Approve Version v{approveModalVer.version_number}
            </h3>
            <input
              required
              placeholder="Approved By (required)"
              value={approveForm.approved_by}
              onChange={(e) =>
                setApproveForm({ ...approveForm, approved_by: e.target.value })
              }
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <input
              type="date"
              value={approveForm.effective_date}
              onChange={(e) =>
                setApproveForm({
                  ...approveForm,
                  effective_date: e.target.value,
                })
              }
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <textarea
              rows={2}
              placeholder="Approval notes (optional)"
              value={approveForm.approval_notes}
              onChange={(e) =>
                setApproveForm({
                  ...approveForm,
                  approval_notes: e.target.value,
                })
              }
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setApproveModalVer(null)}
                className="rounded-lg border border-slate-300 px-4 py-2 text-sm dark:border-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700"
              >
                Review &amp; Approve
              </button>
            </div>
          </form>
        </div>
      )}

      <ConfirmDialog
        open={confirmApproveOpen}
        title="Confirm Policy Version Approval?"
        message={`Approve ${selectedPolicy?.policy_code} v${approveModalVer?.version_number} by "${approveForm.approved_by}"? Previously approved versions will be marked SUPERSEDED and this approval context will sync to Hindsight memory.`}
        confirmLabel="Approve Version"
        busy={approving}
        onConfirm={executeApprove}
        onCancel={() => setConfirmApproveOpen(false)}
      />
    </div>
  );
}
