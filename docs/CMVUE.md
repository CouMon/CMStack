# CMVue

CMVue is the Vue 3 component library shipped with CMStack 0.2.3 Developer
Preview 1. The package version is 0.2.10. It provides accessible controls,
feedback and layout building blocks, forms, a data table, theme CSS, and an
optional theme-preference controller.

CMStack 0.2.3 Developer Preview 1 is intended for local developer evaluation. Current validation is primarily Windows-local. Linux full-application resource certification, public deployment validation, and full production certification are outside this release scope.

## Component catalog

The package exports 30 Vue components through dedicated import subpaths.
There is no barrel export.

| Component | Import |
| --- | --- |
| `CmButton` | `@cmvue/ui/button` |
| `CmField` | `@cmvue/ui/field` |
| `CmInput` | `@cmvue/ui/input` |
| `CmSelect` | `@cmvue/ui/select` |
| `CmCheckbox` | `@cmvue/ui/checkbox` |
| `CmRadio` | `@cmvue/ui/radio` |
| `CmSwitch` | `@cmvue/ui/switch` |
| `CmBadge` | `@cmvue/ui/badge` |
| `CmTooltip` | `@cmvue/ui/tooltip` |
| `CmModal` | `@cmvue/ui/modal` |
| `CmDrawer` | `@cmvue/ui/drawer` |
| `CmToast` | `@cmvue/ui/toast` |
| `CmSkeleton` | `@cmvue/ui/skeleton` |
| `CmEmpty` | `@cmvue/ui/empty` |
| `CmErrorState` | `@cmvue/ui/error-state` |
| `CmAppShell` | `@cmvue/ui/app-shell` |
| `CmSidebar` | `@cmvue/ui/sidebar` |
| `CmTopbar` | `@cmvue/ui/topbar` |
| `CmNavigation` | `@cmvue/ui/navigation` |
| `CmPageHeader` | `@cmvue/ui/page-header` |
| `CmCard` | `@cmvue/ui/card` |
| `CmTabs` | `@cmvue/ui/tabs` |
| `CmStatCard` | `@cmvue/ui/stat-card` |
| `CmDataTable` | `@cmvue/ui/data-table` |
| `CmForm` | `@cmvue/ui/form` |
| `CmFormItem` | `@cmvue/ui/form-item` |
| `CmDescriptions` | `@cmvue/ui/descriptions` |
| `CmFileUpload` | `@cmvue/ui/file-upload` |
| `CmDatePicker` | `@cmvue/ui/date-picker` |
| `CmFilterBar` | `@cmvue/ui/filter-bar` |

Import the package stylesheet entry points separately when needed. Component
styles are not all enabled by a global barrel import.

```ts
import CmButton from '@cmvue/ui/button'
import CmDataTable from '@cmvue/ui/data-table'
import '@cmvue/ui/theme.css'
```

The package also exports `@cmvue/ui/styles.css`, `@cmvue/ui/feedback.css`,
`@cmvue/ui/layout.css`, `@cmvue/ui/theme.css`, and `@cmvue/ui/theme`.

## Themes, modes, density, and layout

The theme API has six theme names: `minimal`, `developer`, `future`,
`enterprise`, `finance`, and `studio`. Mode preference can be `light`, `dark`,
or `system`. Density can be `compact`, `comfortable`, or `spacious`. Layout can
be `sidebar`, `topbar`, `rail`, `workspace`, or `focus`.

These values form 270 preference combinations. `system` mode follows the
browser color-scheme preference and resolves to light or dark. The layout value
is exposed as an attribute for application CSS. It does not create or rearrange
an application shell by itself.

Import the token stylesheet and create a controller in a browser application:

```ts
import '@cmvue/ui/theme.css'
import { createCmThemeController } from '@cmvue/ui/theme'

const theme = createCmThemeController()
theme.setPreferences({
  theme: 'developer',
  mode: 'system',
  density: 'comfortable',
  layout: 'sidebar',
})
```

The controller defaults to the document root and local storage. Pass
`storage: null` to disable persistence. Call `dispose()` when the owning
application is unmounted. The included palettes and tokens are implementation
inputs. Their presence does not imply visual approval.

## DataTable

`CmDataTable` accepts typed rows and column definitions with a stable `rowKey`.
Client pagination can filter, sort, and paginate the supplied rows. Server
pagination emits a query snapshot so the application can perform authorized
requests and replace the supplied page rows. It also supports row selection,
column visibility, ordering, resizing and fixed sides, loading/error/empty
states, summaries, row actions, and optional fixed-height virtual rendering.

```vue
<script setup lang="ts">
import { ref } from 'vue'
import CmDataTable from '@cmvue/ui/data-table'

type Row = { id: number; name: string }
const rows = ref<Row[]>([{ id: 1, name: 'Example' }])
const columns = [{ key: 'name', label: 'Name', sortable: true }]
</script>

<template>
  <CmDataTable :rows="rows" :columns="columns" row-key="id" />
</template>
```

The table's defaults include page 1, page size 20, search enabled, and row
selection enabled. For remote pagination, keep request state and authorization
in the application API. Do not use client summaries or `totalScope` as an
authorization boundary. Use a stable, non-sensitive `storageKey` only when
persisting display preferences.

## Component registration

The Agent Toolkit Design Bridge discovers components from the packages declared
in `[components].packages` in the application's `cmstack.toml`. It reads package
exports and Vue source declarations to report import paths, declared props,
detected slots, token references, markers, and source locations.

```powershell
cmstack ai design inspect
```

This registry is source-derived discovery metadata. It is not a complete type
checker and it does not certify visual approval. Use the Vue single-file
component source as the authority for exact props, events, slots, and behavior.

## License

CMVue is declared under MIT. Third-party packages retain their own licenses.
See the repository's `LICENSE`, `docs/DEPENDENCIES.md`, and the
`THIRD_PARTY_NOTICES.txt` shipped with CMStack for license details.
