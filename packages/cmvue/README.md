# CMVue UI (`@cmvue/ui`)

A lightweight Vue 3 component library for CMStack applications. This package provides accessible controls, feedback, layout and form building blocks, a data table, theme CSS and a small theme-preference controller. The Chinese and English guides below describe the package exports and current source API.

面向 CMStack 应用的轻量 Vue 3 组件库，提供可访问的基础控件、反馈、布局、表单、数据表格、主题 CSS 和主题偏好控制器。以下中英文说明对应当前包导出与源码 API。

> **Design status / 设计状态:** The CSS tokens and six theme palettes are implementation inputs whose visual approval is still pending with the Owner. Their presence in this package or the component registry does not mean they are approved. / CSS Token 与六套主题配色仍待 Owner 进行视觉审批。它们出现在包或组件注册表中不代表已经获批。

## Install / 安装

```sh
pnpm add @cmvue/ui vue
```

`vue` is a peer dependency (`^3.5.22`) and must be provided by the consuming application. `reka-ui` (`2.12.0`) is a package runtime dependency used by `CmTooltip`; install the package normally so the package manager resolves it. / `vue` 是 peer dependency（`^3.5.22`），由使用方应用提供。`reka-ui`（`2.12.0`）是 `CmTooltip` 使用的运行时依赖，正常安装本包即可由包管理器解析。

Import only the controls used by a page. Each Vue component has a dedicated package subpath; the CSS files are separate side-effect exports. / 按页面导入实际使用的组件。每个 Vue 组件都有独立子路径，CSS 通过单独的副作用导出导入。

```ts
import CmButton from '@cmvue/ui/button'
import CmCard from '@cmvue/ui/card'
import CmInput from '@cmvue/ui/input'
import '@cmvue/ui/styles.css'
import '@cmvue/ui/theme.css'
```

`styles.css` contains base control styles. `feedback.css` contains modal/drawer styles. `layout.css` contains shell/layout styles. Component SFCs import their needed feedback or layout CSS themselves. `theme.css` contains design tokens and theme selectors. Import `theme.css` once at the application entry when using the theme controller or token-based styling. These stylesheet exports are all opt-in. / `styles.css` 包含基础控件样式；`feedback.css` 包含弹窗与抽屉样式；`layout.css` 包含应用框架与布局样式。组件 SFC 会自行导入所需的 feedback/layout 样式。`theme.css` 提供设计 Token 和主题选择器。使用主题控制器或基于 Token 的样式时，在应用入口导入一次 `theme.css`。所有样式入口均需显式导入。

## Quick start / 快速开始

```vue
<script setup lang="ts">
import { ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmCard from '@cmvue/ui/card'
import CmFormItem from '@cmvue/ui/form-item'
import CmInput from '@cmvue/ui/input'

const name = ref('')
</script>

<template>
  <CmCard title="Profile" description="Update your display name">
    <CmFormItem label="Name" required v-slot="{ id, errorId, invalid }">
      <CmInput :id="id" v-model="name" :aria-describedby="errorId" :invalid="invalid" />
    </CmFormItem>
    <template #footer><CmButton type="submit">Save</CmButton></template>
  </CmCard>
</template>
```

Use `CmForm` when you need native form submission/reset events. Validation and request handling stay in the consuming application. / 需要原生表单提交和重置事件时使用 `CmForm`。校验与请求处理由使用方应用负责。

## Component catalog / 组件目录

Props shown here are the component-declared public props. Components also forward native attributes where their source does so. Slots are named slots; `default` means the default slot. Event names are emitted by the component. See each linked source for complete TypeScript types and behavior. / 表中 Props 为组件显式声明的公开属性。部分组件还会按源码行为透传原生属性。Slots 中的 `default` 表示默认插槽。事件列列出组件发出的事件。完整类型与行为请查看源码。

| Component / 组件 | Import / 导入            | Public props / 公开属性                                                                                                                        | Slots / 插槽                                                                          | Events / 事件                                                                                                                                                       | Source / 源码                                  |
| ---------------- | ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------- |
| `CmAppShell`     | `@cmvue/ui/app-shell`    | `layout`: sidebar/topbar/rail/workspace/focus; `sidebarLabel`, `mainLabel`                                                                     | `topbar`, `sidebar`, `page-header`, `default`, `footer`                               | —                                                                                                                                                                   | [`CmAppShell.vue`](src/CmAppShell.vue)         |
| `CmBadge`        | `@cmvue/ui/badge`        | `tone`: neutral/accent/success/warning/danger                                                                                                  | `default`                                                                             | —                                                                                                                                                                   | [`CmBadge.vue`](src/CmBadge.vue)               |
| `CmButton`       | `@cmvue/ui/button`       | `variant`: primary/secondary/danger; `loading`, `disabled`, `type`: button/submit                                                              | `default`                                                                             | —                                                                                                                                                                   | [`CmButton.vue`](src/CmButton.vue)             |
| `CmCard`         | `@cmvue/ui/card`         | `title`, `description`; `variant`: default/subtle; `as`: section/article/div                                                                   | `header`, `default`, `footer`                                                         | —                                                                                                                                                                   | [`CmCard.vue`](src/CmCard.vue)                 |
| `CmCheckbox`     | `@cmvue/ui/checkbox`     | `id`, `name`, `value`: string/number, `disabled`, `required`, `indeterminate`; `v-model`: boolean or array of string/number                    | —                                                                                     | `update:modelValue`                                                                                                                                                 | [`CmCheckbox.vue`](src/CmCheckbox.vue)         |
| `CmDataTable`    | `@cmvue/ui/data-table`   | See [CmDataTable](#cmdatatable) / 见下文                                                                                                       | `filters`, `actions`, `batch-actions`, `cell`, `loading`, `error`, `empty`, `summary` | `update:page`, `update:page-size`, `update:search`, `update:filters`, `update:sort`, `query-change`, `selection-change`, `row-contextmenu`, `row-action`, `retry`, `density-change` | [`CmDataTable.vue`](src/CmDataTable.vue)       |
| `CmDatePicker`   | `@cmvue/ui/date-picker`  | `id`, `name`, `min`, `max` (date strings), `disabled`, `required`, `invalid`; `v-model`: string or null                                        | —                                                                                     | `update:modelValue`                                                                                                                                                 | [`CmDatePicker.vue`](src/CmDatePicker.vue)     |
| `CmDescriptions` | `@cmvue/ui/descriptions` | `items`, `columns`, `bordered`, `loading`, `error`, `emptyText`                                                                                | `loading`, `empty`, `label-{item.key}`, `{item.key}`                                  | —                                                                                                                                                                   | [`CmDescriptions.vue`](src/CmDescriptions.vue) |
| `CmDrawer`       | `@cmvue/ui/drawer`       | required `modelValue`, `title`; `side`: left/right; `description`, `closeOnEscape`, `closeOnBackdrop`                                          | `default`, `footer`                                                                   | `update:modelValue`, `close` (escape/backdrop/close-button)                                                                                                         | [`CmDrawer.vue`](src/CmDrawer.vue)             |
| `CmEmpty`        | `@cmvue/ui/empty`        | `title`, `description`, `icon`; `headingLevel`: 2–6 (default 2; invalid runtime values fall back to 2)                                         | `default` (actions)                                                                   | —                                                                                                                                                                   | [`CmEmpty.vue`](src/CmEmpty.vue)               |
| `CmErrorState`   | `@cmvue/ui/error-state`  | `title`, `description`, `retryLabel`, `retrying`, `retryable`                                                                                  | `default` (custom retry content)                                                      | `retry`                                                                                                                                                             | [`CmErrorState.vue`](src/CmErrorState.vue)     |
| `CmField`        | `@cmvue/ui/field`        | required `id`, `label`; `error`                                                                                                                | `default`                                                                             | —                                                                                                                                                                   | [`CmField.vue`](src/CmField.vue)               |
| `CmFileUpload`   | `@cmvue/ui/file-upload`  | `id`, `name`, `accept`, `disabled`, `multiple`, `required`, `maxFiles`, `maxSize`, `hint`; `v-model`: `File[]`                                 | `default` (trigger label)                                                             | `update:modelValue`, `change`, `error`                                                                                                                              | [`CmFileUpload.vue`](src/CmFileUpload.vue)     |
| `CmFilterBar`    | `@cmvue/ui/filter-bar`   | `label`, `disabled`, `loading`                                                                                                                 | `default`, `actions`                                                                  | `submit`, `reset`                                                                                                                                                   | [`CmFilterBar.vue`](src/CmFilterBar.vue)       |
| `CmForm`         | `@cmvue/ui/form`         | `disabled`, `loading`, `name`                                                                                                                  | `default`                                                                             | `submit`, `reset`                                                                                                                                                   | [`CmForm.vue`](src/CmForm.vue)                 |
| `CmFormItem`     | `@cmvue/ui/form-item`    | `id`, `label`, `required`, `optionalText`, `hint`, `error`                                                                                     | `default` scoped with `id`, `hintId`, `errorId`, `invalid`                            | —                                                                                                                                                                   | [`CmFormItem.vue`](src/CmFormItem.vue)         |
| `CmInput`        | `@cmvue/ui/input`        | `id`, `name`, `type`, `placeholder`, `disabled`, `readonly`, `required`, `invalid`, `autocomplete`, `inputmode`; `v-model`: string/number/null | —                                                                                     | `update:modelValue`                                                                                                                                                 | [`CmInput.vue`](src/CmInput.vue)               |
| `CmModal`        | `@cmvue/ui/modal`        | required `modelValue`, `title`; `description`, `labelledBy`, `describedBy`, `closeOnEscape`, `closeOnBackdrop`                                 | `default`, `footer`                                                                   | `update:modelValue`, `close` (escape/backdrop/close-button)                                                                                                         | [`CmModal.vue`](src/CmModal.vue)               |
| `CmNavigation`   | `@cmvue/ui/navigation`   | required `items`; `label`, `orientation`: vertical/horizontal                                                                                  | `item` scoped with `item`                                                             | `select` with item                                                                                                                                                  | [`CmNavigation.vue`](src/CmNavigation.vue)     |
| `CmPageHeader`   | `@cmvue/ui/page-header`  | required `title`; `description`, `eyebrow`                                                                                                     | `meta`, `actions`                                                                     | —                                                                                                                                                                   | [`CmPageHeader.vue`](src/CmPageHeader.vue)     |
| `CmRadio`        | `@cmvue/ui/radio`        | `id`, `name`, required `value`: string/number, `disabled`, `required`; `v-model`: string/number/null                                           | —                                                                                     | `update:modelValue`                                                                                                                                                 | [`CmRadio.vue`](src/CmRadio.vue)               |
| `CmSelect`       | `@cmvue/ui/select`       | `id`, `name`, `disabled`, `required`, `invalid`; `v-model`: string/number/null                                                                 | `default` (native `<option>` elements)                                                | `update:modelValue`                                                                                                                                                 | [`CmSelect.vue`](src/CmSelect.vue)             |
| `CmSidebar`      | `@cmvue/ui/sidebar`      | `label`, `collapsed`                                                                                                                           | `header`, `default`, `footer`                                                         | —                                                                                                                                                                   | [`CmSidebar.vue`](src/CmSidebar.vue)           |
| `CmSkeleton`     | `@cmvue/ui/skeleton`     | `lines`, `shape`: text/circle/rect, `label`, `width`                                                                                           | —                                                                                     | —                                                                                                                                                                   | [`CmSkeleton.vue`](src/CmSkeleton.vue)         |
| `CmStatCard`     | `@cmvue/ui/stat-card`    | required `label`, `value`; `detail`, `trend`, `trendDirection`: up/down/neutral                                                                | `icon`, `footer`                                                                      | —                                                                                                                                                                   | [`CmStatCard.vue`](src/CmStatCard.vue)         |
| `CmSwitch`       | `@cmvue/ui/switch`       | `id`, `name`, `disabled`, `required`; `v-model`: boolean                                                                                       | —                                                                                     | `update:modelValue`                                                                                                                                                 | [`CmSwitch.vue`](src/CmSwitch.vue)             |
| `CmTabs`         | `@cmvue/ui/tabs`         | required `tabs`; `modelValue`, `label`, `activation`: automatic/manual                                                                         | `default` scoped with `activeValue`, `empty`                                          | `update:modelValue`, `change`                                                                                                                                       | [`CmTabs.vue`](src/CmTabs.vue)                 |
| `CmToast`        | `@cmvue/ui/toast`        | required `message`; `title`, `tone`: info/success/warning/error, `dismissible`, `placement`: inline/viewport                                                                 | `default`                                                                             | `dismiss`                                                                                                                                                           | [`CmToast.vue`](src/CmToast.vue)               |
| `CmTooltip`      | `@cmvue/ui/tooltip`      | required `text`; `side`: top/right/bottom/left, `delayDuration`, `disabled`                                                                    | `trigger`, `default` (tooltip content)                                                | —                                                                                                                                                                   | [`CmTooltip.vue`](src/CmTooltip.vue)           |
| `CmTopbar`       | `@cmvue/ui/topbar`       | `title`, `label`                                                                                                                               | `brand`, `default`, `actions`                                                         | —                                                                                                                                                                   | [`CmTopbar.vue`](src/CmTopbar.vue)             |

## CmDataTable / 数据表格

`CmDataTable` consumes typed `rows`, `columns` and a stable `rowKey`. It supports client-side filtering/sorting/pagination or server-side pagination with request events, selectable rows, resizable/reorderable/visible/fixed columns, optional virtual rendering, and loading/error/empty states. In server mode, the application owns the request and must replace the supplied page rows when the query state changes. / `CmDataTable` 接收类型化的 `rows`、`columns` 和稳定的 `rowKey`。支持客户端筛选/排序/分页，或由请求事件驱动的服务端分页；还支持行选择、列宽调整/重排/显隐/固定、可选虚拟渲染，以及加载、失败、空态。服务端模式下，请求由应用负责，查询条件变化后应替换传入的当前页数据。

```vue
<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmDataTable from '@cmvue/ui/data-table'

type Invoice = { id: number; number: string; amount: number }
type ServerQuery = {
  page: number
  pageSize: number
  search: string
  filters: Record<string, string>
  sort: { key: string; direction: 'asc' | 'desc' } | null
}
const rows = ref<Invoice[]>([])
const page = ref(1)
const pageSize = ref(20)
const total = ref<number>()
const sort = ref<{ key: string; direction: 'asc' | 'desc' } | null>(null)
const search = ref('')
const filters = ref<Record<string, string>>({})
const summary = ref<{ amountTotal: number } | undefined>()
const loading = ref(false)
const error = ref('')
let newestRequest = 0
const columns = [
  { key: 'number', label: 'Invoice', sortable: true, filterable: true },
  {
    key: 'amount',
    label: 'Amount',
    sortable: true,
    align: 'end' as const,
    format: (value: unknown) =>
      new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(Number(value)),
  },
]

async function loadPage(query: ServerQuery) {
  const requestId = ++newestRequest
  loading.value = true
  error.value = ''
  total.value = undefined
  summary.value = undefined
  try {
    const response = await fetchInvoices(query)
    if (requestId !== newestRequest) return
    rows.value = response.rows
    total.value = response.total
    summary.value = response.summary
  } catch {
    if (requestId !== newestRequest) return
    error.value = 'Could not load invoices'
    rows.value = []
  } finally {
    if (requestId === newestRequest) loading.value = false
  }
}

function loadCurrentPage() {
  return loadPage({
    page: page.value,
    pageSize: pageSize.value,
    search: search.value,
    filters: filters.value,
    sort: sort.value,
  })
}

onMounted(loadCurrentPage)
</script>

<template>
  <CmDataTable
    :rows="rows"
    :columns="columns"
    row-key="id"
    pagination="server"
    :page="page"
    :page-size="pageSize"
    :total="total"
    total-scope="all-matching"
    :summary-data="summary"
    :sort="sort"
    :loading="loading"
    :error="error"
    storage-key="invoices-table:v1"
    @update:page="page = $event"
    @update:page-size="pageSize = $event"
    @update:search="search = $event"
    @update:filters="filters = $event"
    @update:sort="sort = $event"
    @query-change="loadPage"
    @retry="loadCurrentPage"
    @selection-change="(keys, selectedRows) => console.log(keys, selectedRows)"
  >
    <template #summary="{ scope, total, summaryData }">
      <span v-if="scope === 'all-matching'"
        >{{ total }} matching invoices · {{ summaryData?.amountTotal }}</span
      >
    </template>
    <template #cell="{ row, column, value }">
      <a v-if="column.key === 'number'" :href="`/invoices/${row.id}`">{{ value }}</a>
      <span v-else>{{ value }}</span>
    </template>
  </CmDataTable>
</template>
```

The sample uses `fetchInvoices` as an application-owned adapter; implement it with the app's typed API client and its actual response contract. Avoid launching unsequenced requests in production. Debounce search if appropriate and discard or abort stale responses before committing state. / 示例中的 `fetchInvoices` 是应用自有适配函数；应使用应用的类型化 API 客户端和真实响应契约实现。生产代码应避免请求乱序提交。可按需要对搜索防抖，并在写回状态前取消或丢弃过期响应。

With `pagination="server"`, the default `serverQueryScope="remote"` treats search, filters and sorting as server queries. `query-change` is the single request trigger and carries the page, page size, search, filters and sort snapshot; keep `update:*` handlers for parent state synchronization. A page-size change may emit both `update:page-size` and `update:page`, but emits one `query-change`. With `serverQueryScope="current-page"`, search, filters and sorting apply only to the supplied page rows, preserve the current page and do not emit `query-change`; page and page-size changes still emit it with neutral search, filters and sort (`""`, `{}`, `null`). When `total` is unknown, pass `hasNextPage` from the same server response to control next-page availability. / `pagination="server"` 默认使用 `serverQueryScope="remote"`，搜索、筛选和排序作为服务端查询。`query-change` 是唯一请求触发事件，携带页码、页大小、搜索、筛选和排序快照；`update:*` 事件用于父组件同步状态。每页条数变化可能同时发出 `update:page-size` 和 `update:page`，但只发出一次 `query-change`。设为 `serverQueryScope="current-page"` 后，搜索、筛选和排序只作用于当前传入页，保留现有页码且不发出 `query-change`；翻页和更改每页条数仍会触发它，查询载荷中的搜索、筛选和排序分别为 `""`、`{}`、`null`。当服务端总数未知时，应根据同一响应设置 `hasNextPage`，以控制下一页是否可用。

### Columns, pagination and sort / 列、分页与排序

```ts
const columns = [
  {
    key: 'amount',
    label: 'Amount',
    sortable: true,
    filterable: true,
    width: 140,
    minWidth: 100,
    maxWidth: 260,
    fixed: null,
    align: 'end' as const,
    value: (row: Invoice) => row.amount,
    format: (value: unknown, row: Invoice) => formatAmount(row.amount),
    filter: (value: unknown, query: string, row: Invoice) => String(value).includes(query),
  },
]
```

Column props are `key`, `label`, `sortable`, `filterable`, `visible`, `width`, `minWidth`, `maxWidth`, `fixed` (`start`/`end`), `align` (`start`/`center`/`end`), `value`, `format`, and `filter`. `rowKey` may be a property key or `(row) => string | number`; its result must be unique and stable. `pagination="client"` filters, sorts and slices the supplied rows locally. In server mode, `serverQueryScope="remote"` delegates search, filters and sorting to the API, while `serverQueryScope="current-page"` applies those controls only to the supplied page rows. Page changes emit `update:page`; page-size changes emit `update:page-size` and may also emit `update:page`. Request code should listen to `query-change`, not issue requests from multiple update events. `total` is optional when the server does not know the count; set `hasNextPage` to provide next-page availability. / 列定义属性包括 `key`、`label`、`sortable`、`filterable`、`visible`、`width`、`minWidth`、`maxWidth`、`fixed`（`start`/`end`）、`align`（`start`/`center`/`end`）、`value`、`format` 和 `filter`。`rowKey` 可使用属性名或 `(row) => string | number`，结果必须唯一且稳定。`pagination="client"` 会在传入数据上本地筛选、排序和切页。服务端模式下，`serverQueryScope="remote"` 将搜索、筛选和排序交给 API；`serverQueryScope="current-page"` 只在传入页上本地应用这些操作。翻页发出 `update:page`；更改每页条数发出 `update:page-size`，并可能同时发出 `update:page`。请求逻辑应监听 `query-change`，不要同时从多个更新事件重复发请求。服务端不提供总数时可省略 `total`，并用 `hasNextPage` 指明下一页是否可用。

`page` and `pageSize` default to `1` and `20`; `pageSizeOptions` defaults to `[10, 20, 50, 100]`. The component emits updates, while the parent remains responsible for synchronizing server request state. In client mode, sort toggles ascending → descending → unsorted. `searchable` defaults to true. Column filters appear for columns marked `filterable`. `selectable` defaults to true and the header checkbox selects only the current page. / `page`、`pageSize` 默认分别为 `1`、`20`；`pageSizeOptions` 默认 `[10, 20, 50, 100]`。组件发出变更事件，服务端请求状态仍由父组件同步。客户端排序依次切换升序、降序、未排序。`searchable` 默认开启。只有 `filterable` 列显示筛选框。`selectable` 默认开启，表头复选框只选择当前页。

Column visibility, fixed sides and density are managed from the `Columns` display panel. A horizontal-scroll hint appears only while the table has overflow. Display settings persist only when `storageKey` is supplied. The stored per-table preferences include widths, hidden columns, column order, density and fixed sides. Choose a stable, versioned, non-sensitive key per user/table and clear or version it when the schema changes. Do not put row data, selected records or credentials in this storage. / 仅提供 `storageKey` 时才持久化表格显示设置。每表偏好包括列宽、隐藏列、列顺序、密度和固定方向。请按用户/表格选择稳定且带版本的非敏感 key，在列结构变更时清理或升级版本。不要将行数据、选中记录或凭据写入此存储。

### Safe server-side summaries / 安全的服务端汇总

- For `pagination="server"`, `total` is the optional server-reported count and controls known page count. Provide it only from the same authorized query as the current page rows. If the server cannot provide a count, omit `total` and set `hasNextPage` from that response; the table keeps the supplied page index and uses this flag for the next-page control. / 在服务端模式下，`total` 是可选的服务端记录数，用于计算已知总页数，必须来自与当前页相同的已授权查询。如果服务端无法提供总数，则省略 `total`，并根据该响应设置 `hasNextPage`；表格保留传入页码，并以该标志控制下一页操作。
- `summaryData` is opaque application data passed to the `summary` slot as `summaryData`. The table does not calculate or validate it. / `summaryData` 是传给 `summary` 插槽的应用数据，表格不会计算或校验其内容。
- In server mode, the summary row is shown only when `total` is provided and `summaryData` has a non-null value. With `serverQueryScope="current-page"`, the summary scope is always `current-page`, even if `total`, `summaryData` or `totalScope` describe all matching rows. The row is hidden while loading or in error. / 服务端模式下，只有提供 `total` 且 `summaryData` 具有非 `null`/`undefined` 值时才显示汇总行。`serverQueryScope="current-page"` 时，汇总范围始终为 `current-page`，即使 `total`、`summaryData` 或 `totalScope` 表示全部匹配记录也一样。加载中或出错时会隐藏汇总行。
- Set `total-scope="all-matching"` only for `pagination="server"` with `serverQueryScope="remote"`, when the same response snapshot includes a server-calculated aggregate for the complete filtered result set under the current authorization scope. In `current-page` scope, the effective summary scope remains `current-page` regardless of `total`, `summaryData` or `totalScope`. / 只有在 `pagination="server"` 且 `serverQueryScope="remote"`，并且同一响应快照包含当前授权范围下完整筛选结果集的服务端聚合值时，才设置 `total-scope="all-matching"`。`current-page` 模式下，无论 `total`、`summaryData` 或 `totalScope` 的值如何，有效汇总范围都保持 `current-page`。
- Treat `totalScope` as a display claim, not an authorization boundary. Never compute an all-results total from the visible page or trust a client-provided aggregate for access control. Keep row-level and aggregate authorization in the API. / `totalScope` 只是界面范围声明，不是授权边界。不要用当前页推导全量总计，也不要把客户端聚合值用于访问控制。行数据与聚合数据的授权必须由 API 保证。
- Keep query, filters, sort, page, total and summary from one response snapshot. Clear old aggregates while a new query is pending or fails. / 确保 query、filters、sort、page、total 和 summary 来自同一响应快照。新查询等待或失败时清除旧聚合值。

The summary slot receives `{ rows, filteredRows, scope, total, summaryData }`. In server mode, `rows` and `filteredRows` both represent the supplied page rows; the server aggregate comes from `summaryData`. `selection-change` emits selected keys and row snapshots. Use keys as the authoritative selection identity when data may refresh; emitted row snapshots remain paired with selected keys across server-page changes. The built-in header selection still selects only the current page. / summary 插槽收到 `{ rows, filteredRows, scope, total, summaryData }`。服务端模式下 `rows` 与 `filteredRows` 都是当前传入页数据；全量聚合来自 `summaryData`。`selection-change` 发出选中 key 和行快照。数据可能刷新时应以 key 作为选中身份的依据；服务端翻页后，事件中的行快照仍与已选 key 一一对应。内置表头选择仍只选择当前页.

Other table props: `loading`, `error`, `emptyText`, `searchPlaceholder`, `density` (`compact`/`comfortable`/`spacious`), `virtual`, `rowHeight`, `overscan`, `caption`, and `rowActions`. `rowActions` entries have `id`, `label`, optional `disabled` boolean or `(row) => boolean`, and `danger`. `virtual` renders a scrolling window using fixed `rowHeight` and overscan, so use it only when row content has predictable height. / 其余表格属性包括 `loading`、`error`、`emptyText`、`searchPlaceholder`、`density`（`compact`/`comfortable`/`spacious`）、`virtual`、`rowHeight`、`overscan`、`caption` 和 `rowActions`。`rowActions` 项由 `id`、`label`、可选布尔值或 `(row) => boolean` 类型的 `disabled`、以及 `danger` 组成。`virtual` 根据固定 `rowHeight` 和 overscan 渲染滚动窗口，行高应保持可预测。

## Themes and preferences / 主题与偏好

`theme.ts` exports `CM_THEMES`, `CM_MODES`, `CM_DENSITIES`, `CM_LAYOUTS`, `CM_THEME_COMBINATION_COUNT`, `CM_THEME_STORAGE_KEY`, `DEFAULT_CM_THEME_PREFERENCES`, the corresponding `CmTheme`, `CmMode`, `CmResolvedMode`, `CmDensity`, `CmLayout`, `CmThemePreferences` types, `isCmThemePreferences`, `normalizeCmThemePreferences`, `enumerateCmThemeCombinations`, and `createCmThemeController`. / `theme.ts` 导出 `CM_THEMES`、`CM_MODES`、`CM_DENSITIES`、`CM_LAYOUTS`、`CM_THEME_COMBINATION_COUNT`、`CM_THEME_STORAGE_KEY`、`DEFAULT_CM_THEME_PREFERENCES`、对应的 `CmTheme`、`CmMode`、`CmResolvedMode`、`CmDensity`、`CmLayout`、`CmThemePreferences` 类型，以及 `isCmThemePreferences`、`normalizeCmThemePreferences`、`enumerateCmThemeCombinations`、`createCmThemeController`。

There are six themes (`minimal`, `developer`, `future`, `enterprise`, `finance`, `studio`), three mode preferences (`light`, `dark`, `system`), three densities (`compact`, `comfortable`, `spacious`) and five layouts (`sidebar`, `topbar`, `rail`, `workspace`, `focus`). This is 270 preference combinations. System mode resolves to light or dark using `prefers-color-scheme`, so there are 180 rendered theme/mode/density/layout combinations. Layout is exposed as a root data attribute for application layout CSS; it does not create or rearrange an application shell by itself. / 当前有六种主题（`minimal`、`developer`、`future`、`enterprise`、`finance`、`studio`）、三种模式偏好（`light`、`dark`、`system`）、三种密度（`compact`、`comfortable`、`spacious`）和五种布局（`sidebar`、`topbar`、`rail`、`workspace`、`focus`），共 270 种偏好组合。系统模式通过 `prefers-color-scheme` 解析为浅色或深色，因此实际主题/模式/密度/布局组合为 180 种。布局作为根元素 data attribute 暴露给应用布局 CSS，本身不会创建或重排应用框架。

```ts
import '@cmvue/ui/theme.css'
import { createCmThemeController } from '@cmvue/ui/theme'

const theme = createCmThemeController() // root element + localStorage defaults
// theme.setPreferences({ theme: 'developer', mode: 'system', density: 'compact', layout: 'rail' })
// theme.reset()
// theme.dispose() when the owning app is unmounted
```

The controller defaults to `document.documentElement`, localStorage and the `cmvue:preferences:v1` key. Initial values override saved values. It writes `data-cm-theme`, resolved `data-cm-mode`, `data-cm-mode-preference`, `data-cm-density` and `data-cm-layout` on its target; it listens for system color-scheme changes and cross-tab storage updates. Pass `storage: null` to disable persistence or a custom `storageKey` to scope preferences. Call `dispose()` when the owner is torn down. / 控制器默认目标为 `document.documentElement`，默认使用 localStorage 和 `cmvue:preferences:v1` key。初始值优先于已存值。它在目标上写入 `data-cm-theme`、解析后的 `data-cm-mode`、`data-cm-mode-preference`、`data-cm-density`、`data-cm-layout`，并监听系统配色变化和跨标签页存储更新。传入 `storage: null` 可禁用持久化，`storageKey` 可隔离偏好范围。宿主卸载时调用 `dispose()`。

The component registry is generated by `cmstack ai design inspect` from `[components].packages` in `cmstack.toml` and package exports/source declarations. The current `@cmvue/ui` registry contains the component names, import subpaths, declared props, detected slots, design-token references, component markers and source paths listed above. It is source-derived discovery metadata, not a complete type checker or proof of visual approval. / 组件注册表由 `cmstack ai design inspect` 根据 `cmstack.toml` 的 `[components].packages`、包导出和源码声明生成。当前 `@cmvue/ui` 条目包含上表组件名、导入子路径、声明 Props、扫描到的插槽、Token 引用、组件标记和源码路径。它用于源码发现，不是完整类型检查，也不代表视觉审批。

## Export and source map / 导出与源码定位

The table above lists all 30 Vue component subpath exports. The CSS and theme exports are `@cmvue/ui/styles.css`, `@cmvue/ui/feedback.css`, `@cmvue/ui/layout.css`, `@cmvue/ui/theme.css`, and `@cmvue/ui/theme`. There is no barrel export; import through the documented subpath. / 上表列出了全部 30 个 Vue 组件子路径导出。CSS 与主题入口包括 `@cmvue/ui/styles.css`、`@cmvue/ui/feedback.css`、`@cmvue/ui/layout.css`、`@cmvue/ui/theme.css` 和 `@cmvue/ui/theme`。当前没有 barrel 导出，请使用对应子路径导入。

Each catalog row links directly to its source by repository-relative path. The source of truth for props/events/slots is the Vue SFC under `packages/cmvue/src/`; package subpaths and peer dependency versions are in `packages/cmvue/package.json`; theme axes, controller persistence and root attributes are in `packages/cmvue/src/theme.ts`; CSS entry contents are in `packages/cmvue/src/{styles,feedback,layout,theme}.css`. / 每个目录行通过仓库相对路径定位 Vue 源码。Props、事件和插槽以 `packages/cmvue/src/` 下 SFC 为准；包子路径和 peer dependency 见 `packages/cmvue/package.json`；主题维度、控制器持久化和根元素属性见 `packages/cmvue/src/theme.ts`；CSS 入口内容见 `packages/cmvue/src/{styles,feedback,layout,theme}.css`。

## Accessibility and responsive use / 可访问性与响应式使用

Use visible labels or `aria-label` for controls, associate `CmFormItem` IDs with its scoped control props, and keep actionable content in semantic buttons/links. `CmAppShell` provides a skip link, responsive navigation, Escape close, focus entry/return and modal navigation handling on small screens. `CmModal` and `CmDrawer` use native dialog behavior; check their source when customizing close behavior. The table supplies labeled pagination, row selection, sortable headers, focus-visible controls and a narrow-screen layout. When `rowActions` are enabled, each row has a keyboard-focusable action button; the menu supports Arrow keys, Home/End, and Escape with focus restoration. Test the composed page at the application's supported viewport sizes and keyboard sequence. / 为控件提供可见标签或 `aria-label`，使用 `CmFormItem` scoped 属性将 label 与控件 ID 关联，并用语义化按钮/链接承载操作。`CmAppShell` 提供跳过链接、响应式导航、小屏幕下 Escape 关闭、焦点进入/返回和模态导航处理。`CmModal` 与 `CmDrawer` 使用原生 dialog 行为，自定义关闭逻辑前请核对源码。表格提供带标签的分页、行选择、可排序表头、焦点可见控件和窄屏布局。启用 `rowActions` 后，每行有可通过键盘聚焦的操作按钮；菜单支持方向键、Home/End、Escape 关闭并恢复焦点。请在应用支持的视口和键盘操作顺序下测试组合页面.
owActions are enabled, each row has a keyboard-focusable action button; the menu supports Arrow keys, Home/End, and Escape with focus restoration. Test the composed page at the application's supported viewport sizes and keyboard sequence. / 为控件提供可见标签或 `aria-label`，使用 `CmFormItem` scoped 属性将 label 与控件 ID 关联，并用语义化按钮/链接承载操作。`CmAppShell` 提供跳过链接、响应式导航、小屏幕下 Escape 关闭、焦点进入/返回和模态导航处理。`CmModal` 与 `CmDrawer` 使用原生 dialog 行为，自定义关闭逻辑前请核对源码。表格提供带标签的分页、行选择、可排序表头、焦点可见控件和窄屏布局。启用 `rowActions` 后，每行有可通过键盘聚焦的操作按钮；菜单支持方向键、Home/End、Escape 关闭并恢复焦点。请在应用支持的视口和键盘操作顺序下测试组合页面。
