import { createRequire } from 'node:module'
import { createHash } from 'node:crypto'
import path from 'node:path'

const allowedAttributes = new Set(['class', 'title', 'aria-label', 'role'])
const allowedStyleProperties = new Set([
  'color',
  'background-color',
  'border-color',
  'width',
  'height',
  'min-width',
  'max-width',
  'min-height',
  'max-height',
  'margin',
  'margin-top',
  'margin-right',
  'margin-bottom',
  'margin-left',
  'padding',
  'padding-top',
  'padding-right',
  'padding-bottom',
  'padding-left',
  'gap',
  'display',
  'align-items',
  'justify-content',
])

function compiler(frontend) {
  const require = createRequire(path.join(frontend, 'package.json'))
  return require(require.resolve('vue/compiler-sfc', { paths: [frontend] }))
}

function visit(node, output, parent = null) {
  if (!node || typeof node !== 'object') return
  const currentParent = node.type === 1 && node.loc && node.tagType !== 3 ? node : parent
  if (currentParent === node) {
    output.push(node)
    Object.defineProperty(node, '__cmStudioParent', { value: parent, configurable: true })
  }
  for (const child of node.children ?? []) visit(child, output, currentParent)
}

function stableId(sourcePath, element) {
  return createHash('sha256')
    .update(`${sourcePath}\0${element.tag}\0${element.loc.start.offset}`)
    .digest('hex')
    .slice(0, 20)
}

function readElement(sourcePath, element) {
  const attributes = {}
  for (const prop of element.props ?? []) {
    if (prop.type === 6) {
      attributes[prop.name] = prop.value?.content ?? true
    } else {
      attributes[`:${prop.arg?.content ?? 'dynamic'}`] = '[dynamic]'
    }
  }
  const text = (element.children ?? [])
    .filter((child) => child.type === 2)
    .map((child) => child.content)
    .join('')
    .trim()
  return {
    id: stableId(sourcePath, element),
    tag: element.tag,
    component: element.tagType === 1,
    parent_id: element.__cmStudioParent
      ? stableId(sourcePath, element.__cmStudioParent)
      : null,
    child_ids: element.__cmStudioChildIds ?? [],
    line: element.loc.start.line,
    end_line: element.loc.end.line,
    column: element.loc.start.column,
    text: text.slice(0, 200),
    attributes,
  }
}

function parse(source, sourcePath, frontend) {
  const { parse: parseSfc } = compiler(frontend)
  const parsed = parseSfc(source, { filename: sourcePath })
  if (parsed.errors.length) throw new Error('Invalid Vue single-file component')
  if (!parsed.descriptor.template) throw new Error('Vue component has no template')
  const elements = []
  visit(parsed.descriptor.template.ast, elements)
  for (const element of elements) {
    Object.defineProperty(element, '__cmStudioChildIds', {
      value: elements
        .filter((candidate) => candidate.__cmStudioParent === element)
        .map((candidate) => stableId(sourcePath, candidate)),
      configurable: true,
    })
  }
  return { elements, template: parsed.descriptor.template, descriptor: parsed.descriptor }
}

function find(elements, sourcePath, id) {
  return elements.find((element) => stableId(sourcePath, element) === id)
}

function escapeText(value) {
  return value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

function escapeAttribute(value) {
  return escapeText(value).replace(/"/g, '&quot;')
}

function validateStaticValue(value) {
  return typeof value === 'string'
    && value.length <= 160
    && !/[<>"'\r\n;{}]/.test(value)
    && !/\b(?:url|expression|javascript)\s*\(/i.test(value)
}

function componentImportMap(descriptor, frontend, sourcePath) {
  if (!descriptor.scriptSetup) return new Map()
  const { compileScript } = compiler(frontend)
  const compiled = compileScript(descriptor, { id: sourcePath })
  return new Map(
    Object.values(compiled.imports ?? {})
      .filter((entry) => (entry.source === '@cmvue/ui' || entry.source.startsWith('@cmvue/ui/')) && !entry.isType)
      .map((entry) => [entry.local, entry]),
  )
}

function normalizeRegisteredProps(value) {
  if (!Array.isArray(value)) throw new Error('Registered component props are invalid')
  const result = new Set()
  for (const prop of value) {
    const name = typeof prop === 'string' ? prop : prop?.name
    if (typeof name !== 'string' || !/^[A-Za-z][A-Za-z0-9]*$/.test(name) || /^on/i.test(name)) {
      throw new Error('Registered component props are invalid')
    }
    result.add(name)
  }
  return result
}

function validateRegisteredComponentDescriptor(descriptor, component, frontend, sourcePath, source) {
  if (!descriptor || typeof descriptor !== 'object' || Array.isArray(descriptor)
    || descriptor.name !== component
    || typeof descriptor.import_path !== 'string'
    || !/^@cmvue\/ui\/[A-Za-z0-9._/-]+$/.test(descriptor.import_path)
    || descriptor.import_path.slice('@cmvue/ui/'.length).split('/').some((part) => !part || part === '.' || part === '..')) {
    throw new Error('Registered component descriptor is invalid')
  }
  const imports = componentImportMap(parse(source, sourcePath, frontend).descriptor, frontend, sourcePath)
  const existing = imports.get(component)
  if (!existing || existing.source !== descriptor.import_path) {
    throw new Error('Component must be imported from its registered @cmvue/ui module')
  }
  return normalizeRegisteredProps(descriptor.props)
}

function serializeComponentProp(name, value) {
  if (typeof name !== 'string' || !/^[A-Za-z][A-Za-z0-9]*$/.test(name) || /^on/i.test(name)) {
    throw new Error('Component prop is invalid')
  }
  if (typeof value === 'string') {
    if (!validateStaticValue(value)) throw new Error('Component prop is invalid')
    return `${name}="${escapeAttribute(value)}"`
  }
  if (typeof value === 'boolean' || (typeof value === 'number' && Number.isFinite(value))) {
    return `:${name}="${String(value)}"`
  }
  throw new Error('Component prop must be a static scalar value')
}

function addRegisteredComponentImport(source, template, scriptSetup, component, importPath) {
  const statement = `import ${component} from '${importPath}'\n`
  if (scriptSetup) {
    return source.slice(0, scriptSetup.loc.start.offset)
      + statement
      + source.slice(scriptSetup.loc.start.offset)
  }
  const templateOpen = source.lastIndexOf('<template', template.loc.start.offset)
  if (templateOpen < 0) throw new Error('Could not locate the Vue template block')
  return source.slice(0, templateOpen)
    + `<script setup>\n${statement}</script>\n`
    + source.slice(templateOpen)
}

function resolveComponentImport(source, parsed, component, registered, frontend, sourcePath) {
  if (!registered) {
    if (!parsed.descriptor.scriptSetup) throw new Error('Component insertion requires script setup imports')
    const imports = componentImportMap(parsed.descriptor, frontend, sourcePath)
    if (!imports.has(component)) throw new Error('Component must be imported from @cmvue/ui')
    return source
  }
  if (!registered || typeof registered !== 'object' || Array.isArray(registered)
    || registered.name !== component
    || typeof registered.import_path !== 'string'
    || !/^@cmvue\/ui\/[A-Za-z0-9._/-]+$/.test(registered.import_path)
    || registered.import_path.slice('@cmvue/ui/'.length).split('/').some((part) => !part || part === '.' || part === '..')) {
    throw new Error('Registered component descriptor is invalid')
  }
  const imports = componentImportMap(parsed.descriptor, frontend, sourcePath)
  const existing = imports.get(component)
  if (existing) {
    if (existing.source !== registered.import_path) {
      throw new Error('Registered component name is already imported from another module')
    }
    return source
  }
  const setup = parsed.descriptor.scriptSetup
  return addRegisteredComponentImport(source, parsed.template, setup, component, registered.import_path)
}

function siblingsOf(elements, parent) {
  return elements.filter((element) => element.__cmStudioParent === parent)
}

function insertionOffset(source, template, parent, siblings, index) {
  if (index < siblings.length) return siblings[index].loc.start.offset
  if (parent) {
    if (parent.loc.source.trimEnd().endsWith('/>')) throw new Error('Cannot insert into a self-closing element')
    const close = source.lastIndexOf('</', parent.loc.end.offset)
    if (close < parent.loc.start.offset) throw new Error('Cannot locate parent closing tag')
    return close
  }
  const templateEnd = template.loc.end.offset
  return templateEnd
}

function moveSibling(source, siblings, element, destinationIndex) {
  if (!Number.isInteger(destinationIndex) || destinationIndex < 0 || destinationIndex >= siblings.length) {
    throw new Error('Sibling index is invalid')
  }
  const currentIndex = siblings.indexOf(element)
  if (currentIndex < 0) throw new Error('Element is not a sibling of the requested parent')
  if (currentIndex === destinationIndex) return source
  const ordered = [...siblings]
  ordered.splice(currentIndex, 1)
  ordered.splice(destinationIndex, 0, element)
  const start = siblings[0].loc.start.offset
  const end = siblings.at(-1).loc.end.offset
  const gaps = []
  for (let index = 0; index < siblings.length - 1; index += 1) {
    gaps.push(source.slice(siblings[index].loc.end.offset, siblings[index + 1].loc.start.offset))
  }
  let replacement = source.slice(ordered[0].loc.start.offset, ordered[0].loc.end.offset)
  for (let index = 1; index < ordered.length; index += 1) {
    replacement += gaps[index - 1]
      + source.slice(ordered[index].loc.start.offset, ordered[index].loc.end.offset)
  }
  return source.slice(0, start) + replacement + source.slice(end)
}

function applyEdit(source, sourcePath, element, operation, approvedTokens) {
  if (!operation || typeof operation !== 'object' || Array.isArray(operation)) {
    throw new Error('Invalid edit operation')
  }
  if (operation.kind === 'set_text') {
    const texts = (element.children ?? []).filter((child) => child.type === 2)
    if (texts.length !== 1 || (element.children ?? []).some((child) => child.type === 5)) {
      throw new Error('Text edits require one static text child')
    }
    const child = texts[0]
    const value = operation.value
    if (typeof value !== 'string' || value.length > 500 || /[<>]/.test(value)) {
      throw new Error('Text value is invalid')
    }
    return source.slice(0, child.loc.start.offset) + escapeText(value) + source.slice(child.loc.end.offset)
  }
  if (operation.kind === 'set_attribute') {
    const { name, value } = operation
    if (!allowedAttributes.has(name) || typeof value !== 'string' || value.length > 300) {
      throw new Error('Attribute edit is not allowed')
    }
    if (/[<>\"\r\n]/.test(value)) throw new Error('Attribute value is invalid')
    const existing = (element.props ?? []).find((prop) => prop.type === 6 && prop.name === name)
    if (existing) {
      if (!existing.value) throw new Error('Boolean attributes cannot be edited')
      const start = existing.value.loc.start.offset + 1
      const end = existing.value.loc.end.offset - 1
      return source.slice(0, start) + escapeAttribute(value) + source.slice(end)
    }
    const beforeClose = element.loc.end.offset - (element.loc.source.endsWith('/>') ? 2 : 1)
    return `${source.slice(0, beforeClose)} ${name}="${escapeAttribute(value)}"${source.slice(beforeClose)}`
  }
  if (operation.kind === 'set_component_prop') {
    if (element.tagType !== 1) throw new Error('Component prop edits require a CMVue component')
    const descriptor = operation.component_descriptor
    const registeredProps = validateRegisteredComponentDescriptor(
      descriptor,
      element.tag,
      operation.__frontend,
      sourcePath,
      source,
    )
    const name = operation.name ?? operation.prop
    if (!registeredProps.has(name)) throw new Error('Component prop is not registered')
    const serialized = serializeComponentProp(name, operation.value)
    const staticProp = (element.props ?? []).find((prop) => prop.type === 6 && prop.name === name)
    const dynamicProp = (element.props ?? []).find(
      (prop) => prop.type === 7 && prop.arg?.content === name,
    )
    if (dynamicProp) throw new Error('Dynamic component props cannot be edited')
    if (staticProp) {
      if (!staticProp.value) {
        if (typeof operation.value !== 'boolean') {
          throw new Error('Boolean component props require a boolean value')
        }
        return source.slice(0, staticProp.loc.start.offset)
          + serialized
          + source.slice(staticProp.loc.end.offset)
      }
      if (typeof operation.value !== 'string') {
        const start = staticProp.loc.start.offset
        const end = staticProp.loc.end.offset
        return source.slice(0, start) + serialized + source.slice(end)
      }
      const start = staticProp.value.loc.start.offset + 1
      const end = staticProp.value.loc.end.offset - 1
      return source.slice(0, start) + escapeAttribute(operation.value) + source.slice(end)
    }
    const beforeClose = element.loc.end.offset - (element.loc.source.endsWith('/>') ? 2 : 1)
    return `${source.slice(0, beforeClose)} ${serialized}${source.slice(beforeClose)}`
  }
  if (operation.kind === 'set_token_style') {
    const { property, token } = operation
    if (!['color', 'background-color', 'border-color'].includes(property)
      || typeof token !== 'string'
      || !/^[A-Za-z0-9_-]{1,80}$/.test(token)
      || !Object.hasOwn(approvedTokens, token)) {
      throw new Error('Style must use a token from the approved design specification')
    }
    const style = (element.props ?? []).find((prop) => prop.type === 6 && prop.name === 'style')
    if ((element.props ?? []).some((prop) => prop.type === 7 && prop.arg?.content === 'style')) {
      throw new Error('Dynamic style bindings cannot be edited')
    }
    if (style && style.value) {
      const content = style.value.content
      const declaration = new RegExp(`(^|;)\\s*${property}\\s*:[^;]*`)
      const replacement = `$1 ${property}: var(--cm-${token})`
      const next = declaration.test(content)
        ? content.replace(declaration, replacement)
        : `${content.trim().replace(/;?$/, ';')} ${property}: var(--cm-${token});`
      const start = style.value.loc.start.offset + 1
      const end = style.value.loc.end.offset - 1
      return source.slice(0, start) + next.trim() + source.slice(end)
    }
    const beforeClose = element.loc.end.offset - (element.loc.source.endsWith('/>') ? 2 : 1)
    return `${source.slice(0, beforeClose)} style="${property}: var(--cm-${token})"${source.slice(beforeClose)}`
  }
  if (operation.kind === 'set_static_style') {
    const { property, value } = operation
    if (!allowedStyleProperties.has(property) || !validateStaticValue(value)) {
      throw new Error('Static style edit is invalid')
    }
    const style = (element.props ?? []).find((prop) => prop.type === 6 && prop.name === 'style')
    if ((element.props ?? []).some((prop) => prop.type === 7 && prop.arg?.content === 'style')) {
      throw new Error('Dynamic style bindings cannot be edited')
    }
    if (style && !style.value) throw new Error('Boolean style attributes cannot be edited')
    const current = style?.value?.content ?? ''
    const escapedProperty = property.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    const declaration = new RegExp(`(^|;)\\s*${escapedProperty}\\s*:[^;]*`, 'i')
    const next = declaration.test(current)
      ? current.replace(declaration, `$1 ${property}: ${value}`)
      : `${current.trim().replace(/;?$/, ';')} ${property}: ${value};`
    if (style) {
      const start = style.value.loc.start.offset + 1
      const end = style.value.loc.end.offset - 1
      return source.slice(0, start) + escapeAttribute(next.trim()) + source.slice(end)
    }
    const beforeClose = element.loc.end.offset - (element.loc.source.endsWith('/>') ? 2 : 1)
    return `${source.slice(0, beforeClose)} style="${escapeAttribute(`${property}: ${value}`)}"${source.slice(beforeClose)}`
  }
  if (operation.kind === 'delete_node') {
    if (!element.__cmStudioParent) throw new Error('The template root element cannot be deleted')
    return source.slice(0, element.loc.start.offset) + source.slice(element.loc.end.offset)
  }
  if (operation.kind === 'insert_component') {
    const { component, parent_id = null, index, props = {}, text = '' } = operation
    const parsed = parse(source, sourcePath, operation.__frontend)
    const parent = parent_id ? find(parsed.elements, sourcePath, parent_id) : null
    if (parent_id && !parent) throw new Error('Parent locator is stale')
    if (typeof component !== 'string' || !/^[A-Za-z][A-Za-z0-9]*$/.test(component)) {
      throw new Error('CMVue component name is invalid')
    }
    const registeredProps = operation.component_descriptor
      ? normalizeRegisteredProps(operation.component_descriptor.props)
      : null
    if (registeredProps) {
      for (const name of Object.keys(props)) {
        if (!registeredProps.has(name)) throw new Error('Component prop is not registered')
      }
    }
    const withImport = resolveComponentImport(
      source,
      parsed,
      component,
      operation.component_descriptor,
      operation.__frontend,
      sourcePath,
    )
    if (!Number.isInteger(index) || index < 0) throw new Error('Insertion index is invalid')
    if (!props || typeof props !== 'object' || Array.isArray(props) || Object.keys(props).length > 20) {
      throw new Error('Component props are invalid')
    }
    const serializedProps = Object.entries(props).map(([name, value]) => {
      if (!['string', 'number', 'boolean'].includes(typeof value)
        || (typeof value === 'number' && !Number.isFinite(value))) {
        throw new Error('Component prop must be a static scalar value')
      }
      if (!/^[A-Za-z][A-Za-z0-9-]*$/.test(name) || /^on/i.test(name)
        || !validateStaticValue(String(value))) throw new Error('Component prop is invalid')
      return typeof value === 'string'
        ? ` ${name}="${escapeAttribute(value)}"`
        : ` :${name}="${String(value)}"`
    }).join('')
    if (typeof text !== 'string' || text.length > 500 || /[<>]/.test(text)) {
      throw new Error('Component text is invalid')
    }
    const insertedSource = withImport === source ? source : withImport
    const refreshed = withImport === source ? parsed : parse(withImport, sourcePath, operation.__frontend)
    const importShift = withImport.length - source.length
    const refreshedParent = parent
      ? refreshed.elements.find((candidate) => candidate.tag === parent.tag
        && candidate.loc.start.offset === parent.loc.start.offset + importShift)
      : null
    if (parent_id && !refreshedParent) throw new Error('Parent locator is stale')
    const siblings = siblingsOf(refreshed.elements, refreshedParent)
    if (index > siblings.length) throw new Error('Insertion index is outside the sibling range')
    if (refreshedParent && refreshedParent.loc.source.trimEnd().endsWith('/>')) throw new Error('Cannot insert into a self-closing element')
    const offset = insertionOffset(insertedSource, refreshed.template, refreshedParent, siblings, index)
    const markup = text ? `<${component}${serializedProps}>${escapeText(text)}</${component}>` : `<${component}${serializedProps} />`
    return insertedSource.slice(0, offset) + markup + insertedSource.slice(offset)
  }
  if (operation.kind === 'move_node') {
    const { parent_id = null, index } = operation
    const parsed = parse(source, sourcePath, operation.__frontend)
    const parent = parent_id ? find(parsed.elements, sourcePath, parent_id) : null
    if (parent_id && !parent) throw new Error('Parent locator is stale')
    if (element.__cmStudioParent !== parent) throw new Error('Cross-parent moves are not allowed')
    const siblings = siblingsOf(parsed.elements, parent).sort((left, right) => left.loc.start.offset - right.loc.start.offset)
    return moveSibling(source, siblings, element, index)
  }
  throw new Error('Unsupported edit operation')
}

function annotate(source, sourcePath, elements) {
  const changes = elements
    .map((element) => {
      const start = element.loc.start.offset
      const relative = source.slice(start, start + 1) === '<' ? start + 1 + element.tag.length : start
      return {
        offset: relative,
        value: ` data-cm-studio-node-id="${stableId(sourcePath, element)}" data-cm-studio-source="${escapeAttribute(`${sourcePath}:${element.loc.start.line}`)}"`,
      }
    })
    .sort((a, b) => b.offset - a.offset)
  let result = source
  for (const change of changes) {
    if (!result.startsWith('>', change.offset) && !result.startsWith(' ', change.offset)) {
      throw new Error('Could not annotate Vue source location')
    }
    result = result.slice(0, change.offset) + change.value + result.slice(change.offset)
  }
  return result
}

let input = ''
for await (const chunk of process.stdin) input += chunk
try {
  const request = JSON.parse(input)
  const sourcePath = request.path ?? ''
  const source = request.text
  if (typeof source !== 'string') throw new Error('Missing Vue source')
  if (request.action === 'restore') {
    if (typeof request.new_text !== 'string') throw new Error('Missing restore source')
    process.stdout.write(JSON.stringify({ text: request.new_text }))
  } else {
      const parsed = parse(source, sourcePath, request.vue_module_root ?? request.frontend)
      const { elements } = parsed
    const element = request.node_id ? find(elements, sourcePath, request.node_id) : null
    if (request.action === 'locate') {
      process.stdout.write(
        JSON.stringify({ elements: elements.map((node) => readElement(sourcePath, node)) }),
      )
    } else if (request.action === 'edit') {
      if (!element) throw new Error('Element locator is stale')
      const operation = { ...request.operation, __frontend: request.vue_module_root ?? request.frontend }
      const text = applyEdit(source, sourcePath, element, operation, request.approved_tokens ?? {})
      const updated = parse(text, sourcePath, request.vue_module_root ?? request.frontend)
      const nextElement = find(updated.elements, sourcePath, request.node_id)
      process.stdout.write(
        JSON.stringify({
          text,
          element: nextElement ? readElement(sourcePath, nextElement) : readElement(sourcePath, element),
        }),
      )
    } else if (request.action === 'annotate') {
      process.stdout.write(JSON.stringify({ text: annotate(source, sourcePath, elements) }))
    } else {
      throw new Error('Unknown SFC action')
    }
  }
} catch (error) {
  process.stderr.write(String(error?.message ?? error))
  process.exitCode = 2
}
