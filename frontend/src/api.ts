export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...options,
    headers:
      options.body instanceof FormData
        ? options.headers
        : { 'Content-Type': 'application/json', ...options.headers },
  });
  if (!response.ok) {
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
