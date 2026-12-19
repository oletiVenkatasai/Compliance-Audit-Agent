import { useEffect, useState } from 'react';
import {
  AlertCircle,
  Brain,
  Database,
  FileText,
  Loader2,
  Send,
  X,
} from 'lucide-react';
import { chatApi, documentsApi, extractApiError } from '../api/client';
import { EmptyState } from '../components/StatePanels';
import StatusBadge from '../components/StatusBadge';
import { useToast } from '../context/ToastContext';

export default function ChatPage() {
  const { notify } = useToast();
  const [question, setQuestion] = useState('');
  const [includeHindsight, setIncludeHindsight] = useState(true);
  const [sending, setSending] = useState(false);
  const [messages, setMessages] = useState([]);
  const [documentsById, setDocumentsById] = useState({});
  const [inspectedCitation, setInspectedCitation] = useState(null);

  useEffect(() => {
    documentsApi
      .listDocuments()
      .then((list) => {
        const map = {};
        list.forEach((entry) => {
          map[entry.document.id] = entry;
        });
        setDocumentsById(map);
      })
      .catch(() => {
        // Non-fatal: citation page previews only enrich if documents load
      });
  }, []);

  const handleSubmit = async (e) => {
    e.preventDefault();
    const trimmed = question.trim();
    if (!trimmed || sending) return;

    const userMsg = { id: Date.now(), role: 'user', text: trimmed };
    setMessages((prev) => [...prev, userMsg]);
    setQuestion('');
    setSending(true);

    try {
      const response = await chatApi.askComplianceChat({
        question: trimmed,
        include_hindsight: includeHindsight,
      });
      setMessages((prev) => [
        ...prev,
        { id: Date.now() + 1, role: 'assistant', payload: response },
      ]);
    } catch (err) {
      const msg = extractApiError(err, 'Compliance chat request failed.');
      notify({ type: 'error', title: 'Chat failed', message: msg });
      setMessages((prev) => [
        ...prev,
        { id: Date.now() + 1, role: 'error', text: msg },
      ]);
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">
            AI Compliance Chat
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Grounded Q&amp;A citing verified MySQL records and PDF DocumentPage evidence, with explicit missing/conflicting/uncertain disclosures.
          </p>
        </div>
        <label className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium dark:border-slate-800 dark:bg-slate-900">
          <input
            type="checkbox"
            checked={includeHindsight}
            onChange={(e) => setIncludeHindsight(e.target.checked)}
          />
          Include non-authoritative Hindsight context
        </label>
      </div>

      {/* Conversation History */}
      <div className="space-y-4">
        {messages.length === 0 ? (
          <EmptyState
            title="Ask a grounded compliance question"
            description="Examples: 'Which active requirements lack mapped controls?', 'Summarize open findings and overdue remediations', or 'What does our access policy require?'"
          />
        ) : (
          messages.map((msg) => {
            if (msg.role === 'user') {
              return (
                <div key={msg.id} className="flex justify-end">
                  <div className="max-w-2xl rounded-2xl bg-indigo-600 px-4 py-3 text-sm text-white shadow-sm">
                    {msg.text}
                  </div>
                </div>
              );
            }

            if (msg.role === 'error') {
              return (
                <div
                  key={msg.id}
                  className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-200"
                >
                  {msg.text}
                </div>
              );
            }

            const data = msg.payload;
            return (
              <div
                key={msg.id}
                className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="inline-flex items-center gap-1 rounded-md bg-emerald-100 px-2 py-0.5 font-medium text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                    <Database className="h-3 w-3" />
                    Grounded in MySQL
                  </span>
                  <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                    {data.used_llm
                      ? 'Synthesized by Groq LLM'
                      : 'Deterministic MySQL Summary'}
                  </span>
                </div>

                <pre className="whitespace-pre-wrap break-words font-sans text-sm leading-relaxed text-slate-800 dark:text-slate-100">
                  {data.answer}
                </pre>

                {/* Verifiable Citations */}
                <div>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                    Verifiable Evidence Citations ({data.citations?.length || 0})
                  </h3>
                  {!data.citations || data.citations.length === 0 ? (
                    <p className="text-xs text-slate-400">
                      No matching MySQL or document citations available.
                    </p>
                  ) : (
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {data.citations.map((cite, idx) => {
                        const docEntry = cite.document_id
                          ? documentsById[cite.document_id]
                          : null;
                        return (
                          <button
                            key={`${cite.source_type}-${cite.record_id}-${idx}`}
                            type="button"
                            onClick={() => setInspectedCitation(cite)}
                            className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-left text-xs transition hover:border-indigo-400 dark:border-slate-800 dark:bg-slate-950/60 dark:hover:border-indigo-600"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-1">
                              <span className="font-mono font-bold text-indigo-600 dark:text-indigo-400">
                                {cite.identifier}
                              </span>
                              <span className="text-[11px] text-slate-400">
                                {cite.source_type}#{cite.record_id}
                              </span>
                            </div>
                            {(docEntry || cite.document_id || cite.page_number) && (
                              <p className="mt-1 flex items-center gap-1 font-medium text-slate-700 dark:text-slate-300">
                                <FileText className="h-3 w-3 shrink-0" />
                                {docEntry
                                  ? docEntry.document.file_name
                                  : `Document #${cite.document_id}`}
                                {cite.page_number ? ` — Page ${cite.page_number}` : ''}
                              </p>
                            )}
                            {cite.excerpt && (
                              <p className="mt-1 line-clamp-2 text-slate-500 dark:text-slate-400">
                                {cite.excerpt}
                              </p>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>

                {/* Missing, Conflicting & Uncertain Evidence */}
                {data.missing_conflicting_uncertain?.length > 0 && (
                  <div className="rounded-lg border border-amber-200 bg-amber-50/60 p-3.5 dark:border-amber-900 dark:bg-amber-950/20">
                    <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-amber-900 dark:text-amber-300">
                      <AlertCircle className="h-4 w-4" />
                      Missing, Conflicting &amp; Uncertain Evidence (
                      {data.missing_conflicting_uncertain.length})
                    </div>
                    <div className="space-y-1.5 text-xs">
                      {data.missing_conflicting_uncertain.map((u, idx) => (
                        <div key={idx} className="flex flex-wrap items-start gap-2">
                          <StatusBadge value={u.category} />
                          <span className="flex-1 text-slate-700 dark:text-slate-300">
                            {u.detail}
                          </span>
                          <span className="font-mono text-[11px] text-slate-400">
                            {u.source_ref}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Separate Non-Authoritative Hindsight Historical Context */}
                {data.historical_memory_context?.length > 0 && (
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5 dark:border-slate-800 dark:bg-slate-950/50">
                    <div className="mb-2 flex items-center justify-between gap-2 text-xs">
                      <span className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-200">
                        <Brain className="h-4 w-4 text-purple-500" />
                        Hindsight Historical Context
                      </span>
                      <span className="rounded bg-purple-100 px-2 py-0.5 font-semibold text-purple-800 dark:bg-purple-950 dark:text-purple-300">
                        Non-Authoritative Memory
                      </span>
                    </div>
                    <ul className="list-disc space-y-1 pl-4 text-xs text-slate-600 dark:text-slate-300">
                      {data.historical_memory_context.map((mem, idx) => (
                        <li key={idx}>{mem.text}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Question Input */}
      <form
        onSubmit={handleSubmit}
        className="sticky bottom-4 flex items-center gap-2 rounded-xl border border-slate-200 bg-white p-3 shadow-lg dark:border-slate-800 dark:bg-slate-900"
      >
        <input
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about requirements, controls, audit findings, policies, or gaps..."
          className="flex-1 bg-transparent px-2 py-1.5 text-sm outline-none"
        />
        <button
          type="submit"
          disabled={sending || !question.trim()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {sending ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Send className="h-4 w-4" />
          )}
          Ask
        </button>
      </form>

      {/* Citation Inspector Modal */}
      {inspectedCitation && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="flex max-h-[85vh] w-full max-w-2xl flex-col rounded-xl border border-slate-200 bg-white shadow-xl dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4 dark:border-slate-800">
              <div>
                <h2 className="text-base font-semibold">
                  Citation: {inspectedCitation.identifier}
                </h2>
                <p className="text-xs text-slate-500">
                  {inspectedCitation.source_type}#{inspectedCitation.record_id}
                  {inspectedCitation.document_id
                    ? ` • Document #${inspectedCitation.document_id}`
                    : ''}
                  {inspectedCitation.page_number
                    ? ` • Page ${inspectedCitation.page_number}`
                    : ''}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setInspectedCitation(null)}
                className="rounded p-1 text-slate-400 hover:text-slate-600"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="space-y-4 overflow-y-auto p-6 text-sm">
              {inspectedCitation.excerpt && (
                <div>
                  <h3 className="mb-1 text-xs font-semibold uppercase text-slate-500">
                    Cited Excerpt
                  </h3>
                  <pre className="whitespace-pre-wrap rounded-lg border border-slate-200 bg-slate-50 p-3 font-sans text-xs dark:border-slate-800 dark:bg-slate-950/60">
                    {inspectedCitation.excerpt}
                  </pre>
                </div>
              )}
              {inspectedCitation.document_id &&
                documentsById[inspectedCitation.document_id] && (
                  <div>
                    <h3 className="mb-1 text-xs font-semibold uppercase text-slate-500">
                      Source PDF:{' '}
                      {documentsById[inspectedCitation.document_id].document.file_name}
                    </h3>
                    {(() => {
                      const pages =
                        documentsById[inspectedCitation.document_id].pages || [];
                      const target = inspectedCitation.page_number
                        ? pages.filter(
                            (p) => p.page_number === inspectedCitation.page_number
                          )
                        : pages.slice(0, 3);
                      return target.map((p) => (
                        <div
                          key={p.page_number}
                          className="mt-2 rounded-lg border border-slate-200 p-3 dark:border-slate-800"
                        >
                          <span className="mb-1 inline-block rounded bg-indigo-100 px-2 py-0.5 text-xs font-semibold text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300">
                            Page {p.page_number}
                          </span>
                          <pre className="whitespace-pre-wrap font-sans text-xs text-slate-700 dark:text-slate-300">
                            {p.text}
                          </pre>
                        </div>
                      ));
                    })()}
                  </div>
                )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
