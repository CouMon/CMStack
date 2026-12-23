import createClient from 'openapi-fetch'

export function createCMClient<Paths extends {}>(options: {
  baseUrl?: string
  csrfToken: () => string
  fetch?: typeof fetch
  timeoutMs?: number
}) {
  const client = createClient<Paths>({
    baseUrl: options.baseUrl ?? '',
    credentials: 'same-origin',
    fetch: options.fetch,
  })
  client.use({
    onRequest({ request }) {
      if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method))
        request.headers.set('X-CSRF-Token', options.csrfToken())
      return new Request(request, {
        signal: AbortSignal.any([request.signal, AbortSignal.timeout(options.timeoutMs ?? 15000)]),
      })
    },
  })
  return client
}
