# CMStudio development engine

CMStudio is an opt-in Vite development plugin. It runs only with Vite's `serve`
command and requires a loopback-bound dev server. It adds a dev-only template
source attribute, an authenticated same-origin local API, and a small client.
Vite's existing file watcher receives an explicit change event after a guarded
write so normal HMR reloads the changed component. Production builds do not run
the plugin or include the source marker or API.

```js
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { cmStudio } from '../../../packages/cmvue/studio/vite.mjs'

export default defineConfig({
  plugins: [
    cmStudio({
      workspace: '../../..',
      frontendSource: 'apps/reference/web/src',
      allowedPaths: ['apps/reference/web/src/pages'],
      python: 'python',
    }),
    vue(),
  ],
})
```

Use paths relative to the workspace. Set `allowedPaths` to the application
source directories the editor may change. Never include framework, generated,
configuration or credential paths. The editor resolves `vue/compiler-sfc` from
the consuming frontend. Python must be able to import the installed CMStack
development package. No Studio daemon, network listener, provider or application
runtime import is needed.

Import `/__cmstudio/client.mjs` from a development-only panel and create the
client with its exported `token`. `designContext(query)` reads the existing
Design Bridge and returns matching registered `@cmvue/ui` exports, tokens
used by those exports when the local specification is approved, and source and
input-status metadata. With no query it returns all registered CMVue exports
and approved tokens. Baseline tokens remain available through `cmstack ai
design inspect`, but this Studio query does not present them as approved. The
response marks visual approval as `UNVERIFIED`.
`locate(path)` returns Vue template element
IDs, tags, source lines, static text and attributes. `preview(path, nodeId,
operation)` supports `set_text`, `set_attribute` for `class`, `title`,
`aria-label` and `role`, and `set_token_style` for a small color property set.
Token edits require an approved `design-spec.json` with tokens. The result
contains the review ID, complete unified diff and proposed SHA-256. Show that
diff before calling `apply(reviewId, reviewedSha256)`. A changed source file,
specification, accepted-region list or review digest invalidates the write.

`versions(path)` lists retained source versions. `rollback(versionId)` returns
another review and diff. It applies only through the same explicit `apply` call,
and refuses if the current file no longer matches the version it would undo.
History is local to `.cmstack/studio/state.json`, excluded from production
packages and bounded to the latest 50 versions. The tool supports only static
template edits. It does not rewrite script logic, expressions, component
contracts, API code or generated files.

The marker is diagnostic metadata for dev canvas selection. It does not alter
the original SFC files or their production output. Vite transforms the source
in memory and the production build skips this plugin by its `serve` hook.
