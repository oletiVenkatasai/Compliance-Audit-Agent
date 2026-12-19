import { useCallback, useEffect, useMemo, useState } from 'react';
import { BookOpen, Info, Plus, Search } from 'lucide-react';
import {
  controlsApi,
  documentsApi,
  extractApiError,
  gapsApi,
  regulationsApi,
} from '../api/client';
import { EmptyState, ErrorState, LoadingState } from '../components/StatePanels';
import StatusBadge from '../components/StatusBadge';
import { useToast } from '../context/ToastContext';

export default function RegulationsPage() {
  const { notify } = useToast();
  const [frameworks, setFrameworks] = useState([]);
  const [selectedFrameworkId, setSelectedFrameworkId] = useState(null);
  const [requirements, setRequirements] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [controls, setControls] = useState([]);
  const [unmappedGapReqIds, setUnmappedGapReqIds] = useState(new Set());

  const [loading, setLoading] = useState(true);
  const [loadingReqs, setLoadingReqs] = useState(false);
  const [error, setError] = useState('');

  const [searchTerm, setSearchTerm] = useState('');
  const [activeFilter, setActiveFilter] = useState('ALL');

  const [fwForm, setFwForm] = useState({
    code: '',
    name: '',
    version: '1.0',
    description: '',
    source_document_id: '',
  });
  const [reqForm, setReqForm] = useState({
    clause_code: '',
    title: '',
    requirement_text: '',
    source_citation: '',
    category: '',
    is_active: true,
  });
  const [submittingFw, setSubmittingFw] = useState(false);
  const [submittingReq, setSubmittingReq] = useState(false);

  const loadInitial = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [fwList, docList, ctrlList, gapList] = await Promise.all([
        regulationsApi.listFrameworks(),
        documentsApi.listDocuments(),
        controlsApi.listControls(),
        gapsApi.listGaps({ gap_type: 'UNMAPPED_REQUIREMENT' }),
      ]);
      setFrameworks(fwList);
      setDocuments(docList.map((d) => d.document));
      setControls(ctrlList);
      setUnmappedGapReqIds(
        new Set(
          gapList
            .filter((g) => g.status === 'OPEN' || g.status === 'ACKNOWLEDGED')
            .map((g) => g.requirement_id)
            .filter(Boolean)
        )
      );
      if (fwList.length > 0 && !selectedFrameworkId) {
        setSelectedFrameworkId(fwList[0].id);
      }
    } catch (err) {
      setError(extractApiError(err, 'Failed to load regulatory frameworks.'));
    } finally {
      setLoading(false);
    }
  }, [selectedFrameworkId]);

  useEffect(() => {
    loadInitial();
  }, [loadInitial]);

  useEffect(() => {
    if (!selectedFrameworkId) {
      setRequirements([]);
      return;
    }
    let active = true;
    setLoadingReqs(true);
    regulationsApi
      .listRequirements(selectedFrameworkId)
      .then((data) => {
        if (active) setRequirements(data);
      })
      .catch((err) => {
        if (active) {
          notify({
            type: 'error',
            title: 'Failed to load requirements',
            message: extractApiError(err),
          });
        }
      })
      .finally(() => {
        if (active) setLoadingReqs(false);
      });
    return () => {
      active = false;
    };
  }, [selectedFrameworkId, notify]);

  const handleCreateFramework = async (e) => {
    e.preventDefault();
    setSubmittingFw(true);
    try {
      const payload = {
        code: fwForm.code.trim(),
        name: fwForm.name.trim(),
        version: fwForm.version.trim() || '1.0',
        description: fwForm.description.trim() || null,
        source_document_id: fwForm.source_document_id
          ? Number(fwForm.source_document_id)
          : null,
      };
      const created = await regulationsApi.createFramework(payload);
      setFrameworks((prev) => [...prev, created]);
      setSelectedFrameworkId(created.id);
      setFwForm({
        code: '',
        name: '',
        version: '1.0',
        description: '',
        source_document_id: '',
      });
      notify({
        type: 'success',
        title: 'Framework created',
        message: `${created.code} — ${created.name}`,
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Create framework failed',
        message: extractApiError(err),
      });
    } finally {
      setSubmittingFw(false);
    }
  };

  const handleCreateRequirement = async (e) => {
    e.preventDefault();
    if (!selectedFrameworkId) return;
    setSubmittingReq(true);
    try {
      const created = await regulationsApi.createRequirement(
        selectedFrameworkId,
        {
          ...reqForm,
          clause_code: reqForm.clause_code.trim(),
          title: reqForm.title.trim(),
          requirement_text: reqForm.requirement_text.trim(),
          source_citation: reqForm.source_citation.trim(),
          category: reqForm.category.trim() || null,
        }
      );
      setRequirements((prev) => [...prev, created]);
      setReqForm({
        clause_code: '',
        title: '',
        requirement_text: '',
        source_citation: '',
        category: '',
        is_active: true,
      });
      notify({
        type: 'success',
        title: 'Requirement added',
        message: `${created.clause_code} saved.`,
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Create requirement failed',
        message: extractApiError(err),
      });
    } finally {
      setSubmittingReq(false);
    }
  };

  const filteredRequirements = useMemo(() => {
    return requirements.filter((req) => {
      if (activeFilter === 'ACTIVE' && !req.is_active) return false;
      if (activeFilter === 'INACTIVE' && req.is_active) return false;
      if (!searchTerm.trim()) return true;
      const q = searchTerm.trim().toLowerCase();
      return (
        req.clause_code.toLowerCase().includes(q) ||
        req.title.toLowerCase().includes(q) ||
        req.requirement_text.toLowerCase().includes(q) ||
        (req.category || '').toLowerCase().includes(q) ||
        req.source_citation.toLowerCase().includes(q)
      );
    });
  }, [requirements, activeFilter, searchTerm]);

  if (loading) return <LoadingState label="Loading regulations..." />;
  if (error) return <ErrorState message={error} onRetry={loadInitial} />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">
          Regulations &amp; Requirements
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Manage regulatory frameworks, traceable clauses, and requirement coverage signals.
        </p>
      </div>

      <div className="flex items-start gap-2.5 rounded-xl border border-sky-200 bg-sky-50/70 p-3.5 text-xs text-sky-900 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-200">
        <Info className="mt-0.5 h-4 w-4 shrink-0" />
        <div>
          Control-to-requirement mappings are assigned when creating controls in{' '}
          <span className="font-semibold">Controls &amp; Testing</span> ({controls.length} total controls). Existing{' '}
          <code>GET /api/frameworks/&#123;id&#125;/requirements</code> and{' '}
          <code>GET /api/controls</code> schemas do not return join-table IDs directly; unmapped requirement status below reflects live{' '}
          <code>UNMAPPED_REQUIREMENT</code> gaps from <code>GET /api/gaps</code>.
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Frameworks List & Create */}
        <div className="space-y-4 lg:col-span-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <h2 className="mb-3 text-sm font-semibold">
              Frameworks ({frameworks.length})
            </h2>
            {frameworks.length === 0 ? (
              <p className="text-xs text-slate-500">No frameworks yet.</p>
            ) : (
              <div className="space-y-2">
                {frameworks.map((fw) => (
                  <button
                    key={fw.id}
                    type="button"
                    onClick={() => setSelectedFrameworkId(fw.id)}
                    className={`w-full rounded-lg border p-3 text-left text-sm transition ${
                      fw.id === selectedFrameworkId
                        ? 'border-indigo-500 bg-indigo-50/60 dark:border-indigo-600 dark:bg-indigo-950/30'
                        : 'border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-bold text-indigo-600 dark:text-indigo-400">
                        {fw.code}
                      </span>
                      <span className="text-xs text-slate-400">v{fw.version}</span>
                    </div>
                    <p className="mt-1 font-medium">{fw.name}</p>
                  </button>
                ))}
              </div>
            )}
          </div>

          <form
            onSubmit={handleCreateFramework}
            className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
          >
            <h3 className="text-sm font-semibold">Add Framework</h3>
            <input
              required
              placeholder="Code (e.g. ISO-27001)"
              value={fwForm.code}
              onChange={(e) => setFwForm({ ...fwForm, code: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <input
              required
              placeholder="Framework Name"
              value={fwForm.name}
              onChange={(e) => setFwForm({ ...fwForm, name: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <div className="grid grid-cols-2 gap-2">
              <input
                placeholder="Version"
                value={fwForm.version}
                onChange={(e) =>
                  setFwForm({ ...fwForm, version: e.target.value })
                }
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              />
              <select
                value={fwForm.source_document_id}
                onChange={(e) =>
                  setFwForm({ ...fwForm, source_document_id: e.target.value })
                }
                className="w-full rounded-lg border border-slate-300 bg-white px-2 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
              >
                <option value="">Source PDF (optional)</option>
                {documents.map((d) => (
                  <option key={d.id} value={d.id}>
                    #{d.id} {d.file_name}
                  </option>
                ))}
              </select>
            </div>
            <textarea
              rows={2}
              placeholder="Description (optional)"
              value={fwForm.description}
              onChange={(e) =>
                setFwForm({ ...fwForm, description: e.target.value })
              }
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <button
              type="submit"
              disabled={submittingFw}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Plus className="h-4 w-4" />
              {submittingFw ? 'Creating...' : 'Create Framework'}
            </button>
          </form>
        </div>

        {/* Requirements List & Create */}
        <div className="space-y-4 lg:col-span-8">
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4 dark:border-slate-800">
              <div className="flex items-center gap-2">
                <BookOpen className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
                <h2 className="text-base font-semibold">
                  Requirements ({filteredRequirements.length})
                </h2>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <div className="relative">
                  <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-400" />
                  <input
                    type="text"
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                    placeholder="Search clause, title, citation..."
                    className="rounded-lg border border-slate-300 bg-slate-50 py-1.5 pl-8 pr-3 text-xs dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
                <select
                  value={activeFilter}
                  onChange={(e) => setActiveFilter(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
                >
                  <option value="ALL">All Statuses</option>
                  <option value="ACTIVE">Active Only</option>
                  <option value="INACTIVE">Inactive Only</option>
                </select>
              </div>
            </div>

            {!selectedFrameworkId ? (
              <div className="mt-4">
                <EmptyState
                  title="Select or create a framework"
                  description="Choose a regulatory framework from the left panel to view or add requirements."
                />
              </div>
            ) : loadingReqs ? (
              <div className="mt-4">
                <LoadingState label="Loading framework requirements..." />
              </div>
            ) : filteredRequirements.length === 0 ? (
              <div className="mt-4">
                <EmptyState
                  title="No matching requirements"
                  description="Add requirements below or adjust your search filter."
                />
              </div>
            ) : (
              <div className="mt-4 space-y-3">
                {filteredRequirements.map((req) => {
                  const hasUnmappedGap = unmappedGapReqIds.has(req.id);
                  return (
                    <div
                      key={req.id}
                      className="rounded-lg border border-slate-200 p-4 dark:border-slate-800"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-xs font-bold text-indigo-600 dark:text-indigo-400">
                            {req.clause_code}
                          </span>
                          <h3 className="text-sm font-semibold">{req.title}</h3>
                        </div>
                        <div className="flex items-center gap-2">
                          {req.category && (
                            <span className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                              {req.category}
                            </span>
                          )}
                          <StatusBadge
                            value={req.is_active ? 'ACTIVE' : 'DEPRECATED'}
                          />
                          {hasUnmappedGap && (
                            <StatusBadge value="OPEN" />
                          )}
                        </div>
                      </div>
                      <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
                        {req.requirement_text}
                      </p>
                      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
                        <span>Citation: {req.source_citation}</span>
                        {hasUnmappedGap && (
                          <span className="text-rose-600 dark:text-rose-400">
                            Flagged by gap scan: UNMAPPED_REQUIREMENT
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {selectedFrameworkId && (
            <form
              onSubmit={handleCreateRequirement}
              className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
            >
              <h3 className="text-sm font-semibold">
                Add Requirement to Selected Framework
              </h3>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <input
                  required
                  placeholder="Clause Code (e.g. A.9.2.1)"
                  value={reqForm.clause_code}
                  onChange={(e) =>
                    setReqForm({ ...reqForm, clause_code: e.target.value })
                  }
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                />
                <input
                  required
                  placeholder="Title"
                  value={reqForm.title}
                  onChange={(e) =>
                    setReqForm({ ...reqForm, title: e.target.value })
                  }
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm sm:col-span-2 dark:border-slate-700 dark:bg-slate-800"
                />
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <input
                  required
                  placeholder="Source Citation (e.g. Annex A Section 9.2)"
                  value={reqForm.source_citation}
                  onChange={(e) =>
                    setReqForm({ ...reqForm, source_citation: e.target.value })
                  }
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                />
                <input
                  placeholder="Category (optional)"
                  value={reqForm.category}
                  onChange={(e) =>
                    setReqForm({ ...reqForm, category: e.target.value })
                  }
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
                />
              </div>
              <textarea
                required
                rows={2}
                placeholder="Authoritative requirement text..."
                value={reqForm.requirement_text}
                onChange={(e) =>
                  setReqForm({ ...reqForm, requirement_text: e.target.value })
                }
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              />
              <button
                type="submit"
                disabled={submittingReq}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                <Plus className="h-4 w-4" />
                {submittingReq ? 'Saving...' : 'Add Requirement'}
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
