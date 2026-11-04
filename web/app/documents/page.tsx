"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";

import AppShell from "@/components/AppShell";
import {
  api,
  ApiError,
  READABLE_CATEGORIES,
  UPLOAD_ROLES,
  type Category,
  type DocumentItem,
  type Role,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";

const POLL_MS = 2000;

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function UploadForm({ role, onUploaded }: { role: Role; onUploaded: () => void }) {
  const categories = READABLE_CATEGORIES[role];

  const [file, setFile] = useState<File | null>(null);
  const [category, setCategory] = useState<Category>(categories[0]);
  const [title, setTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file) return;

    const form = event.currentTarget;
    setError(null);
    setBusy(true);

    try {
      await api.uploadDocument(file, category, title);
      setFile(null);
      setTitle("");
      form.reset();
      onUploaded();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Upload failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card stack" onSubmit={submit}>
      <h2>Upload a document</h2>
      <p className="muted">PDF, Word, text, Markdown or CSV. It is indexed in the background.</p>

      {error && (
        <div className="alert error" role="alert">
          {error}
        </div>
      )}

      <label>
        File
        <input
          type="file"
          required
          accept=".pdf,.docx,.txt,.md,.csv"
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
        />
      </label>

      <div className="row">
        <label>
          Category
          <select value={category} onChange={(event) => setCategory(event.target.value as Category)}>
            {categories.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </label>

        <label style={{ flex: 1 }}>
          Title (optional)
          <input
            value={title}
            maxLength={255}
            placeholder="Defaults to the file name"
            onChange={(event) => setTitle(event.target.value)}
          />
        </label>
      </div>

      <div>
        <button type="submit" disabled={busy || !file}>
          {busy ? "Uploading..." : "Upload"}
        </button>
      </div>
    </form>
  );
}

function DocumentTable({
  documents,
  userId,
  role,
  onChanged,
  onError,
}: {
  documents: DocumentItem[];
  userId: number;
  role: Role;
  onChanged: () => void;
  onError: (message: string) => void;
}) {
  async function run(action: () => Promise<unknown>) {
    try {
      await action();
      onChanged();
    } catch (caught) {
      onError(caught instanceof ApiError ? caught.message : "Something went wrong.");
    }
  }

  if (documents.length === 0) {
    return <div className="card muted">No documents yet.</div>;
  }

  return (
    <div className="card">
      <table>
        <thead>
          <tr>
            <th>Title</th>
            <th>Category</th>
            <th>Status</th>
            <th className="hide-small">Size</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {documents.map((doc) => {
            const canManage = role === "executive" || doc.uploaded_by_id === userId;
            const inProgress =
              doc.ingestion_status === "pending" || doc.ingestion_status === "processing";

            return (
              <tr key={doc.id}>
                <td>
                  <strong>{doc.title}</strong>
                  <div className="muted">{doc.original_filename}</div>
                  {doc.ingestion_error && (
                    <div className="alert error" style={{ marginTop: "0.4rem" }}>
                      {doc.ingestion_error}
                    </div>
                  )}
                </td>
                <td>
                  <span className="badge">{doc.category}</span>
                </td>
                <td>
                  <span className={`badge ${doc.ingestion_status}`}>{doc.ingestion_status}</span>
                  {doc.ingestion_status === "ready" && (
                    <div className="muted">{doc.chunk_count} chunks</div>
                  )}
                </td>
                <td className="hide-small">{formatSize(doc.file_size_bytes)}</td>
                <td>
                  {canManage && (
                    <div className="row" style={{ justifyContent: "flex-end" }}>
                      <button
                        type="button"
                        className="secondary"
                        disabled={inProgress}
                        onClick={() => void run(() => api.reindexDocument(doc.id))}
                      >
                        Re-index
                      </button>
                      <button
                        type="button"
                        className="danger"
                        onClick={() => {
                          if (window.confirm(`Delete "${doc.title}"? This cannot be undone.`)) {
                            void run(() => api.deleteDocument(doc.id));
                          }
                        }}
                      >
                        Delete
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Documents({ role }: { role: Role }) {
  const { user } = useAuth();
  const [documents, setDocuments] = useState<DocumentItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setDocuments(await api.listDocuments());
      setError(null);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not load documents.");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // While anything is still being indexed, keep checking until it finishes.
  const waiting = documents?.some(
    (doc) => doc.ingestion_status === "pending" || doc.ingestion_status === "processing",
  );

  useEffect(() => {
    if (!waiting) return;

    const timer = window.setInterval(() => void refresh(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [waiting, refresh]);

  return (
    <div className="stack">
      <div>
        <h1>Documents</h1>
        <p className="muted">
          You can see documents in: {READABLE_CATEGORIES[role].join(", ")}.
        </p>
      </div>

      {error && (
        <div className="alert error" role="alert">
          {error}
        </div>
      )}

      {UPLOAD_ROLES.includes(role) && <UploadForm role={role} onUploaded={() => void refresh()} />}

      {documents === null && !error ? (
        <p className="muted">Loading...</p>
      ) : (
        user && (
          <DocumentTable
            documents={documents ?? []}
            userId={user.id}
            role={role}
            onChanged={() => void refresh()}
            onError={setError}
          />
        )
      )}
    </div>
  );
}

export default function DocumentsPage() {
  return <AppShell>{(role) => <Documents role={role as Role} />}</AppShell>;
}
