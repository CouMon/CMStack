import { readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'
import { format, resolveConfig } from 'prettier'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../../../')
const sourcePath = resolve(root, 'design/proposals/tokens.v2.json')
const outputPath = resolve(root, 'packages/cmvue/src/theme.css')
const source = JSON.parse(readFileSync(sourcePath, 'utf8'))
const tokenName = (name) =>
  `--cm-${name.replaceAll('.', '-').replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`)}`
const lines = [
  '/* Generated from design/proposals/tokens.v2.json (proposal source; visual approval remains pending). */',
  ':root {',
]

for (const [group, values] of Object.entries(source.primitives ?? {})) {
  for (const [name, value] of Object.entries(values)) {
    const semanticGroup = group === 'fontFamily' ? 'font' : group
    lines.push(`  ${tokenName(`${semanticGroup}.${name}`)}: ${value};`)
  }
}
lines.push('}')

for (const [theme, definition] of Object.entries(source.themes)) {
  for (const [mode, tokens] of Object.entries(definition.modes)) {
    const selector = `[data-cm-theme="${theme}"][data-cm-mode="${mode}"]`
    lines.push(`${selector} {`)
    lines.push(`  color-scheme: ${mode};`)
    for (const [name, value] of Object.entries(tokens))
      lines.push(`  ${tokenName(name)}: ${value};`)
    for (const [name, value] of Object.entries(definition.geometry)) {
      lines.push(`  ${tokenName(name)}: ${value};`)
    }
    // Compatibility aliases consumed by the existing primitive components.
    lines.push(
      '  --cm-surface: var(--cm-bg-surface);',
      '  --cm-border: var(--cm-border-default);',
      '  --cm-accent: var(--cm-accent-primary);',
      '  --cm-on-accent: var(--cm-accent-fg);',
      '  --cm-danger: var(--cm-status-danger);',
      '  --cm-text: var(--cm-text-primary);',
      '  --cm-focus: var(--cm-accent-brand);',
    )
    lines.push('}')
  }
}

for (const [density, tokens] of Object.entries(source.density)) {
  lines.push(`[data-cm-density="${density}"] {`)
  for (const [name, value] of Object.entries(tokens)) {
    const kebab = name.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`)
    lines.push(`  --cm-${kebab}: ${value};`)
  }
  lines.push('}')
}

lines.push(
  ':root { --cm-radius: var(--cm-radius-md, 8px); }',
  '[data-cm-layout="sidebar"] { --cm-layout: sidebar; }',
  '[data-cm-layout="topbar"] { --cm-layout: topbar; }',
  '[data-cm-layout="rail"] { --cm-layout: rail; }',
  '[data-cm-layout="workspace"] { --cm-layout: workspace; }',
  '[data-cm-layout="focus"] { --cm-layout: focus; }',
  '',
)

const prettierOptions = (await resolveConfig(outputPath)) ?? {}
writeFileSync(
  outputPath,
  await format(lines.join('\n'), {
    ...prettierOptions,
    filepath: outputPath,
    singleQuote: false,
  }),
)
