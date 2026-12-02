export interface AuthStatus {
  auth_required: boolean;
  authenticated: boolean;
}

const CSRF_COOKIE_NAME = 'axiom_csrf';

export function getCsrfToken(): string | null {
  const cookies = typeof document !== 'undefined' ? document.cookie : '';
  if (!cookies) return null;
  for (const part of cookies.split(';')) {
    const trimmed = part.trim();
    const eqIndex = trimmed.indexOf('=');
    if (eqIndex <= 0) continue;
    const name = trimmed.slice(0, eqIndex).trim();
    if (name === CSRF_COOKIE_NAME) {
      return decodeURIComponent(trimmed.slice(eqIndex + 1));
    }
  }
  return null;
}

export function consumeHashToken(): string | null {
  if (typeof window === 'undefined') return null;
  const hash = window.location.hash;
  if (!hash) return null;
  const params = new URLSearchParams(hash.startsWith('#') ? hash.slice(1) : hash);
  const token = params.get('axiom_token')?.trim() || null;
  if (token) {
    params.delete('axiom_token');
    const remaining = params.toString();
    const nextUrl = `${window.location.pathname}${window.location.search}${remaining ? `#${remaining}` : ''}`;
    window.history.replaceState(null, '', nextUrl);
  }
  return token;
}

async function readErrorDetail(response: Response): Promise<string> {
  try {
    const data = await response.json();
    if (typeof data?.detail === 'string') return data.detail;
    return JSON.stringify(data?.detail ?? data);
  } catch {
    return response.statusText || `HTTP ${response.status}`;
  }
}

export async function fetchAuthStatus(): Promise<AuthStatus> {
  const response = await fetch('/api/auth/status', {
    credentials: 'same-origin',
    cache: 'no-store',
  });
  if (!response.ok) {
    throw new Error(await readErrorDetail(response));
  }
  return response.json();
}

export async function loginWithToken(token: string): Promise<void> {
  const response = await fetch('/api/auth/session', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token: token.trim() }),
  });
  if (!response.ok) {
    throw new Error(await readErrorDetail(response));
  }
}

export async function logoutSession(): Promise<void> {
  const headers: Record<string, string> = {};
  const csrf = getCsrfToken();
  if (csrf) headers['X-Axiom-CSRF'] = csrf;
  await fetch('/api/auth/logout', {
    method: 'POST',
    credentials: 'same-origin',
    headers,
  });
}
