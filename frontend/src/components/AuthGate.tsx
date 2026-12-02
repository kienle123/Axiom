import React, { useEffect, useState } from 'react';
import { consumeHashToken, fetchAuthStatus, loginWithToken } from '../auth';

interface AuthGateProps {
  children: React.ReactNode;
}

export default function AuthGate({ children }: AuthGateProps) {
  const [checking, setChecking] = useState(true);
  const [unlocked, setUnlocked] = useState(false);
  const [token, setToken] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;

    async function check() {
      const hashToken = consumeHashToken();
      if (hashToken) {
        try {
          await loginWithToken(hashToken);
        } catch (err) {
          if (active) {
            setError(err instanceof Error ? err.message : 'Invalid session token');
          }
        }
      }
      try {
        const status = await fetchAuthStatus();
        if (active) {
          setUnlocked(!status.auth_required || status.authenticated);
          if (!status.auth_required || status.authenticated) {
            setError(null);
          }
        }
      } catch (err) {
        if (active) {
          setError(err instanceof Error ? err.message : 'Unable to check Axiom session status');
          setUnlocked(false);
        }
      } finally {
        if (active) setChecking(false);
      }
    }

    const handleAuthRequired = () => {
      if (!active) return;
      setUnlocked(false);
      setError('Session expired or missing. Enter your local Axiom token to unlock.');
    };

    window.addEventListener('axiom:auth-required', handleAuthRequired);
    void check();
    return () => {
      active = false;
      window.removeEventListener('axiom:auth-required', handleAuthRequired);
    };
  }, []);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    const cleaned = token.trim();
    if (!cleaned || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      await loginWithToken(cleaned);
      setToken('');
      setUnlocked(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed');
    } finally {
      setSubmitting(false);
    }
  }

  if (checking) {
    return (
      <div className="auth-gate">
        <div className="auth-card">
          <h1>Axiom</h1>
          <p className="auth-muted">Verifying local session…</p>
        </div>
      </div>
    );
  }

  if (!unlocked) {
    return (
      <div className="auth-gate">
        <form className="auth-card" onSubmit={handleSubmit}>
          <h1>Unlock Axiom</h1>
          <p className="auth-muted">
            Axiom requires your local session token to protect your research workspace from other processes.
          </p>
          <label className="auth-label" htmlFor="axiom-session-token">
            Session token
          </label>
          <input
            id="axiom-session-token"
            type="password"
            className="auth-input"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="Paste token from axiomctl token"
            autoComplete="off"
            autoFocus
          />
          {error && (
            <p className="auth-error" role="alert">
              {error}
            </p>
          )}
          <button type="submit" className="button auth-submit" disabled={submitting || !token.trim()}>
            {submitting ? 'Unlocking…' : 'Unlock Workspace'}
          </button>
          <p className="auth-hint">
            Run <code>~/Library/Application Support/Axiom/axiomctl token</code> in Terminal, or open{' '}
            <strong>Axiom.app</strong>.
          </p>
        </form>
      </div>
    );
  }

  return <>{children}</>;
}
