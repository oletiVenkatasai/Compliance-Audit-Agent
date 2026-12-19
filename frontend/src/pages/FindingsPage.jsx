import { useCallback, useEffect, useMemo, useState } from 'react';
import { CheckCircle2, FileSearch, Plus, Sparkles, XCircle } from 'lucide-react';
import {
  auditsApi,
  controlsApi,
  documentsApi,
  extractApiError,
  regulationsApi,
} from '../api/client';
import ConfirmDialog from '../components/ConfirmDialog';
import { EmptyState, ErrorState, LoadingState } from '../components/StatePanels';
import StatusBadge from '../components/StatusBadge';
import { useToast } from '../context/ToastContext';

const REVIEW_FILTERS = ['ALL', 'PENDING_REVIEW', 'VALIDATED', 'REJECTED'];

export default function FindingsPage() {
  const { notify } = useToast();
  const [reports, setReports] = useState([]);
  const [findings, setFindings] = useState([]);
  const [documentsById, setDocumentsById] = useState({});
  const [frameworks, setFrameworks] = useState([]);
  const [controls, setControls] = useState([]);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [reviewFilter, setReviewFilter] = useState('ALL');
  const [reviewerName, setReviewerName] = useState('');
  const [expandedEvidenceId, setExpandedEvidenceId] = useState(null);

  const [reportForm, setReportForm] = useState({
    title: '',
    auditor_name: '',
    audit_date: new Date().toISOString().slice(0, 10),
    framework_id: '',
    document_id: '',
  });
  const [manualForm, setManualForm] = useState({
    report_id: '',
    finding_code: '',
    title: '',
    description: '',
    severity: 'MEDIUM',
    control_id: '',
    source_page: '',
    source_excerpt: '',
  });

  const [submittingReport, setSubmittingReport] = useState(false);
  const [extractingId, setExtractingId] = useState(null);
  const [submittingManual, setSubmittingManual] = useState(false);
  const [pendingDecision, setPendingDecision] = useState(null);
  const [deciding, setDeciding] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [repList, pendingList, docList, fwList, ctrlList] = await Promise.all([
        auditsApi.listAuditReports(),
        auditsApi.listReviewQueue(),
        documentsApi.listDocuments(),
        regulationsApi.listFrameworks(),
        controlsApi.listControls(),
      ]);

      const docMap = {};
      docList.forEach((entry) => {
        docMap[entry.document.id] = entry;
      });
      setDocumentsById(docMap);
      setReports(repList);
      setFrameworks(fwList);
      setControls(ctrlList);
      if (repList.length > 0 && !manualForm.report_id) {
        setManualForm((prev) => ({ ...prev, report_id: String(repList[0].id) }));
      }

      // Safely fetch AI-extracted findings for already-EXTRACTED reports (returns PENDING, VALIDATED, REJECTED)
      const extractedReports = repList.filter(
        (r) => r.processing_status === 'EXTRACTED'
      );
      const aiLists = await Promise.all(
        extractedReports.map((r) =>
          auditsApi.extractFindings(r.id).catch(() => [])
        )
      );
      const byId = new Map();
      [...pendingList, ...aiLists.flat()].forEach((f) => byId.set(f.id, f));
      setFindings(
        Array.from(byId.values()).sort(
          (a, b) => new Date(b.created_at) - new Date(a.created_at)
        )
      );
    } catch (err) {
      setError(extractApiError(err, 'Failed to load audit findings.'));
    } finally {
      setLoading(false);
    }
  }, [manualForm.report_id]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleCreateReport = async (e) => {
    e.preventDefault();
    setSubmittingReport(true);
    try {
      const created = await auditsApi.createAuditReport({
        title: reportForm.title.trim(),
        auditor_name: reportForm.auditor_name.trim(),
        audit_date: reportForm.audit_date,
        framework_id: reportForm.framework_id
          ? Number(reportForm.framework_id)
          : null,
        document_id: reportForm.document_id
          ? Number(reportForm.document_id)
          : null,
      });
      setReports((prev) => [created, ...prev]);
      setManualForm((prev) => ({ ...prev, report_id: String(created.id) }));
      setReportForm({
        title: '',
        auditor_name: '',
        audit_date: new Date().toISOString().slice(0, 10),
        framework_id: '',
        document_id: '',
      });
      notify({
        type: 'success',
        title: 'Audit report created',
        message: `${created.title} ready for AI extraction or manual findings.`,
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Create audit report failed',
        message: extractApiError(err),
      });
    } finally {
      setSubmittingReport(false);
    }
  };

  const handleExtract = async (reportId) => {
    setExtractingId(reportId);
    try {
      const extracted = await auditsApi.extractFindings(reportId);
      await loadAll();
      notify({
        type: 'success',
        title: 'AI extraction complete',
        message: `Loaded ${extracted.length} candidate finding(s) in PENDING_REVIEW for human validation.`,
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'AI extraction failed',
        message: extractApiError(err),
      });
    } finally {
      setExtractingId(null);
    }
  };

  const handleCreateManualFinding = async (e) => {
    e.preventDefault();
    if (!manualForm.report_id) return;
    setSubmittingManual(true);
    try {
      const created = await auditsApi.createFinding(Number(manualForm.report_id), {
        finding_code: manualForm.finding_code.trim(),
        title: manualForm.title.trim(),
        description: manualForm.description.trim(),
        severity: manualForm.severity,
        control_id: manualForm.control_id ? Number(manualForm.control_id) : null,
        source_page: manualForm.source_page ? Number(manualForm.source_page) : null,
        source_excerpt: manualForm.source_excerpt.trim() || null,
        extracted_by_ai: false,
      });
      setFindings((prev) => [created, ...prev]);
      setManualForm((prev) => ({
        ...prev,
        finding_code: '',
        title: '',
        description: '',
        source_page: '',
        source_excerpt: '',
      }));
      notify({
        type: 'success',
        title: 'Finding added to review queue',
        message: `${created.finding_code} created in PENDING_REVIEW.`,
      });
    } catch (err) {
      notify({
        type: 'error',
        title: 'Create finding failed',
        message: extractApiError(err),
      });
    } finally {
      setSubmittingManual(false);
    }
  };

  const requestDecision = (finding, decision) => {
    if (!reviewerName.trim()) {
      notify({
        type: 'warning',
        title: 'Reviewer identity required',
        message: 'Enter your reviewer name before approving or rejecting a finding.',
      });
      return;
    }
    setPendingDecision({ finding, decision });
  };

  const executeDecision = async () => {
    if (!pendingDecision) return;
    const { finding, decision } = pendingDecision;
    setDeciding(true);
    try {
      const updated = await auditsApi.decideFinding(finding.id, {
        decision,
        validated_by: reviewerName.trim(),
      });
      setFindings((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item))
      );
      notify({
        type: 'success',
        title: `Finding ${decision.toLowerCase()}`,
        message:
          decision === 'VALIDATED'
            ? `${updated.finding_code} validated by ${updated.validated_by} and queued for Hindsight memory.`
            : `${updated.finding_code} rejected and closed without Hindsight retention.`,
      });
      setPendingDecision(null);
    } catch (err) {
      notify({
        type: 'error',
        title: 'Review decision failed',
        message: extractApiError(err),
      });
    } finally {
      setDeciding(false);
    }
  };

  const reportsById = useMemo(() => {
    const map = {};
    reports.forEach((r) => {
      map[r.id] = r;
    });
    return map;
  }, [reports]);

  const filteredFindings = useMemo(() => {
    if (reviewFilter === 'ALL') return findings;
    return findings.filter((f) => f.review_status === reviewFilter);
  }, [findings, reviewFilter]);

  if (loading) return <LoadingState label="Loading audit reports & findings..." />;
  if (error) return <ErrorState message={error} onRetry={loadAll} />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">
          Audit Findings &amp; Human Review Queue
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          AI-extracted findings always enter PENDING_REVIEW and require explicit human approval or rejection with verified document evidence.
        </p>
      </div>

      {/* Audit Reports + AI Extraction */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <form
          onSubmit={handleCreateReport}
          className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-5 dark:border-slate-800 dark:bg-slate-900"
        >
          <h2 className="text-base font-semibold">Create Audit Report</h2>
          <input
            required
            placeholder="Audit Report Title"
            value={reportForm.title}
            onChange={(e) =>
              setReportForm({ ...reportForm, title: e.target.value })
            }
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
          />
          <div className="grid grid-cols-2 gap-2">
            <input
              required
              placeholder="Auditor Name"
              value={reportForm.auditor_name}
              onChange={(e) =>
                setReportForm({ ...reportForm, auditor_name: e.target.value })
              }
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <input
              type="date"
              required
              value={reportForm.audit_date}
              onChange={(e) =>
                setReportForm({ ...reportForm, audit_date: e.target.value })
              }
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <select
              value={reportForm.document_id}
              onChange={(e) =>
                setReportForm({ ...reportForm, document_id: e.target.value })
              }
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="">Source PDF (for AI extraction)</option>
              {Object.values(documentsById).map(({ document }) => (
                <option key={document.id} value={document.id}>
                  #{document.id} {document.file_name}
                </option>
              ))}
            </select>
            <select
              value={reportForm.framework_id}
              onChange={(e) =>
                setReportForm({ ...reportForm, framework_id: e.target.value })
              }
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="">Framework (optional)</option>
              {frameworks.map((fw) => (
                <option key={fw.id} value={fw.id}>
                  {fw.code}
                </option>
              ))}
            </select>
          </div>
          <button
            type="submit"
            disabled={submittingReport}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <Plus className="h-4 w-4" />
            {submittingReport ? 'Creating...' : 'Create Audit Report'}
          </button>
        </form>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-7 dark:border-slate-800 dark:bg-slate-900">
          <h2 className="mb-3 text-base font-semibold">
            Audit Reports ({reports.length})
          </h2>
          {reports.length === 0 ? (
            <EmptyState
              title="No audit reports yet"
              description="Create an audit report linked to an uploaded PDF to extract findings."
            />
          ) : (
            <div className="max-h-64 space-y-2.5 overflow-y-auto pr-1">
              {reports.map((rep) => {
                const docEntry = rep.document_id
                  ? documentsById[rep.document_id]
                  : null;
                return (
                  <div
                    key={rep.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 p-3 dark:border-slate-800"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-sm">{rep.title}</span>
                        <StatusBadge value={rep.processing_status} />
                      </div>
                      <p className="mt-0.5 text-xs text-slate-500">
                        Auditor: {rep.auditor_name} &bull; {rep.audit_date}
                        {docEntry ? ` • PDF: ${docEntry.document.file_name}` : ''}
                      </p>
                    </div>
                    <button
                      type="button"
                      disabled={extractingId === rep.id || !rep.document_id}
                      onClick={() => handleExtract(rep.id)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-50 px-3 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300"
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      {extractingId === rep.id
                        ? 'Extracting...'
                        : rep.processing_status === 'EXTRACTED'
                        ? 'Load AI Findings'
                        : 'Extract AI Findings'}
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Reviewer Identity + Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-2">
          {REVIEW_FILTERS.map((status) => (
            <button
              key={status}
              type="button"
              onClick={() => setReviewFilter(status)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                reviewFilter === status
                  ? 'bg-indigo-600 text-white'
                  : 'border border-slate-200 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800'
              }`}
            >
              {status}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <label className="text-xs font-medium text-slate-600 dark:text-slate-300">
            Reviewer Name:
          </label>
          <input
            type="text"
            placeholder="e.g. Compliance Lead"
            value={reviewerName}
            onChange={(e) => setReviewerName(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-800"
          />
        </div>
      </div>

      {/* Findings List */}
      {filteredFindings.length === 0 ? (
        <EmptyState
          title={`No ${reviewFilter === 'ALL' ? '' : reviewFilter} findings found`}
          description="Extract AI findings from an audit report or log a manual candidate finding below."
        />
      ) : (
        <div className="space-y-4">
          {filteredFindings.map((finding) => {
            const report = reportsById[finding.audit_report_id];
            const docEntry =
              report?.document_id ? documentsById[report.document_id] : null;
            const matchingPage = docEntry?.pages?.find(
              (p) => p.page_number === finding.source_page
            );
            const isExpanded = expandedEvidenceId === finding.id;

            return (
              <div
                key={finding.id}
                className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <FileSearch className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
                      <span className="font-mono text-xs font-bold text-indigo-600 dark:text-indigo-400">
                        {finding.finding_code}
                      </span>
                      <StatusBadge value={finding.severity} />
                      <StatusBadge value={finding.review_status} />
                      <StatusBadge value={finding.status} />
                      {finding.extracted_by_ai && (
                        <span className="rounded bg-purple-100 px-2 py-0.5 text-xs font-medium text-purple-800 dark:bg-purple-950 dark:text-purple-300">
                          AI Extracted
                        </span>
                      )}
                    </div>
                    <h3 className="mt-2 text-base font-semibold">
                      {finding.title}
                    </h3>
                  </div>

                  {finding.review_status === 'PENDING_REVIEW' && (
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => requestDecision(finding, 'VALIDATED')}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Approve
                      </button>
                      <button
                        type="button"
                        onClick={() => requestDecision(finding, 'REJECTED')}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-700"
                      >
                        <XCircle className="h-3.5 w-3.5" />
                        Reject
                      </button>
                    </div>
                  )}
                </div>

                <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
                  {finding.description}
                </p>

                {/* Supporting Citation & Evidence before approval */}
                <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/60">
                  <div className="flex flex-wrap items-center justify-between gap-2 font-medium text-slate-700 dark:text-slate-300">
                    <span>
                      Report #{finding.audit_report_id}
                      {report ? ` (${report.title})` : ''}
                      {docEntry ? ` • Source PDF: ${docEntry.document.file_name}` : ''}
                      {finding.source_page ? ` • Page ${finding.source_page}` : ''}
                    </span>
                    {matchingPage && (
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedEvidenceId(isExpanded ? null : finding.id)
                        }
                        className="text-indigo-600 hover:underline dark:text-indigo-400"
                      >
                        {isExpanded ? 'Hide full page text' : 'Inspect full page text'}
                      </button>
                    )}
                  </div>
                  {finding.source_excerpt ? (
                    <blockquote className="mt-2 border-l-2 border-indigo-400 pl-3 italic text-slate-600 dark:text-slate-300">
                      &ldquo;{finding.source_excerpt}&rdquo;
                    </blockquote>
                  ) : (
                    <p className="mt-1 text-amber-700 dark:text-amber-400">
                      No exact source excerpt attached.
                    </p>
                  )}
                  {isExpanded && matchingPage && (
                    <pre className="mt-3 max-h-48 overflow-y-auto whitespace-pre-wrap rounded border border-slate-200 bg-white p-3 font-sans text-xs dark:border-slate-800 dark:bg-slate-900">
                      {matchingPage.text}
                    </pre>
                  )}
                </div>

                {finding.validated_by && (
                  <p className="mt-2 text-xs text-slate-500">
                    Reviewed by {finding.validated_by}
                    {finding.validated_at
                      ? ` on ${new Date(finding.validated_at).toLocaleString()}`
                      : ''}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Manual Finding Form */}
      {reports.length > 0 && (
        <form
          onSubmit={handleCreateManualFinding}
          className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
        >
          <h3 className="text-sm font-semibold">
            Log Manual Candidate Finding (Starts in PENDING_REVIEW)
          </h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
            <select
              value={manualForm.report_id}
              onChange={(e) =>
                setManualForm({ ...manualForm, report_id: e.target.value })
              }
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            >
              {reports.map((r) => (
                <option key={r.id} value={r.id}>
                  Report #{r.id}: {r.title}
                </option>
              ))}
            </select>
            <input
              required
              placeholder="Finding Code (e.g. FND-001)"
              value={manualForm.finding_code}
              onChange={(e) =>
                setManualForm({ ...manualForm, finding_code: e.target.value })
              }
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <select
              value={manualForm.severity}
              onChange={(e) =>
                setManualForm({ ...manualForm, severity: e.target.value })
              }
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            >
              {['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'OBSERVATION'].map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
            <select
              value={manualForm.control_id}
              onChange={(e) =>
                setManualForm({ ...manualForm, control_id: e.target.value })
              }
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="">Control (optional)</option>
              {controls.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.control_code}
                </option>
              ))}
            </select>
          </div>
          <input
            required
            placeholder="Finding Title"
            value={manualForm.title}
            onChange={(e) =>
              setManualForm({ ...manualForm, title: e.target.value })
            }
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
          />
          <textarea
            required
            rows={2}
            placeholder="Finding description..."
            value={manualForm.description}
            onChange={(e) =>
              setManualForm({ ...manualForm, description: e.target.value })
            }
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
          />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <input
              type="number"
              min={1}
              placeholder="Source Page (optional)"
              value={manualForm.source_page}
              onChange={(e) =>
                setManualForm({ ...manualForm, source_page: e.target.value })
              }
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
            <input
              placeholder="Source Excerpt (optional)"
              value={manualForm.source_excerpt}
              onChange={(e) =>
                setManualForm({ ...manualForm, source_excerpt: e.target.value })
              }
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm sm:col-span-2 dark:border-slate-700 dark:bg-slate-800"
            />
          </div>
          <button
            type="submit"
            disabled={submittingManual}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <Plus className="h-4 w-4" />
            {submittingManual ? 'Adding...' : 'Add Candidate Finding'}
          </button>
        </form>
      )}

      <ConfirmDialog
        open={Boolean(pendingDecision)}
        title={
          pendingDecision?.decision === 'VALIDATED'
            ? 'Approve & Validate Finding?'
            : 'Reject Candidate Finding?'
        }
        message={
          pendingDecision?.decision === 'VALIDATED'
            ? `Confirm approval of ${pendingDecision?.finding.finding_code} as "${reviewerName.trim()}". Validated findings become authoritative MySQL records and are synced to Hindsight organizational memory.`
            : `Confirm rejection of ${pendingDecision?.finding.finding_code} as "${reviewerName.trim()}". Rejected findings are closed and never retained in Hindsight memory.`
        }
        confirmLabel={
          pendingDecision?.decision === 'VALIDATED'
            ? 'Approve Finding'
            : 'Reject Finding'
        }
        variant={pendingDecision?.decision === 'REJECTED' ? 'danger' : 'primary'}
        busy={deciding}
        onConfirm={executeDecision}
        onCancel={() => setPendingDecision(null)}
      />
    </div>
  );
}
