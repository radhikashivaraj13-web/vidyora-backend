import { useEffect, useState } from "react";
import { getCurrentUser, logout } from "./api.js";
import AuthScreen from "./components/AuthScreen.jsx";
import ChatWorkspace from "./components/ChatWorkspace.jsx";
import Sidebar from "./components/Sidebar.jsx";
import UploadForm from "./components/UploadForm.jsx";

const pageDetails = {
  teacher: {
    eyebrow: "TEACHER",
    title: "Learning materials",
  },
  student: {
    eyebrow: "STUDENT",
    title: "Chat",
  },
};

function BrandLockup() {
  return (
    <span className="brand-lockup" aria-label="VIDYORA — Learn. Explore. Understand.">
      <span className="brand-mark" aria-hidden="true">V</span>
      <span className="brand-wordmark">
        <strong>VIDYORA</strong>
        <small>Learn. Explore. Understand.</small>
      </span>
    </span>
  );
}

function LandingPage({ onSelectRole, error }) {
  return (
    <div className="landing-shell">
      <header className="landing-topbar">
        <a className="landing-brand" href="#" onClick={(event) => event.preventDefault()}>
          <BrandLockup />
        </a>
        <span className="landing-top-note">VIDYORA</span>
      </header>

      <main className="landing-main">
        <div className="landing-intro">
          <span className="eyebrow">VIDYORA</span>
          <h1>Learning, made simple.</h1>
          <p>Choose a workspace.</p>
        </div>
        {error && <div className="landing-error" role="alert">{error}</div>}
        <div className="role-card-grid">
          <button
            className="role-card teacher-role-card"
            type="button"
            onClick={() => onSelectRole("teacher")}
          >
            <span className="role-icon teacher-role-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24">
                <path d="M4 5.5A1.5 1.5 0 0 1 5.5 4H20v15H5.5A1.5 1.5 0 0 0 4 20.5v-15Z" />
                <path d="M4 18.5A1.5 1.5 0 0 1 5.5 17H20M8 8h8M8 11h6" />
              </svg>
            </span>
            <span className="role-card-copy">
              <span className="eyebrow">FOR EDUCATORS</span>
              <strong>Teacher</strong>
              <span>Manage and share study materials.</span>
            </span>
            <span className="role-card-action">
              Teacher sign in <span aria-hidden="true">→</span>
            </span>
          </button>
          <button
            className="role-card student-role-card"
            type="button"
            onClick={() => onSelectRole("student")}
          >
            <span className="role-icon student-role-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24">
                <path d="M20 11.5a7.5 7.5 0 0 1-7.5 7.5 8 8 0 0 1-3.2-.7L4 20l1.5-4.1A7.4 7.4 0 0 1 5 12a7.5 7.5 0 1 1 15 0Z" />
                <path d="M8.5 12h.01M12 12h.01M15.5 12h.01" />
              </svg>
            </span>
            <span className="role-card-copy">
              <span className="eyebrow">FOR LEARNERS</span>
              <strong>Student</strong>
              <span>Ask questions and explore explanations.</span>
            </span>
            <span className="role-card-action">
              Student sign in <span aria-hidden="true">→</span>
            </span>
          </button>
        </div>
      </main>
    </div>
  );
}

function LoadingScreen() {
  return (
    <main className="boot-screen" role="status">
      <span className="brand-mark" aria-hidden="true">V</span>
      <span className="spinner" />
      <p>Loading…</p>
    </main>
  );
}

export default function App() {
  const [user, setUser] = useState(null);
  const [authFlow, setAuthFlow] = useState(null);
  const [initializing, setInitializing] = useState(true);
  const [pageError, setPageError] = useState("");

  useEffect(() => {
    let active = true;
    getCurrentUser()
      .then((currentUser) => {
        if (active) setUser(currentUser);
      })
      .catch((error) => {
        if (!active) return;
        if (error.status !== 401) setPageError(error.message);
      })
      .finally(() => {
        if (active) setInitializing(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleLogout() {
    setPageError("");
    try {
      await logout();
      setUser(null);
      setAuthFlow(null);
    } catch (error) {
      setPageError(error.message);
    }
  }

  function handleAuthenticated(nextUser) {
    setPageError("");
    setUser(nextUser);
    setAuthFlow(null);
  }

  if (initializing) return <LoadingScreen />;

  if (!user && !authFlow) {
    return (
      <LandingPage
        onSelectRole={(role) => setAuthFlow({ role, mode: "login" })}
        error={pageError}
      />
    );
  }

  if (!user && authFlow) {
    return (
      <AuthScreen
        role={authFlow.role}
        initialMode={authFlow.mode}
        onAuthenticated={handleAuthenticated}
        onBack={() => {
          setAuthFlow(null);
          setPageError("");
        }}
      />
    );
  }

  const activePage = user.role;
  const page = pageDetails[activePage];

  return (
    <div className="app-shell">
      <Sidebar user={user} onLogout={handleLogout} />
      <main className="main-content">
        <header className="page-header">
          <div>
            <span className="eyebrow">{page.eyebrow}</span>
            <h1>{page.title}</h1>
          </div>
          <div className="header-decoration" aria-hidden="true">
            <span>π</span><i>＋</i><b>÷</b>
          </div>
        </header>
        {pageError && <div className="landing-error" role="alert">{pageError}</div>}
        {activePage === "teacher" ? (
          <UploadForm />
        ) : (
          <ChatWorkspace user={user} />
        )}
        <footer className="page-footer">
          <span>VIDYORA</span>
        </footer>
      </main>
    </div>
  );
}
