import { useEffect, useRef, useState } from "react";
import { deleteDocument, listDocuments, uploadDocument } from "../api.js";

const MAX_FILE_SIZE = 10 * 1024 * 1024;

export default function UploadForm() {
  const [file, setFile] = useState(null);
  const [status, setStatus] = useState({ type: "", message: "" });
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [documents, setDocuments] = useState([]);
  const [documentsLoading, setDocumentsLoading] = useState(true);
  const [documentsError, setDocumentsError] = useState("");
  const [deletingId, setDeletingId] = useState("");
  const fileInput = useRef(null);

  async function refreshDocuments() {
    setDocumentsLoading(true);
    setDocumentsError("");
    try {
      setDocuments(await listDocuments());
    } catch (error) {
      setDocumentsError(error.message);
    } finally {
      setDocumentsLoading(false);
    }
  }

  useEffect(() => {
    refreshDocuments();
  }, []);

  function chooseFile(nextFile) {
    setStatus({ type: "", message: "" });
    setResult(null);
    if (!nextFile) {
      setFile(null);
      return;
    }
    if (!nextFile.name.toLowerCase().endsWith(".pdf")) {
      setFile(null);
      setStatus({ type: "error", message: "Choose a PDF file to upload." });
      return;
    }
    if (nextFile.size > MAX_FILE_SIZE) {
      setFile(null);
      setStatus({ type: "error", message: "This PDF is larger than the 10 MiB limit." });
      return;
    }
    setFile(nextFile);
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (!file || loading) return;
    setStatus({ type: "", message: "" });
    setResult(null);
    setLoading(true);
    try {
      const response = await uploadDocument(file);
      setResult(response);
      setStatus({
        type: "success",
        message:
          response.upload_status === "duplicate"
            ? "This PDF is already in your library. Its existing notes are ready to use."
            : "Your study material is saved and ready for students.",
      });
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
      await refreshDocuments();
    } catch (error) {
      setStatus({ type: "error", message: error.message });
    } finally {
      setLoading(false);
    }
  }

  async function handleDelete(document) {
    const confirmed = window.confirm(
      `Delete "${document.original_filename}" and its searchable notes?`,
    );
    if (!confirmed) return;

    setDeletingId(document.document_id);
    setDocumentsError("");
    try {
      await deleteDocument(document.document_id);
      setDocuments((current) =>
        current.filter((item) => item.document_id !== document.document_id),
      );
      setStatus({
        type: "success",
        message: `"${document.original_filename}" and its indexed notes were deleted.`,
      });
      setResult(null);
    } catch (error) {
      setDocumentsError(error.message);
    } finally {
      setDeletingId("");
    }
  }

  return (
    <div className="teacher-layout">
      <section className="panel upload-panel">
        <div className="panel-heading">
          <div>
            <span className="eyebrow">DOCUMENTS</span>
            <h2>Upload materials</h2>
          </div>
          <span className="heading-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <path d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5M5 14.5v4A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5v-4" />
            </svg>
          </span>
        </div>

        <form className="upload-form" onSubmit={handleSubmit}>
          <label className="field-label" htmlFor="study-file">PDF study material</label>
          <button
            className={`drop-zone${file ? " has-file" : ""}`}
            type="button"
            onClick={() => fileInput.current?.click()}
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault();
              chooseFile(event.dataTransfer.files[0]);
            }}
          >
            <span className="file-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24">
                <path d="M7 3.75h6l4.25 4.5v12H7a2 2 0 0 1-2-2v-12a2.5 2.5 0 0 1 2-2.5Z" />
                <path d="M13 4v5h4M8 14h6m-6 3h6" />
              </svg>
            </span>
            <span className="drop-copy">
              <strong>{file ? file.name : "Choose a file or drag it here"}</strong>
              <small>{file ? `${(file.size / (1024 * 1024)).toFixed(2)} MiB` : "PDF only · Up to 10 MiB"}</small>
            </span>
            <span className="browse-button">Browse files</span>
          </button>
          <input
            ref={fileInput}
            id="study-file"
            className="visually-hidden"
            type="file"
            accept=".pdf,application/pdf"
            onChange={(event) => chooseFile(event.target.files[0])}
          />

          {status.message && (
            <div className={`form-alert ${status.type}`} role={status.type === "error" ? "alert" : "status"}>
              <span aria-hidden="true">{status.type === "success" ? "✓" : "!"}</span>
              <p>{status.message}</p>
            </div>
          )}

          {result && (
            <div className="upload-result">
              <div className="result-title">
                <span className="result-check" aria-hidden="true">✓</span>
                <div>
                  <strong>{result.original_filename}</strong>
                  <small>{result.page_count} {result.page_count === 1 ? "page" : "pages"} processed</small>
                </div>
              </div>
              <div className="result-stats">
                <span><strong>{result.generated_chunks}</strong> text chunks</span>
                <span><strong>{result.stored_embeddings}</strong> searchable sections</span>
              </div>
            </div>
          )}

          <button className="button button-primary upload-submit" type="submit" disabled={!file || loading}>
            {loading ? <><span className="spinner" /> Saving material…</> : "Add to shared library"}
          </button>
          <p className="privacy-note">PDF files only · Maximum size 10 MiB</p>
        </form>
      </section>

      <section className="panel library-panel" aria-labelledby="library-title">
        <div className="library-heading">
          <div>
            <span className="eyebrow">LIBRARY</span>
            <h2 id="library-title">Uploaded documents</h2>
          </div>
          <button
            className="button button-secondary refresh-button"
            type="button"
            onClick={refreshDocuments}
            disabled={documentsLoading}
            aria-label="Refresh uploaded documents"
          >
            {documentsLoading ? <span className="spinner" /> : "Refresh"}
          </button>
        </div>

        {documentsError && (
          <div className="library-error" role="alert">
            <span aria-hidden="true">!</span>
            <p>{documentsError}</p>
          </div>
        )}

        {documentsLoading ? (
          <div className="library-state" role="status">
            <span className="spinner" /> Loading saved documents…
          </div>
        ) : documents.length === 0 ? (
          <div className="library-empty">
            <span className="empty-file-icon" aria-hidden="true">PDF</span>
            <strong>No documents yet</strong>
            <p>Uploaded documents appear here.</p>
          </div>
        ) : (
          <ul className="document-list">
            {documents.map((document) => (
              <li className="document-card" key={document.document_id}>
                <span className="document-file-icon" aria-hidden="true">PDF</span>
                <div className="document-info">
                  <strong title={document.original_filename}>{document.original_filename}</strong>
                  <small>
                    {document.page_count} {document.page_count === 1 ? "page" : "pages"}
                    <span aria-hidden="true"> · </span>
                    {document.chunk_count} indexed sections
                  </small>
                </div>
                <button
                  className="delete-document-button"
                  type="button"
                  onClick={() => handleDelete(document)}
                  disabled={deletingId === document.document_id}
                  aria-label={`Delete ${document.original_filename}`}
                >
                  {deletingId === document.document_id ? <span className="spinner" /> : "Delete"}
                </button>
              </li>
            ))}
          </ul>
        )}
        <p className="library-note">Duplicate PDFs are detected automatically.</p>
      </section>
    </div>
  );
}
