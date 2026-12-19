import { useCallback, useEffect, useState } from 'react';
import { FileText, Search, Upload } from 'lucide-react';
import { documentsApi, extractApiError } from '../api/client';
import { EmptyState, ErrorState, LoadingState } from '../components/StatePanels';
import StatusBadge from '../components/StatusBadge';
import { useToast } from '../context/ToastContext';

const DOC_TYPES = ['AUDIT_REPORT', 'POLICY', 'REGULATION', 'TEST_EVIDENCE'];

export default function DocumentsPage() {
  const { notify } = useToast();
  const [documents, setDocuments] = useState([]);
  const [selectedDocId, setSelectedDocId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [file, setFile] = useState(null);
  const [docType, setDocType] = useState('AUDIT_REPORT');
  const [isDemoData, setIsDemoData] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const [pageSearch, setPageSearch] = useState('');

  const loadDocuments = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = await documentsApi.listDocuments();
      setDocuments(data);
      if (data.length > 0 && !selectedDocId) {
        setSelectedDocId(data[0].document.id);
      }
    } catch (err) {
      setError(extractApiError(err, 'Failed to load documents.'));
    } finally {
      setLoading(false);
    }
  }, [selectedDocId]);

  useEffect(() => {
    loadDocuments();
  }, [loadDocuments]);

  const handleUpload = async (e) => {
    e.preventDefault();
    setUploadError('');

    if (!file) {
      setUploadError('Please select a PDF file to upload.');
      return;
    }
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      setUploadError('Only PDF documents (.pdf) are accepted.');
      return;
    }

    const formData = new FormData();
    formData.append('file', file);
    formData.append('doc_type', docType);
    formData.append('is_demo_data', String(isDemoData));

    setUploading(true);
    try {
      const created = await documentsApi.uploadDocument(formData);
      setDocuments((prev) => [created, ...prev]);
      setSelectedDocId(created.document.id);
      setFile(null);
      e.target.reset();
      notify({
        type: 'success',
        title: 'Document uploaded & extracted',
        message: `${created.document.file_name} (${created.pages.length} page(s)) saved to MySQL.`,
      });
    } catch (err) {
      const msg = extractApiError(err, 'Upload failed.');
      setUploadError(msg);
      notify({ type: 'error', title: 'Document upload failed', message: msg });
    } finally {
      setUploading(false);
    }
  };

  const selectedEntry = documents.find(
    (item) => item.document.id === selectedDocId
  );

  const filteredPages = (selectedEntry?.pages || []).filter((p) => {
    if (!pageSearch.trim()) return true;
    return p.text.toLowerCase().includes(pageSearch.trim().toLowerCase());
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">
          Document Management
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Upload PDF compliance artifacts, verify SHA-256 checksums, and inspect extracted page-level evidence.
        </p>
      </div>

      {/* Upload Form */}
      <form
        onSubmit={handleUpload}
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
      >
        <h2 className="text-base font-semibold">Upload PDF Document</h2>
        <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-4">
          <div className="md:col-span-2">
            <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300">
              PDF File
            </label>
            <input
              type="file"
              accept=".pdf,application/pdf"
              onChange={(e) => {
                setUploadError('');
                setFile(e.target.files?.[0] || null);
              }}
              className="block w-full rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-sm file:mr-3 file:rounded-md file:border-0 file:bg-indigo-600 file:px-3 file:py-1 file:text-xs file:font-medium file:text-white dark:border-slate-700 dark:bg-slate-800"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300">
              Document Type
            </label>
            <select
              value={docType}
              onChange={(e) => setDocType(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            >
              {DOC_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>

          <div className="flex flex-col justify-end gap-2">
            <label className="inline-flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
              <input
                type="checkbox"
                checked={isDemoData}
                onChange={(e) => setIsDemoData(e.target.checked)}
                className="rounded border-slate-300"
              />
              Mark as demo data
            </label>
            <button
              type="submit"
              disabled={uploading}
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Upload className="h-4 w-4" />
              {uploading ? 'Extracting PDF...' : 'Upload & Extract'}
            </button>
          </div>
        </div>

        {uploadError && (
          <p className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300">
            {uploadError}
          </p>
        )}
      </form>

      {loading ? (
        <LoadingState label="Loading uploaded documents..." />
      ) : error ? (
        <ErrorState message={error} onRetry={loadDocuments} />
      ) : documents.length === 0 ? (
        <EmptyState
          title="No documents uploaded yet"
          description="Upload a PDF above to extract and persist page-by-page text evidence in MySQL."
        />
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Document List */}
          <div className="space-y-3 lg:col-span-5">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-500">
              Uploaded Documents ({documents.length})
            </h2>
            <div className="space-y-2.5">
              {documents.map(({ document, pages }) => {
                const selected = document.id === selectedDocId;
                const extracted = pages.length > 0;
                return (
                  <button
                    key={document.id}
                    type="button"
                    onClick={() => setSelectedDocId(document.id)}
                    className={`w-full rounded-xl border p-4 text-left transition ${
                      selected
                        ? 'border-indigo-500 bg-indigo-50/50 dark:border-indigo-600 dark:bg-indigo-950/30'
                        : 'border-slate-200 bg-white hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <FileText className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400" />
                        <span className="truncate text-sm font-semibold">
                          {document.file_name}
                        </span>
                      </div>
                      <StatusBadge value={extracted ? 'EXTRACTED' : 'UPLOADED'} />
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                      <StatusBadge value={document.doc_type} />
                      <span>{document.page_count} page(s)</span>
                      {document.is_demo_data && <StatusBadge value="DEMO" />}
                    </div>
                    <p className="mt-2 truncate font-mono text-[11px] text-slate-400">
                      SHA-256: {document.sha256_hash}
                    </p>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Page-Level Evidence Viewer */}
          <div className="lg:col-span-7">
            {selectedEntry ? (
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4 dark:border-slate-800">
                  <div>
                    <h2 className="text-base font-semibold">
                      {selectedEntry.document.file_name}
                    </h2>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Document ID #{selectedEntry.document.id} &bull;{' '}
                      {selectedEntry.pages.length} extracted page(s)
                    </p>
                  </div>
                  <div className="relative w-full sm:w-60">
                    <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-400" />
                    <input
                      type="text"
                      value={pageSearch}
                      onChange={(e) => setPageSearch(e.target.value)}
                      placeholder="Filter page text..."
                      className="w-full rounded-lg border border-slate-300 bg-slate-50 py-1.5 pl-8 pr-3 text-xs dark:border-slate-700 dark:bg-slate-800"
                    />
                  </div>
                </div>

                <div className="mt-4 max-h-[600px] space-y-4 overflow-y-auto pr-1">
                  {filteredPages.length === 0 ? (
                    <p className="py-8 text-center text-sm text-slate-500">
                      No pages match your filter.
                    </p>
                  ) : (
                    filteredPages.map((page) => (
                      <div
                        key={page.page_number}
                        className="rounded-lg border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/60"
                      >
                        <div className="mb-2 flex items-center justify-between">
                          <span className="rounded bg-indigo-100 px-2 py-0.5 text-xs font-semibold text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300">
                            Page {page.page_number}
                          </span>
                          <span className="text-xs text-slate-400">
                            {page.text.length} chars
                          </span>
                        </div>
                        <pre className="whitespace-pre-wrap break-words font-sans text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                          {page.text || '(No selectable text found on this page)'}
                        </pre>
                      </div>
                    ))
                  )}
                </div>
              </div>
            ) : (
              <EmptyState title="Select a document" description="Choose a document on the left to inspect its extracted pages." />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
