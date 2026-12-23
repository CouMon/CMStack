# CMStudio

CMStudio is an opt-in development workbench for editing real Vue single-file
components. It combines the CMVue component registry and Design Bridge with
source-aware editing, Change Guard review, Vite HMR, and bounded local version
history. CMStudio is a development-time tool. The Vite integration runs only
for the `serve` command and is excluded from normal production builds.

CMStack 0.2.3 Developer Preview 1 is intended for local developer evaluation. Current validation is primarily Windows-local. Linux full-application resource certification, public deployment validation, and full production certification are outside this release scope.

## Editing flow

The workbench offers a canvas and a component tree for selecting a component in
the current Vue template. Selection displays its source file and location.
Supported declared component props can be edited through the Props panel.
Component insertion uses the Design Bridge registry and may add the registered
component import when the SFC uses `<script setup>`.

Edits are parsed through Vue SFC/template ASTs. The editor generates a proposed
source change and a unified diff. It does not overwrite dynamic props,
expressions, or dynamic styles. Review the full diff and its source digest
before applying it. Once a guarded write succeeds, Vite is notified so its
normal HMR flow can update the canvas.

The workbench is intended for bounded static template changes. It does not
rewrite script logic, API code, or generated files. Keep the `allowedPaths`
setting narrow and limited to files intended for editing.

## Guard, snapshots, and versions

Change Guard checks that the target is in scope, the captured source snapshot
is current, and the edit does not overlap a locked accepted region. Each
proposed write is reviewed against the source digest. A stale or out-of-scope
proposal is rejected and should be reconciled before preparing another change.

After an applied edit, CMStudio stores a bounded local source version. The
versions view lists retained versions and can compare two source snapshots.
Rollback creates another reviewed diff and still requires explicit application.
Rollback refuses when the current source has changed since the selected version.
The local history is a recovery aid, not a substitute for source control.

## Enabling in a Vite development configuration

The CMVue package exports the Vite plugin from `@cmvue/ui/studio/vite`. The
consuming frontend must provide Vue and `vue/compiler-sfc`. Python must be able
to import the CMStack development package.

With the generated application layout, edit `web/vite.config.ts`. From the
application root, point `CMSTACK_PYTHON` at the Python environment where the
Core wheel is installed, then start the frontend development server.

```powershell
$env:CMSTACK_PYTHON = $python
pnpm --dir web dev
```

```js
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { cmStudio } from '@cmvue/ui/studio/vite'

export default defineConfig({
  plugins: [
    cmStudio({
      workspace: '..',
      frontendSource: 'web/src',
      allowedPaths: ['web/src/pages'],
      python: process.env.CMSTACK_PYTHON || 'python',
    }),
    vue(),
  ],
})
```

Vite runs from the `web` directory, while `workspace: '..'` anchors the plugin
at the generated application root. Use paths relative to that workspace. Keep
framework, generated, configuration, and credential files outside the edit
allowlist. The plugin is only enabled by Vite's development `serve` command.

## Production separation

The integration is skipped for production builds. Source markers, the editor
API, and development snapshots are not part of ordinary production output.
Verify the consuming application's build with its production-strip check.
CMStudio is not a runtime low-code editor and does not need to be deployed with
the business application.

## License

CMStudio is part of CMStack and CMVue, both declared under MIT. Third-party
components retain their own licenses. See the root `LICENSE` and
`docs/DEPENDENCIES.md`.
