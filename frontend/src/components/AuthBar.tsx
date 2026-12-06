import { useEffect, useState, type FormEvent } from "react";
import { checkAuth, getBasicAuthUsername, setBasicAuth } from "../api/client";
import { API_BASE_URL } from "../config";

interface AuthBarProps {
  authenticated: boolean | null;
  onAuthChange: (authenticated: boolean) => void;
}

export function AuthBar({ authenticated, onAuthChange }: AuthBarProps) {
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
    void verifySession();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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

  return (
    <fieldset>
      <legend>Authentication</legend>
      <p>
        Status:{" "}
        <strong>
          {checking
            ? "Checking..."
            : authenticated
              ? activeBasicUser
                ? `Authenticated (Basic: ${activeBasicUser})`
                : "Authenticated (Session)"
              : "Not authenticated"}
        </strong>{" "}
        <button type="button" onClick={() => void verifySession()} disabled={checking}>
          Recheck session
        </button>{" "}
        <a href={`${API_BASE_URL}/admin/login/`} target="_blank" rel="noreferrer">
          Open Django login
        </a>
      </p>

      {!authenticated && (
        <form onSubmit={handleLogin}>
          <label>
            Username:{" "}
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
            />
          </label>{" "}
          <label>
            Password:{" "}
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
            />
          </label>{" "}
          <button type="submit" disabled={checking}>
            Use credentials
          </button>
        </form>
      )}

      {authenticated && activeBasicUser && (
        <button type="button" onClick={() => void handleClear()} disabled={checking}>
          Clear credentials
        </button>
      )}

      {error && <p role="alert">{error}</p>}
    </fieldset>
  );
}
