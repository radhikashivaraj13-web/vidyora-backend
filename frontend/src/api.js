const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/+$/, "");

async function getErrorMessage(response) {
  let payload;
  try {
    payload = await response.json();
  } catch {
    return `The server returned an unexpected response (${response.status}).`;
  }

  if (typeof payload?.detail === "string") {
    return payload.detail;
  }
  if (Array.isArray(payload?.detail)) {
    return payload.detail
      .map((item) => item.msg)
      .filter(Boolean)
      .join(" ");
  }
  return `Request failed (${response.status}). Please try again.`;
}

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      credentials: "include",
      ...options,
    });
  } catch {
    throw new Error(
      "Could not reach VIDYORA. Check that the backend is running at http://localhost:8000.",
    );
  }

  if (!response.ok) {
    const error = new Error(await getErrorMessage(response));
    error.status = response.status;
    throw error;
  }

  if (response.status === 204) {
    return null;
  }

  try {
    return await response.json();
  } catch {
    throw new Error("The server response could not be read. Please try again.");
  }
}

export function getCurrentUser() {
  return request("/auth/me");
}

export function registerAccount(payload) {
  return request("/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function login(payload) {
  return request("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function logout() {
  return request("/auth/logout", { method: "POST" });
}

export function listDocuments() {
  return request("/documents");
}

export function deleteDocument(documentId) {
  return request(`/documents/${encodeURIComponent(documentId)}`, {
    method: "DELETE",
  });
}

export function uploadDocument(file) {
  const formData = new FormData();
  formData.append("file", file);

  return request("/documents/upload", {
    method: "POST",
    body: formData,
  });
}

export function askQuestion(payload) {
  return request("/chat/ask", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

export function listConversations() {
  return request("/chat/conversations");
}

export function getConversation(conversationId) {
  return request(`/chat/conversations/${encodeURIComponent(conversationId)}`);
}
