import { createCMStudioClient, token, defaultPath } from '/__cmstudio/bootstrap.mjs'

const $ = (selector, root = document) => root.querySelector(selector)
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)]
const api = createCMStudioClient({ token })
const state = {
  path: '', source: '', elements: [], selectedId: '', components: [], tokens: {}, draftTokens: {},
  versions: [], pending: null, draftOperation: null, tab: 'props', frameReady: false,
}

function node(tag, options = {}, children = []) {
  const element = document.createElement(tag)
  if (options.class) element.className = options.class
  if (options.text !== undefined) element.textContent = options.text
  for (const [key, value] of Object.entries(options.attrs || {})) {
    if (value !== undefined && value !== null && !(key === 'disabled' && value === false)) {
      element.setAttribute(key, String(value))
    }
  }
  for (const [key, value] of Object.entries(options.data || {})) element.dataset[key] = String(value)
  for (const child of Array.isArray(children) ? children : [children]) {
    if (child instanceof Node) element.append(child)
    else if (child !== undefined && child !== null) element.append(document.createTextNode(String(child)))
  }
  return element
}

function button(label, action, options = {}) {
  return node('button', {
    class: options.class || '', text: label,
    attrs: { type: 'button', disabled: options.disabled, title: options.title },
    data: { action, ...(options.data || {}) },
  })
}

function field(label, name, value, type = 'text', placeholder = '') {
  const input = node(type === 'textarea' ? 'textarea' : 'input', {
    attrs: type === 'textarea'
      ? { 'aria-label': label, placeholder }
      : { type, 'aria-label': label, placeholder },
    data: { property: name },
  })
  if (type === 'textarea') input.value = value ?? ''
  else input.value = value === true ? 'true' : value === false ? 'false' : value ?? ''
  return node('label', { class: 'field' }, [node('span', { text: label }), input])
}

function status(message, error = false) {
  const target = $('[data-testid=status]')
  target.textContent = message
  target.classList.toggle('error', error)
  $('[data-testid=connection-state]').textContent = error ? '引擎异常' : state.path ? '已连接' : '等待加载'
}

function selected() {
  return state.elements.find((element) => element.id === state.selectedId) || null
}

function syncCanvasSelection() {
  if (!state.selectedId) return
  $('#cmstudio-canvas').contentWindow?.postMessage(
    { type: 'cmstudio:select', nodeId: state.selectedId }, window.location.origin,
  )
}

function renderTree() {
  const tree = $('[data-testid=component-tree]')
  tree.replaceChildren()
  $('[data-testid=node-count]').textContent = `${state.elements.length} 个节点`
  if (!state.elements.length) {
    tree.append(node('p', { class: 'help', text: '尚无 Vue 节点。先选取源码并加载定位结果。' }))
    return
  }
  const byParent = new Map()
  for (const element of state.elements) {
    const key = element.parent_id || ''
    if (!byParent.has(key)) byParent.set(key, [])
    byParent.get(key).push(element)
  }
  const appendLevel = (parentId, depth) => {
    for (const element of byParent.get(parentId || '') || []) {
      const item = node('button', {
        class: 'tree-node',
        attrs: {
          type: 'button', 'data-node-id': element.id,
          'aria-selected': element.id === state.selectedId ? 'true' : 'false',
          'aria-current': element.id === state.selectedId ? 'true' : null,
          style: `padding-left:${7 + depth * 13}px`,
        },
      }, [node('span', { class: 'tag', text: `<${element.tag}>` }),
        element.text || '', node('span', { class: 'line', text: `L${element.line}` })])
      item.addEventListener('click', () => select(element.id, true))
      tree.append(item)
      appendLevel(element.id, depth + 1)
    }
  }
  appendLevel('', 0)
  // Some compiler nodes can have a parent omitted by a malformed third-party transform.
  const shown = new Set($$('.tree-node', tree).map((item) => item.dataset.nodeId))
  for (const element of state.elements) {
    if (shown.has(element.id)) continue
    const item = node('button', { class: 'tree-node', attrs: { type: 'button', 'data-node-id': element.id, 'aria-selected': element.id === state.selectedId ? 'true' : 'false' } }, [
      node('span', { class: 'tag', text: `<${element.tag}>` }), element.text || '', node('span', { class: 'line', text: `L${element.line}` }),
    ])
    item.addEventListener('click', () => select(element.id, true))
    tree.append(item)
  }
}

function select(id, fromTree = false) {
  state.selectedId = id
  const element = selected()
  if (!element) return
  renderTree()
  $('#cmstudio-canvas').contentWindow?.postMessage({ type: 'cmstudio:select', nodeId: id }, window.location.origin)
  $('[data-testid=selection-status]').textContent = `<${element.tag}> selected`
  $('[data-testid=source-location]').textContent = `${state.path}:${element.line}:${element.column}`
  $('[data-testid=selected-tag]').textContent = `<${element.tag}>`
  renderInspector()
  if (fromTree) status(`已选中 <${element.tag}>，源码位置 ${state.path}:${element.line}`)
}

function operationForProperty(name, value, valueType = 'string') {
  if (name === 'text') return { kind: 'set_text', value }
  if (['class', 'title', 'aria-label', 'role'].includes(name)) return { kind: 'set_attribute', name, value }
  if (name.startsWith('component-prop:')) {
    const prop = name.slice('component-prop:'.length)
    if (valueType === 'boolean') {
      if (!['true', 'false'].includes(value)) return null
      return { kind: 'set_component_prop', name: prop, value: value === 'true' }
    }
    if (valueType === 'number') {
      const normalized = value.trim()
      if (!/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/.test(normalized)) return null
      const number = Number(normalized)
      if (!Number.isFinite(number)) return null
      return { kind: 'set_component_prop', name: prop, value: number }
    }
    if (valueType === 'string') return { kind: 'set_component_prop', name: prop, value }
    return null
  }
  if (['color', 'background-color', 'border-color', 'width', 'height', 'min-width', 'max-width', 'margin', 'margin-top', 'margin-right', 'margin-bottom', 'margin-left', 'padding', 'padding-top', 'padding-right', 'padding-bottom', 'padding-left', 'gap', 'display', 'align-items', 'justify-content'].includes(name)) {
    return { kind: 'set_static_style', property: name, value }
  }
  return null
}

function renderInspector() {
  const target = $('[data-testid=inspector]')
  target.replaceChildren()
  const current = selected()
  const section = node('section', { class: 'form-section' })
  if (!current) {
    target.append(node('p', { class: 'help', text: '从组件树或画布选择 Vue 模板元素，以检查属性、源码位置和可用编辑。' }))
    return
  }
  const values = current.attributes || {}
  const attrs = current.attributes || {}
  const title = node('h3', { text: `组件 <${current.tag}> · 第 ${current.line} 行` })
  section.append(title)

  if (state.tab === 'props') {
    section.append(field('文本', 'text', current.text || '', 'text'))
    for (const key of ['class', 'title', 'aria-label', 'role']) {
      const value = attrs[key] === '[dynamic]' ? '' : attrs[key] ?? ''
      section.append(field(key, key, value, 'text', attrs[key] === '[dynamic]' ? '动态绑定不可编辑' : ''))
    }
    if (Object.values(attrs).includes('[dynamic]')) section.append(node('p', { class: 'help', text: '动态绑定只读。为保障 SFC 安全，检查器只写入静态模板值。' }))
    const registeredComponent = state.components.find((component) =>
      component.id === current.tag && component.package === '@cmvue/ui')
    const registeredProps = (registeredComponent?.props || [])
      .map((prop) => typeof prop === 'string' ? prop : prop?.name)
      .filter((prop) => typeof prop === 'string' && /^[A-Za-z][A-Za-z0-9]*$/.test(prop) && !/^on/i.test(prop))
    if (registeredProps.length) {
      const propEditor = node('div', { class: 'form-section', attrs: { 'data-testid': 'registered-props' } })
      propEditor.append(node('h3', { text: 'CMVue 注册 Props' }))
      for (const prop of registeredProps) {
        const dynamic = attrs[`:${prop}`] === '[dynamic]' || attrs[`v-bind:${prop}`] === '[dynamic]'
        const existing = attrs[prop]
        const value = existing === '[dynamic]' ? '' : existing ?? ''
        const valueType = typeof existing === 'boolean' ? 'boolean' : 'string'
        const valueField = field(prop, `component-prop:${prop}`, value, 'text',
          dynamic ? '动态绑定不可编辑' : '')
        const valueInput = $('input,textarea', valueField)
        valueInput.dataset.registeredProp = prop
        valueInput.disabled = dynamic
        const typePicker = node('select', {
          attrs: { 'aria-label': `${prop} 的值类型`, disabled: dynamic },
          data: { componentPropType: prop },
        })
        for (const [type, label] of [['string', '文本'], ['boolean', '布尔'], ['number', '数字']]) {
          typePicker.append(node('option', { text: label, attrs: { value: type } }))
        }
        typePicker.value = valueType
        typePicker.addEventListener('change', () => {
          state.draftOperation = operationForProperty(valueInput.dataset.property, valueInput.value, typePicker.value)
        })
        const row = node('div', { class: 'registered-prop-row' }, [valueField, typePicker])
        propEditor.append(row)
      }
      propEditor.append(node('p', {
        class: 'help',
        text: 'Props 名称来自 CMVue Design Bridge 注册表。选择文本、布尔或数字值类型后预览真实 SFC Diff；动态绑定保持只读。',
      }))
      section.append(propEditor)
    }
    const registry = node('div', { class: 'form-section' })
    registry.append(node('h3', { text: '从 CMVue 注册表插入组件' }))
    if (!state.components.length) registry.append(node('p', { class: 'help', text: 'Design Bridge 尚未提供 @cmvue/ui 注册组件。' }))
    else {
      const selectBox = node('select', { attrs: { 'aria-label': 'CMVue 组件注册表', 'data-testid': 'component-registry' }, data: { property: 'component' } })
      for (const component of state.components) selectBox.append(node('option', { text: `${component.id} · ${component.import_path || ''}`, attrs: { value: component.id } }))
      const textBox = node('input', { attrs: { value: '', placeholder: '可选静态文本', 'aria-label': '插入组件文本' }, data: { property: 'insert-text' } })
      const propsBox = node('input', { attrs: { value: '{}', placeholder: '{"type":"primary"}', 'aria-label': '组件 Props JSON' }, data: { property: 'insert-props' } })
      const add = button('预览插入组件', 'insert-component')
      registry.append(selectBox, textBox, propsBox, add)
    }
    const siblings = state.elements.filter((entry) => entry.parent_id === current.parent_id)
    const at = siblings.findIndex((entry) => entry.id === current.id)
    section.append(node('div', { class: 'action-row' }, [
      button('删除节点', 'delete-node'),
      button('上移', 'move-node', { disabled: at <= 0, data: { direction: 'up' } }),
      button('下移', 'move-node', { disabled: at < 0 || at >= siblings.length - 1, data: { direction: 'down' } }),
    ]))
    section.append(registry)
    const locks = node('div', { class: 'form-section' })
    locks.append(node('h3', { text: 'Change Guard 区域锁定' }))
    locks.append(node('p', { class: 'help', text: `按真实源码行锁定选择区域。当前选择位于第 ${current.line} 行。` }))
    const reason = node('input', { attrs: { type: 'text', value: 'CMStudio reviewed region', 'aria-label': '锁定原因' }, data: { property: 'lock-reason' } })
    locks.append(node('label', { class: 'field' }, [node('span', { text: '原因' }), reason]))
    locks.append(node('div', { class: 'action-row' }, [button('锁定所选行', 'lock'), button('解除所选行锁定', 'unlock')]))
    locks.append(node('p', { class: 'help', text: '锁定记录写入工作区 .cmstack/studio/locks.json，并参与 Change Guard。' }))
    section.append(locks)
  } else if (state.tab === 'layout') {
    section.append(node('h3', { text: '布局与间距 · 静态样式源码编辑' }))
    for (const name of ['display', 'width', 'height', 'min-width', 'max-width', 'margin', 'margin-top', 'margin-bottom', 'padding', 'padding-top', 'padding-bottom', 'gap', 'align-items', 'justify-content']) {
      const styleValue = typeof values.style === 'string' ? values.style : ''
      const found = styleValue.match(new RegExp(`(?:^|;)\\s*${name}\\s*:\\s*([^;]+)`, 'i'))
      section.append(field(name, name, found?.[1]?.trim() || '', 'text', '例如 12px / flex'))
    }
    section.append(node('p', { class: 'help', text: '所有修改先由 Vue SFC AST helper 检查并生成 Diff，再交由 Change Guard 验证。表达式及动态 style 不会被覆盖。' }))
  } else if (state.tab === 'style') {
    section.append(node('h3', { text: '颜色与静态样式' }))
    for (const name of ['color', 'background-color', 'border-color']) {
      const styleValue = typeof values.style === 'string' ? values.style : ''
      const found = styleValue.match(new RegExp(`(?:^|;)\\s*${name}\\s*:\\s*([^;]+)`, 'i'))
      section.append(field(name, name, found?.[1]?.trim() || '', 'text', '#123456'))
    }
    section.append(field('边框样式', 'border-color', '', 'text', '可使用色值或 var(--cm-token)'))
    section.append(node('p', { class: 'help', text: '静态样式只允许受限 CSS 属性和值。令牌引用按实际批准配置验证。' }))
  } else if (state.tab === 'tokens') {
    section.append(node('h3', { text: 'Design Tokens · 实际批准值与本地草稿分离' }))
    const approvedKeys = Object.keys(state.tokens)
    if (!approvedKeys.length) section.append(node('p', { class: 'help', text: 'Design Bridge 未提供已批准的设计令牌。可以编辑本地预览草稿，但不能用草稿写入源码。' }))
    for (const key of approvedKeys) {
      const row = node('div', { class: 'token-row' })
      row.append(node('code', { text: key }))
      const value = node('input', { attrs: { value: state.draftTokens[key] ?? state.tokens[key], 'aria-label': `Token ${key}` }, data: { token: key, property: `token:${key}` } })
      value.addEventListener('input', () => { state.draftTokens[key] = value.value; persistTokenDraft(); sendPreviewSettings() })
      row.append(value)
      section.append(row)
    }
    section.append(node('p', { class: 'preview-only', text: '本地预览草稿仅作用于画布当前会话。它不会变更批准的 Design Spec 或发布状态。' }))
    const prop = node('select', { attrs: { 'aria-label': '令牌应用属性' }, data: { property: 'token-property' } })
    for (const value of ['color', 'background-color', 'border-color']) prop.append(node('option', { text: value, attrs: { value } }))
    const tokenSelect = node('select', { attrs: { 'aria-label': '选择已批准令牌' }, data: { property: 'approved-token' } })
    for (const key of approvedKeys) tokenSelect.append(node('option', { text: key, attrs: { value: key } }))
    if (approvedKeys.length) section.append(prop, tokenSelect, button('预览令牌源码应用', 'apply-token'))
  } else if (state.tab === 'code') {
    section.append(node('h3', { text: '当前 SFC 源码' }))
    section.append(field('源码文件', 'source-path', state.path, 'text'))
    const source = node('textarea', { attrs: { readonly: '', 'aria-label': '当前 Vue SFC 源码' } })
    source.value = state.source
    section.append(source)
    section.append(node('p', { class: 'help', text: 'AI 修改后点击“加载源码”重新解析。AI 上下文下载包含选中节点、源码位置、令牌与修改意图，不会调用模型。' }))
    section.append(field('修改意图', 'ai-intent', '', 'textarea', '描述希望 AI 实现的行为'))
  } else if (state.tab === 'versions') {
    section.append(node('h3', { text: '持久化版本历史' }))
    const refreshVersions = button('刷新版本列表', 'versions')
    section.append(refreshVersions)
    const list = node('div', { class: 'version-list' })
    if (!state.versions.length) list.append(node('p', { class: 'help', text: '此源码暂无已应用版本。应用一次 Diff 后会生成可比较、可回滚的本地快照。' }))
    for (let index = state.versions.length - 1; index >= 0; index -= 1) {
      const version = state.versions[index]
      const item = node('article', { class: 'version', attrs: { 'data-version-id': version.id } })
      item.append(node('strong', { text: new Date(version.created_at).toLocaleString() }),
        node('small', { text: `${version.path} · ${version.id}` }))
      const actions = node('div', { class: 'field-actions' })
      const compare = button('与上一版比较', 'compare-version', { disabled: index <= 0, data: { versionId: version.id, previousId: state.versions[index - 1]?.id || '' } })
      const rollback = button('预览安全回滚', 'rollback', { data: { versionId: version.id } })
      actions.append(compare, rollback); item.append(actions); list.append(item)
    }
    section.append(list)
  }
  const previewButton = button('预览源码 Diff', 'preview', { class: 'primary' })
  section.append(node('div', { class: 'action-row' }, [previewButton]))
  target.append(section)
}

function renderDesignContext(design) {
  state.components = Array.isArray(design.components) ? design.components : []
  state.tokens = design.spec_approved && design.studio?.tokens_origin === 'approved_spec' && design.tokens && typeof design.tokens === 'object'
    ? design.tokens : {}
  loadTokenDraft()
  if (design.visual_approval !== 'UNVERIFIED') {
    status('Design Bridge 的视觉验收状态异常，已拒绝将其标记为通过。', true)
  }
}

function storageKey() { return `cmstudio-token-draft:${state.path}` }
function loadTokenDraft() {
  try { state.draftTokens = JSON.parse(localStorage.getItem(storageKey()) || '{}') } catch { state.draftTokens = {} }
  for (const key of Object.keys(state.draftTokens)) if (!Object.hasOwn(state.tokens, key)) delete state.draftTokens[key]
}
function persistTokenDraft() {
  try { localStorage.setItem(storageKey(), JSON.stringify(state.draftTokens)) } catch { status('浏览器无法保存本地 Token 草稿', true) }
}

function sendPreviewSettings() {
  const frame = $('#cmstudio-canvas')
  const settings = Object.fromEntries(['theme', 'mode', 'density', 'layout'].map((axis) => [axis, $(`[data-axis=${axis}]`).value]))
  const rules = Object.entries(state.draftTokens).filter(([key, value]) => Object.hasOwn(state.tokens, key) && typeof value === 'string' && value.length < 200)
  const tokenCss = rules.length ? `:root{${rules.map(([key, value]) => `--cm-${key.replace(/^--cm-/, '')}:${value}`).join(';')}}` : ''
  frame.contentWindow?.postMessage({ type: 'cmstudio:preview-settings', settings, tokenCss }, window.location.origin)
  $('[data-testid=canvas-shell]').dataset.device = $('[data-axis=device]').value
}

async function loadSources() {
  status('正在读取允许编辑的 Vue 源码…')
  const result = await api.listSources()
  const picker = $('[data-testid=source-picker]')
  picker.replaceChildren()
  for (const source of result.sources || []) picker.append(node('option', { text: source, attrs: { value: source } }))
  if (!result.sources?.length) {
    state.path = ''; state.source = ''; state.elements = []; state.selectedId = ''
    renderTree(); renderInspector(); status('允许范围内没有 Vue SFC 文件', true); return
  }
  const chosen = result.sources.includes(defaultPath) ? defaultPath : result.sources.includes(state.path) ? state.path : result.sources[0]
  picker.value = chosen
  await loadSource(chosen)
}

async function loadSource(path = $('[data-testid=source-picker]').value) {
  if (!path) return
  status(`正在读取 ${path}…`)
  try {
    state.path = path
    const [source, located, design] = await Promise.all([api.readSource(path), api.locate(path), api.designContext()])
    state.source = source.text
    state.elements = located.elements || []
    renderDesignContext(design)
    state.selectedId = state.elements[0]?.id || ''
    renderTree()
    renderInspector()
    await loadVersions(true)
    if (state.selectedId) select(state.selectedId)
    $('[data-testid=diff]').textContent = '选择元素并提交属性修改后，这里会显示 Editor Engine 生成的统一 Diff。'
    $('[data-testid=diff]').dataset.empty = 'true'
    clearPending()
    status(`已加载 ${path}，定位到 ${state.elements.length} 个模板节点。`)
  } catch (error) { status(`加载源码失败：${error.message}`, true) }
}

async function reloadLocators(keepId = '') {
  const result = await api.locate(state.path)
  state.elements = result.elements || []
  const next = state.elements.find((entry) => entry.id === keepId)?.id || state.elements[0]?.id || ''
  state.selectedId = next
  renderTree()
  renderInspector()
  if (next) select(next)
}

function clearPending() {
  state.pending = null
  $('[data-action=apply]').disabled = true
  $('[data-testid=diff-status]').textContent = '没有待应用的源码修改'
}

async function previewOperation(operation = state.draftOperation) {
  const current = selected()
  if (!current || !state.path || !operation) throw new Error('先选择节点并设置一个有效的静态属性值')
  status('Editor Engine 正在解析 SFC 并执行 Change Guard 预览…')
  const preview = await api.preview(state.path, current.id, operation)
  state.pending = preview
  $('[data-testid=diff]').textContent = preview.diff || '(源码没有变化)'
  $('[data-testid=diff]').dataset.empty = preview.diff ? 'false' : 'true'
  $('[data-testid=diff-status]').textContent = `待确认 · ${preview.path} · ${preview.new_sha256}`
  $('[data-action=apply]').disabled = false
  status(`已生成真实源码 Diff。确认前不会写入文件。`)
}

async function applyReview() {
  if (!state.pending) return
  const review = state.pending
  status('正在验证 Diff 摘要、源码快照、Design Spec 和锁定区域…')
  const result = await api.apply(review.review_id, review.new_sha256)
  state.pending = null
  await loadSource(state.path)
  status(`已安全写入 ${result.path}。Vite HMR 正在更新画布，版本 ${result.version_id} 已保存。`)
  // The Vite watcher usually performs HMR. Re-read the frame after the accepted write
  // so an iframe outside Vue's current route still reflects the new template.
  setTimeout(() => {
    if ($('#cmstudio-canvas').isConnected) sendPreviewSettings()
  }, 500)
}

async function loadVersions(silent = false) {
  if (!state.path) return
  const result = await api.versions(state.path)
  state.versions = result.versions || []
  if (state.tab === 'versions' && !silent) renderInspector()
}

async function performRollback(versionId) {
  const review = await api.rollback(versionId)
  state.pending = review
  $('[data-testid=diff]').textContent = review.diff || '(源码没有变化)'
  $('[data-testid=diff]').dataset.empty = review.diff ? 'false' : 'true'
  $('[data-testid=diff-status]').textContent = `回滚预览待确认 · ${review.path}`
  $('[data-action=apply]').disabled = false
  status('回滚只生成审阅 Diff，需确认后才会写回源码。')
}

async function exportAIContext() {
  const current = selected()
  if (!current) throw new Error('先选择要导出的 Vue 组件')
  const intent = $('[data-property=ai-intent]')?.value || ''
  const context = await api.aiContext(state.path, current.id, intent)
  const blob = new Blob([JSON.stringify(context, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const anchor = node('a', { attrs: { href: url, download: `cmstudio-context-${state.path.split('/').at(-1)}.json` } })
  anchor.click(); URL.revokeObjectURL(url)
  status('已导出标准化 AI 上下文 JSON。没有调用 AI Provider。')
}

async function handleAction(action, control) {
  const current = selected()
  if (action === 'load') return loadSources()
  if (action === 'locate') return loadSource($('[data-testid=source-picker]').value)
  if (action === 'refresh') { const frame = $('#cmstudio-canvas'); frame.src = $('[data-testid=preview-route]').value || '/'; return }
  if (action === 'preview') return previewOperation()
  if (action === 'apply') return applyReview()
  if (action === 'export-context') return exportAIContext()
  if (action === 'versions') return loadVersions()
  if (action === 'compare-version') {
    const result = await api.compareVersions(control.dataset.previousId, control.dataset.versionId)
    $('[data-testid=diff]').textContent = result.diff || '(两个源码快照相同)'
    $('[data-testid=diff]').dataset.empty = result.diff ? 'false' : 'true'
    $('[data-testid=diff-status]').textContent = `历史版本比较 · ${result.from_version_id} → ${result.to_version_id}`
    return
  }
  if (action === 'rollback') return performRollback(control.dataset.versionId)
  if (!current) throw new Error('请先选择组件树节点')
  if (action === 'lock' || action === 'unlock') {
    const reason = $('[data-property=lock-reason]')?.value || 'CMStudio reviewed region'
    const args = action === 'lock'
      ? [state.path, current.line, current.end_line, reason]
      : [state.path, current.line, current.end_line]
    const result = await api[action](...args)
    const lock = node('div', { class: 'lock-state', text: action === 'lock'
      ? `已锁定 ${state.path}:${current.line}-${current.end_line}，Change Guard 将拒绝该区域差异。`
      : `已解除 ${state.path}:${current.line}-${current.end_line} 的 Studio 锁定（${result.unlocked} 条）。` })
    $('.inspector-content').prepend(lock)
    status(action === 'lock' ? '区域锁定已持久化，后续源码写入将重新经过 Change Guard。' : 'Studio 区域锁定已解除。')
    return
  }
  if (action === 'delete-node') return previewOperation({ kind: 'delete_node' })
  if (action === 'move-node') {
    const siblings = state.elements.filter((entry) => entry.parent_id === current.parent_id)
    const index = siblings.findIndex((entry) => entry.id === current.id)
    return previewOperation({ kind: 'move_node', parent_id: current.parent_id, index: index + (control.dataset.direction === 'up' ? -1 : 1) })
  }
  if (action === 'apply-token') {
    const key = $('[data-property=approved-token]')?.value
    const property = $('[data-property=token-property]')?.value
    if (!key || !Object.hasOwn(state.tokens, key)) throw new Error('只能写入当前 Design Bridge 返回的已批准令牌')
    return previewOperation({ kind: 'set_token_style', property, token: key })
  }
  if (action === 'insert-component') {
    const componentId = $('[data-property=component]')?.value
    const component = state.components.find((entry) => entry.id === componentId)
    if (!component) throw new Error('请选择 Design Bridge 注册表中的组件')
    let props = {}
    try { props = JSON.parse($('[data-property=insert-props]')?.value || '{}') }
    catch { throw new Error('组件 Props 必须是有效 JSON') }
    if (!props || Array.isArray(props) || typeof props !== 'object') throw new Error('组件 Props 必须是 JSON 对象')
    state.draftOperation = {
      kind: 'insert_component', component: component.id, parent_id: current.id,
      index: current.child_ids?.length || 0, props,
      text: $('[data-property=insert-text]')?.value || '',
    }
    return previewOperation()
  }
}

document.addEventListener('click', async (event) => {
  const control = event.target.closest('[data-action]')
  if (!control || control.disabled) return
  event.preventDefault()
  try { await handleAction(control.dataset.action, control) }
  catch (error) { status(error?.message || 'CMStudio 操作失败', true) }
})

document.addEventListener('change', async (event) => {
  const target = event.target
  if (target.matches('[data-testid=source-picker]')) return loadSource(target.value)
  if (target.matches('[data-axis]')) return sendPreviewSettings()
  if (target.matches('[data-testid=preview-route]')) $('#cmstudio-canvas').src = target.value || '/'
})

document.addEventListener('input', (event) => {
  const property = event.target.dataset?.property
  if (!property || ['token-property', 'approved-token', 'component', 'insert-props', 'insert-text', 'lock-reason', 'source-path', 'ai-intent'].includes(property)) return
  const componentProp = event.target.dataset.registeredProp
  const typePicker = componentProp
    ? $(`[data-component-prop-type="${CSS.escape(componentProp)}"]`)
    : null
  state.draftOperation = operationForProperty(property, event.target.value, typePicker?.value || 'string')
})

document.addEventListener('click', (event) => {
  const tab = event.target.closest('[data-tab]')
  if (!tab) return
  state.tab = tab.dataset.tab
  $$('[data-tab]').forEach((item) => item.classList.toggle('active', item === tab))
  renderInspector()
  if (state.tab === 'versions') loadVersions().catch((error) => status(error.message, true))
})

window.addEventListener('message', (event) => {
  if (event.origin !== window.location.origin || event.source !== $('#cmstudio-canvas').contentWindow) return
  if (event.data?.type === 'cmstudio:canvas-ready') {
    state.frameReady = true; sendPreviewSettings(); syncCanvasSelection()
  }
  if (event.data?.type === 'cmstudio:select') {
    const sourcePath = String(event.data.source || '').split(':')[0]
    if (sourcePath && sourcePath !== state.path) {
      const option = $(`[data-testid=source-picker] option[value="${CSS.escape(sourcePath)}"]`)
      if (option) { $('[data-testid=source-picker]').value = sourcePath; loadSource(sourcePath).then(() => select(event.data.nodeId)) }
      return
    }
    select(event.data.nodeId)
  }
})

$('#cmstudio-canvas').addEventListener('load', () => { sendPreviewSettings(); syncCanvasSelection() })
window.addEventListener('error', (event) => status(event.message || '工作台前端发生错误', true))
for (const [axis, defaultValue] of Object.entries({ theme: 'studio', mode: 'dark', density: 'comfortable', layout: 'sidebar', device: 'desktop' })) {
  $(`[data-axis=${axis}]`).value = defaultValue
}
sendPreviewSettings()
loadSources().catch((error) => status(`启动工作台失败：${error.message}`, true))
