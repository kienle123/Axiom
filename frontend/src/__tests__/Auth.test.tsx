import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api';
import { consumeHashToken } from '../auth';
import AuthGate from '../components/AuthGate';

describe('Phase 2 session auth & CSRF client', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    document.cookie = 'axiom_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/';
    window.history.replaceState(null, '', '/');
  });

  it('attaches X-Axiom-CSRF and credentials on JSON and FormData requests, and fires event on 401', async () => {
    document.cookie = 'axiom_csrf=csrf-token-value; path=/';
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(async () => new Response(JSON.stringify({ ok: true }), { status: 200 }));

    await api('/projects', { method: 'POST', body: JSON.stringify({ name: 'Test' }) });
    const jsonCall = fetchSpy.mock.calls[0];
    expect(jsonCall[0]).toBe('/api/projects');
    expect(jsonCall[1]?.credentials).toBe('same-origin');
    const jsonHeaders = jsonCall[1]?.headers as Headers;
    expect(jsonHeaders.get('Content-Type')).toBe('application/json');
    expect(jsonHeaders.get('X-Axiom-CSRF')).toBe('csrf-token-value');

    const form = new FormData();
    form.append('file', new Blob(['%PDF-1.4']), 'sample.pdf');
    await api('/documents', { method: 'POST', body: form });
    const formCall = fetchSpy.mock.calls[1];
    const formHeaders = formCall[1]?.headers as Headers;
    expect(formHeaders.get('Content-Type')).toBeNull();
    expect(formHeaders.get('X-Axiom-CSRF')).toBe('csrf-token-value');

    const authEvents: Event[] = [];
    const listener = (event: Event) => authEvents.push(event);
    window.addEventListener('axiom:auth-required', listener);
    fetchSpy.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: 'Authentication required' }), { status: 401 }),
    );
    await expect(api('/graph')).rejects.toThrow('Authentication required');
    expect(authEvents).toHaveLength(1);
    window.removeEventListener('axiom:auth-required', listener);
  });

  it('extracts and clears #axiom_token from window.location.hash', () => {
    window.history.replaceState(null, '', '/?view=visualize#axiom_token=secret123&other=1');
    const token = consumeHashToken();
    expect(token).toBe('secret123');
    expect(window.location.search).toBe('?view=visualize');
    expect(window.location.hash).toBe('#other=1');
  });

  it('prompts for token when auth_required and unlocks after session login', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url === '/api/auth/status') {
        return new Response(JSON.stringify({ auth_required: true, authenticated: false }), { status: 200 });
      }
      if (url === '/api/auth/session') {
        return new Response(JSON.stringify({ authenticated: true }), { status: 200 });
      }
      return new Response('{}', { status: 404 });
    });

    const user = userEvent.setup();
    render(
      <AuthGate>
        <div>Workspace Ready</div>
      </AuthGate>,
    );

    const input = await screen.findByLabelText('Session token');
    await user.type(input, 'local-secret-token');
    await user.click(screen.getByRole('button', { name: 'Unlock Workspace' }));

    await waitFor(() => {
      expect(screen.getByText('Workspace Ready')).toBeInTheDocument();
    });
    expect(fetchSpy).toHaveBeenCalledWith(
      '/api/auth/session',
      expect.objectContaining({ method: 'POST', credentials: 'same-origin' }),
    );
  });

  it('renders children immediately when auth is not required', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ auth_required: false, authenticated: true }), { status: 200 }),
    );

    render(
      <AuthGate>
        <div>Open Workspace</div>
      </AuthGate>,
    );

    await waitFor(() => {
      expect(screen.getByText('Open Workspace')).toBeInTheDocument();
    });
  });
});
