import { useState } from "react";
import { login, registerAccount } from "../api.js";

function BrandMark() {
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

export default function AuthScreen({
  role,
  initialMode = "login",
  onAuthenticated,
  onBack,
}) {
  const [mode, setMode] = useState(initialMode);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const isRegistering = mode === "register";
  const workspaceName = role === "teacher" ? "teacher" : "student";

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");

    if (isRegistering && password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setLoading(true);
    try {
      const user = isRegistering
        ? await registerAccount({
            full_name: fullName.trim(),
            email: email.trim(),
            password,
            confirm_password: confirmPassword,
            role,
          })
        : await login({ email: email.trim(), password });
      onAuthenticated(user);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="auth-page">
      <header className="auth-topbar">
        <button className="back-link" type="button" onClick={onBack}>
          <span aria-hidden="true">←</span> Back
        </button>
      </header>

      <section className="auth-layout">
        <div className="auth-story">
          <BrandMark />
          <span className="eyebrow">{workspaceName.toUpperCase()} WORKSPACE</span>
          <h1>{isRegistering ? "Create your account." : "Welcome back."}</h1>
          <p>
            {workspaceName === "teacher"
              ? "Manage study materials and support learning."
              : "Ask questions and explore explanations."}
          </p>
        </div>

        <div className="auth-card">
          <div className="auth-card-heading">
            <span className="eyebrow">{workspaceName.toUpperCase()} ACCOUNT</span>
            <h2>{isRegistering ? "Create account" : "Sign in"}</h2>
            <p>
              {isRegistering
                ? `Create a ${workspaceName} account.`
                : "Use your email and password to continue."}
            </p>
          </div>

          <div className="auth-mode-switch" role="tablist" aria-label="Account action">
            <button
              type="button"
              role="tab"
              aria-selected={!isRegistering}
              className={!isRegistering ? "selected" : ""}
              onClick={() => {
                setMode("login");
                setError("");
              }}
            >
              Sign in
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={isRegistering}
              className={isRegistering ? "selected" : ""}
              onClick={() => {
                setMode("register");
                setError("");
              }}
            >
              Register
            </button>
          </div>

          {error && <div className="auth-error" role="alert">{error}</div>}

          <form className="auth-form" onSubmit={handleSubmit}>
            {isRegistering && (
              <label>
                <span>Full name</span>
                <input
                  type="text"
                  name="name"
                  autoComplete="name"
                  value={fullName}
                  onChange={(event) => setFullName(event.target.value)}
                  minLength={2}
                  maxLength={120}
                  required
                  placeholder="Your name"
                />
              </label>
            )}
            <label>
              <span>Email address</span>
              <input
                type="email"
                name="email"
                autoComplete="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                maxLength={254}
                required
                placeholder="you@example.com"
              />
            </label>
            <label>
              <span>Password</span>
              <input
                type="password"
                name="password"
                autoComplete={isRegistering ? "new-password" : "current-password"}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                minLength={isRegistering ? 12 : 1}
                maxLength={128}
                required
                placeholder={isRegistering ? "At least 12 characters" : "Enter your password"}
              />
            </label>
            {isRegistering && (
              <label>
                <span>Confirm password</span>
                <input
                  type="password"
                  name="confirm-password"
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(event) => setConfirmPassword(event.target.value)}
                  minLength={12}
                  maxLength={128}
                  required
                  placeholder="Enter your password again"
                />
              </label>
            )}

            <button className="button button-primary auth-submit" type="submit" disabled={loading}>
              {loading ? (
                <><span className="spinner light" /> {isRegistering ? "Creating account…" : "Signing in…"}</>
              ) : (
                isRegistering ? "Create account" : "Sign in"
              )}
            </button>
          </form>

          <p className="auth-security-note">Passwords are securely hashed.</p>
        </div>
      </section>

      <footer className="auth-footer">
        <span>VIDYORA</span>
      </footer>
    </main>
  );
}
