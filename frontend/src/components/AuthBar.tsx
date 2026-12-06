import { useEffect, useRef, useState, type FormEvent } from "react";
import { checkAuth, getBasicAuthUsername, setBasicAuth } from "../api/client";
import { API_BASE_URL } from "../config";

interface AuthBarProps {
  authenticated: boolean | null;
  onAuthChange: (authenticated: boolean) => void;
  mode: "header" | "login-card";
}

function getCookie(name: string): string | null {
  const prefix = `${name}=`;
  for (const part of document.cookie.split(";")) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

function UserIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M12 12a4.5 4.5 0 1 0-4.5-4.5A4.5 4.5 0 0 0 12 12Zm0 2.25c-4.14 0-7.5 2.02-7.5 4.5V20h15v-1.25c0-2.48-3.36-4.5-7.5-4.5Z" />
    </svg>
  );
}

function ChevronDownIcon() {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <polyline points="6 9 12 15 18 9" />
    </svg>
  );
}

export function AuthBar({ authenticated, onAuthChange, mode }: AuthBarProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [checking, setChecking] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  async function verifySession() {
    setChecking(true);
    setError(null);
    try {
      const ok = await checkAuth();
      onAuthChange(ok);
      return ok;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reach API.");
      onAuthChange(false);
      return false;
    } finally {
      setChecking(false);
    }
  }

  useEffect(() => {
    if (mode === "header") {
      void verifySession();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode]);

  useEffect(() => {
    if (!menuOpen) return;
    function handleOutsideClick(e: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    }
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setMenuOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleOutsideClick);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [menuOpen]);

  async function handleLogin(e: FormEvent) {
    e.preventDefault();
    if (!username.trim() || !password) {
      setError("Enter both username and password.");
      return;
    }
    setBasicAuth({ username: username.trim(), password });
    const ok = await verifySession();
    if (!ok) {
      setBasicAuth(null);
      setError("Invalid credentials or API rejected authentication.");
    } else {
      setPassword("");
    }
  }

  async function handleLogout() {
    setMenuOpen(false);
    setBasicAuth(null);
    setUsername("");
    setPassword("");
    const csrfToken = getCookie("csrftoken");
    if (csrfToken) {
      try {
        await fetch(`${API_BASE_URL}/admin/logout/`, {
          method: "POST",
          credentials: "include",
          headers: { "X-CSRFToken": csrfToken },
        });
      } catch {
        // Ignore if session logout endpoint is unavailable cross-origin.
      }
    }
    await verifySession();
  }

  const activeBasicUser = getBasicAuthUsername();
  const displayName = activeBasicUser || "Session user";

  if (mode === "header") {
    if (authenticated === null) {
      return (
        <div className="header-auth">
          <span className="badge badge-user">Checking session...</span>
        </div>
      );
    }

    if (!authenticated) {
      return (
        <div className="header-auth">
          <span className="badge badge-user">Not signed in</span>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => void verifySession()}
            disabled={checking}
          >
            Recheck
          </button>
        </div>
      );
    }

    return (
      <div className="header-auth" ref={menuRef}>
        <div className="user-menu">
          <button
            type="button"
            className="user-menu-btn"
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((open) => !open)}
          >
            <span className="user-avatar">
              <UserIcon />
            </span>
            <span>{displayName}</span>
            <ChevronDownIcon />
          </button>

          {menuOpen && (
            <div className="user-menu-dropdown" role="menu">
              <div className="user-menu-status">
                <span>Status</span>
                <span className="badge badge-success">
                  {checking ? "Checking..." : "Session active"}
                </span>
              </div>
              <button
                type="button"
                className="user-menu-item"
                role="menuitem"
                onClick={() => void verifySession()}
                disabled={checking}
              >
                Recheck session
              </button>
              <button
                type="button"
                className="user-menu-item user-menu-item-danger"
                role="menuitem"
                onClick={() => void handleLogout()}
                disabled={checking}
              >
                Log out
              </button>
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <section className="card card-narrow">
      <div className="card-header">
        <div>
          <h2>Sign in</h2>
          <p className="card-subtitle">
            Authenticate with your DIWA / Django account to infer and submit metadata.
          </p>
        </div>
      </div>

      <form onSubmit={handleLogin}>
        <div className="field">
          <label className="field-label" htmlFor="auth-username">
            Username
          </label>
          <input
            id="auth-username"
            className="input"
            type="text"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
          />
        </div>

        <div className="field">
          <label className="field-label" htmlFor="auth-password">
            Password
          </label>
          <input
            id="auth-password"
            className="input"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
          />
        </div>

        <div className="actions-row">
          <a href={`${API_BASE_URL}/admin/login/`} target="_blank" rel="noreferrer">
            Open Django login
          </a>
          <button type="submit" className="btn btn-primary" disabled={checking}>
            {checking ? "Signing in..." : "Sign in"}
          </button>
        </div>
      </form>

      {error && (
        <div className="alert alert-danger" role="alert">
          {error}
        </div>
      )}
    </section>
  );
}
