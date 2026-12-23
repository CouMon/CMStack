const selectedClass = 'cmstudio-selected'
let selectedId = null
// Vite injects this helper into every development HTML response so the same
// source marker can be used by the embedded canvas. Keep ordinary top-level
// application pages fully interactive until the workbench explicitly enables
// picking through the same-origin postMessage handshake.
let picking = window.parent !== window && false

function exposeNodeIds(root = document) {
  root.querySelectorAll?.('[data-cm-studio-node-id]').forEach((node) => {
    node.setAttribute('data-node-id', node.getAttribute('data-cm-studio-node-id'))
  })
}

function announce(node) {
  const id = node?.getAttribute('data-cm-studio-node-id')
  if (!id) return
  selectedId = id
  window.parent.postMessage({
    type: 'cmstudio:select',
    nodeId: id,
    source: node.getAttribute('data-cm-studio-source') || '',
  }, window.location.origin)
}

document.addEventListener('click', (event) => {
  if (!picking) return
  const node = event.target instanceof Element
    ? event.target.closest('[data-cm-studio-node-id]')
    : null
  if (!node) return
  event.preventDefault()
  event.stopPropagation()
  announce(node)
}, true)

window.addEventListener('message', (event) => {
  if (event.origin !== window.location.origin || event.source !== window.parent) return
  if (event.data?.type === 'cmstudio:select') {
    selectedId = event.data.nodeId || null
    document.querySelectorAll(`.${selectedClass}`).forEach((node) => node.classList.remove(selectedClass))
    if (selectedId) {
      document.querySelectorAll('[data-cm-studio-node-id]').forEach((node) => {
        if (node.getAttribute('data-cm-studio-node-id') === selectedId) node.classList.add(selectedClass)
      })
    }
  }
  if (event.data?.type === 'cmstudio:pick-mode') picking = event.data.enabled !== false
  if (event.data?.type === 'cmstudio:preview-settings') {
    const { theme, mode, density, layout } = event.data.settings || {}
    for (const root of [document.documentElement, document.body]) {
      root.dataset.theme = theme || ''
      root.dataset.cmTheme = theme || ''
      root.dataset.mode = mode || ''
      root.dataset.cmMode = mode || ''
      root.dataset.density = density || ''
      root.dataset.layout = layout || ''
    }
    document.querySelectorAll('style[data-cmstudio-draft]').forEach((node) => node.remove())
    if (event.data.tokenCss) {
      const style = document.createElement('style')
      style.dataset.cmstudioDraft = 'true'
      style.textContent = event.data.tokenCss
      document.head.append(style)
    }
  }
})

const style = document.createElement('style')
style.textContent = `
  [data-cm-studio-node-id] { outline: 1px dashed transparent !important; outline-offset: 2px !important; cursor: crosshair !important; }
  [data-cm-studio-node-id]:hover { outline-color: #36a3ff !important; }
  [data-cm-studio-node-id].${selectedClass} { outline: 2px solid #ffac35 !important; outline-offset: 2px !important; }
`
document.head.append(style)
exposeNodeIds()
new MutationObserver((records) => {
  for (const record of records) for (const added of record.addedNodes) {
    if (added instanceof Element) exposeNodeIds(added)
  }
}).observe(document.documentElement, { childList: true, subtree: true })
if (window.parent !== window) {
  window.parent.postMessage({ type: 'cmstudio:canvas-ready' }, window.location.origin)
}
