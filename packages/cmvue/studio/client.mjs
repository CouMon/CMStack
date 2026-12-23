export function createCMStudioClient({ token, base = '/__cmstudio' }) {
  async function request(action, args = {}) {
    const response = await fetch(`${base}/api`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'content-type': 'application/json',
        'x-cmstudio-token': token,
      },
      body: JSON.stringify({ action, args }),
    })
    const body = await response.json()
    if (!response.ok || body.error) {
      throw new Error(body.error || `Studio request failed (${response.status})`)
    }
    return body.result
  }

  return Object.freeze({
    listSources: () => request('list_sources'),
    readSource: (path) => request('read_source', { path }),
    locate: (path) => request('locate', { path }),
    designContext: (query) => request('design_context', query === undefined ? {} : { query }),
    aiContext: (path, node_id, intent = '') => request('ai_context', { path, node_id, intent }),
    lock: (path, start_line, end_line, reason = '') =>
      request('lock', { path, start_line, end_line, reason }),
    unlock: (path, start_line, end_line) => {
      const args = { path }
      if (start_line !== undefined && end_line !== undefined) {
        args.start_line = start_line
        args.end_line = end_line
      }
      return request('unlock', args)
    },
    preview: (path, node_id, operation) => request('preview', { path, node_id, operation }),
    apply: (review_id, reviewed_sha256) => request('apply', { review_id, reviewed_sha256 }),
    versions: (path) => request('versions', path ? { path } : {}),
    compareVersions: (from_version_id, to_version_id) =>
      request('compare_versions', { from_version_id, to_version_id }),
    rollback: (version_id) => request('rollback', { version_id }),
  })
}
