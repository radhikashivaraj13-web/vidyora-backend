export default function Sidebar({ user, onLogout }) {
  const isTeacher = user.role === "teacher";

  return (
    <aside className="sidebar">
      <a className="brand-link" href="#" onClick={(event) => event.preventDefault()}>
        <span className="brand-lockup" aria-label="VIDYORA — Learn. Explore. Understand.">
          <span className="brand-mark" aria-hidden="true">V</span>
          <span className="brand-wordmark">
            <strong>VIDYORA</strong>
          </span>
        </span>
      </a>

      <div className="workspace-badge">
        <span className={`workspace-dot${isTeacher ? " teacher-dot" : ""}`} />
        <span>{isTeacher ? "Teacher dashboard" : "Student learning space"}</span>
      </div>

      <div className="account-panel">
        <span className="account-avatar" aria-hidden="true">
          {user.full_name.trim().charAt(0).toUpperCase()}
        </span>
        <span className="account-details">
          <strong>{user.full_name}</strong>
          <small>{user.email}</small>
        </span>
      </div>
      <button className="signout-button" type="button" onClick={onLogout}>
        <span aria-hidden="true">↪</span> Sign out
      </button>
    </aside>
  );
}
