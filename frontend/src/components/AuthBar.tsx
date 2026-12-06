import { useEffect, useState, type FormEvent } from "react";
import { checkAuth, getBasicAuthUsername, setBasicAuth } from "../api/client";
import { API_BASE_URL } from "../config";

interface AuthBarProps {
  authenticated: boolean | null;
  onAuthChange: (authenticated: boolean) => void;
  mode: "header" | "login-card";
}

export function AuthBar({ authenticated, onAuthChange, mode }: AuthBarProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);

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

  async function handleClear() {
    setBasicAuth(null);
    setUsername("");
    setPassword("");
    await verifySession();
  }

  const activeBasicUser = getBasicAuthUsername();

  if (mode === "header") {
    return (
      <div className="header-auth">
        <span className={`badge ${authenticated ? "badge-success" : "badge-user"}`}>
          {checking
            ? "Checking session..."
            : authenticated
              ? activeBasicUser
                ? `Signed in: ${activeBasicUser}`
                : "Session active"
              : "Not signed in"}
        </span>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() => void verifySession()}
          disabled={checking}
        >
          Recheck
        </button>
        {authenticated && activeBasicUser && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void handleClear()}
            disabled={checking}
          >
            Sign out
          </button>
        )}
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
