import { getCsrfToken } from './auth';

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (!(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const csrf = getCsrfToken();
  if (csrf && !headers.has('X-Axiom-CSRF')) {
    headers.set('X-Axiom-CSRF', csrf);
  }

  const response = await fetch(`/api${path}`, {
    ...options,
    credentials: 'same-origin',
    headers,
  });
  if (!response.ok) {
    if (response.status === 401 && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('axiom:auth-required'));
    }
    let error: unknown;
    try {
      error = (await response.json()).detail;
    } catch {
      error = response.statusText;
    }
    throw new Error(typeof error === 'string' ? error : JSON.stringify(error));
  }
  return response.json();
}
