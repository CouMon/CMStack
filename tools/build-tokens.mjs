import { readFileSync, mkdirSync, writeFileSync } from 'node:fs'
const tokens = JSON.parse(readFileSync('apps/reference/design/baseline-tokens.json', 'utf8'))
const css =
  '/* Generated from reference baseline-tokens.json; do not edit. */\n:root {\n' +
  Object.entries(tokens)
    .filter(([key]) => !key.startsWith('_'))
    .map(([key, value]) => `  --cm-${key}: ${value};`)
    .join('\n') +
  '\n}\n'
mkdirSync('apps/reference/web/src/generated', { recursive: true })
writeFileSync('apps/reference/web/src/generated/tokens.css', css)
