<script setup lang="ts" generic="T extends Record<string, unknown>">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'

export type CmDataTableDensity = 'compact' | 'comfortable' | 'spacious'
export type CmDataTableSortDirection = 'asc' | 'desc'
export type CmDataTableFixed = 'start' | 'end'
export type CmDataTableScope = 'current-page' | 'all-matching'

export interface CmDataTableQuery {
  page: number
  pageSize: number
  search: string
  filters: Record<string, string>
  sort: { key: string; direction: CmDataTableSortDirection } | null
}

export interface CmDataTableColumn<T> {
  key: keyof T | string
  label: string
  sortable?: boolean
  filterable?: boolean
  visible?: boolean
  width?: number
  minWidth?: number
  maxWidth?: number
  fixed?: CmDataTableFixed
  align?: 'start' | 'center' | 'end'
  value?: (row: T) => unknown
  format?: (value: unknown, row: T) => string
  filter?: (value: unknown, filterValue: string, row: T) => boolean
}

export interface CmDataTableRowAction<T> {
  id: string
  label: string
  disabled?: boolean | ((row: T) => boolean)
  danger?: boolean
}

interface TablePreferences {
  widths: Record<string, number>
  hidden: string[]
  order: string[]
  density: CmDataTableDensity
  fixed: Record<string, CmDataTableFixed | null>
}

const props = withDefaults(
  defineProps<{
    rows: readonly T[]
    columns: readonly CmDataTableColumn<T>[]
    rowKey: keyof T | ((row: T) => string | number)
    loading?: boolean
    error?: string
    emptyText?: string
    pagination?: 'client' | 'server'
    serverQueryScope?: 'remote' | 'current-page'
    page?: number
    pageSize?: number
    pageSizeOptions?: readonly number[]
    total?: number
    hasNextPage?: boolean
    totalScope?: CmDataTableScope
    summaryData?: unknown
    sort?: { key: string; direction: CmDataTableSortDirection } | null
    searchable?: boolean
    selectable?: boolean
    searchPlaceholder?: string
    density?: CmDataTableDensity
    storageKey?: string
    rowActions?: readonly CmDataTableRowAction<T>[]
    virtual?: boolean
    rowHeight?: number
    overscan?: number
    caption?: string
  }>(),
  {
    loading: false,
    emptyText: 'No records found',
    pagination: 'client',
    serverQueryScope: 'remote',
    page: 1,
    pageSize: 20,
    pageSizeOptions: () => [10, 20, 50, 100],
    searchable: true,
    selectable: true,
    searchPlaceholder: 'Search…',
    density: 'comfortable',
    virtual: false,
    rowHeight: 44,
    overscan: 6,
  },
)

const emit = defineEmits<{
  'update:page': [page: number]
  'update:page-size': [pageSize: number]
  'update:search': [query: string]
  'update:filters': [filters: Record<string, string>]
  'update:sort': [sort: { key: string; direction: CmDataTableSortDirection } | null]
  'query-change': [query: CmDataTableQuery]
  'selection-change': [keys: (string | number)[], rows: T[]]
  'row-contextmenu': [row: T, event: MouseEvent]
  'row-action': [action: string, row: T]
  retry: []
  'density-change': [density: CmDataTableDensity]
}>()

const pageIndex = ref(Math.max(1, props.page))
const rowsPerPage = ref(Math.max(1, props.pageSize))
const query = ref('')
const filterValues = ref<Record<string, string>>({})
const selectedKeys = ref(new Set<string | number>())
const selectedRowsByKey = shallowRef(new Map<string | number, T>())
const densityValue = ref<CmDataTableDensity>(props.density)
const localSort = ref<{ key: string; direction: CmDataTableSortDirection } | null>(
  props.sort ?? null,
)
const preferences = ref<TablePreferences>({
  widths: {},
  hidden: [],
  order: [],
  density: props.density,
  fixed: {},
})
const scrollElement = ref<HTMLElement | null>(null)
const scrollTop = ref(0)
const hasHorizontalOverflow = ref(false)
const measuredWidths = ref<Record<string, number>>({})
const selectionWidth = ref(44)
const actionWidth = ref(96)
let widthObserver: ResizeObserver | undefined
let openColumnDetails: HTMLDetailsElement | null = null
let menuReturnFocus: HTMLElement | null = null
function updateHorizontalOverflow() {
  const element = scrollElement.value
  const next = Boolean(element && element.scrollWidth > element.clientWidth + 1)
  if (next !== hasHorizontalOverflow.value) hasHorizontalOverflow.value = next
}
function measureColumns() {
  const headers = scrollElement.value?.querySelectorAll<HTMLElement>('thead th')
  updateHorizontalOverflow()
  if (!headers) return
  const widths: Record<string, number> = {}
  for (const header of headers) {
    const width = header.getBoundingClientRect().width
    if (header.dataset.columnKey) widths[header.dataset.columnKey] = width
    if (header.classList.contains('cm-data-table__select-cell')) selectionWidth.value = width
    if (header.classList.contains('cm-data-table__action-cell')) actionWidth.value = width
  }
  if (JSON.stringify(widths) !== JSON.stringify(measuredWidths.value)) measuredWidths.value = widths
}
async function observeColumns() {
  await nextTick()
  widthObserver?.disconnect()
  if (scrollElement.value) widthObserver?.observe(scrollElement.value)
  scrollElement.value
    ?.querySelectorAll('thead th')
    .forEach((header) => widthObserver?.observe(header))
  measureColumns()
}
function closeColumnMenu(restoreFocus = false) {
  if (!openColumnDetails) return
  const menu = openColumnDetails.querySelector<HTMLElement>('.cm-data-table__column-options')
  if (menu?.matches(':popover-open')) menu.hidePopover()
  openColumnDetails.open = false
  openColumnDetails = null
  if (restoreFocus) menuReturnFocus?.focus()
}
function positionColumnMenu(details: HTMLDetailsElement) {
  if (!details.open) return
  if (openColumnDetails && openColumnDetails !== details) closeColumnMenu()
  openColumnDetails = details
  menuReturnFocus = details.querySelector('summary')
  const menu = details.querySelector<HTMLElement>('.cm-data-table__column-options')
  if (!menu || !menuReturnFocus) return
  if (!menu.matches(':popover-open')) menu.showPopover()
  const trigger = menuReturnFocus.getBoundingClientRect()
  const inset = 8
  const width = Math.min(menu.offsetWidth, window.innerWidth - inset * 2)
  const below = Math.max(0, window.innerHeight - trigger.bottom - inset)
  const above = Math.max(0, trigger.top - inset)
  const menuHeight = Math.min(menu.scrollHeight, window.innerHeight - inset * 2)
  const openAbove = menuHeight > below && above > below
  const available = Math.max(0, openAbove ? above : below)
  menu.style.maxWidth = `${window.innerWidth - inset * 2}px`
  menu.style.maxHeight = `${available}px`
  const targetLeft = Math.max(
    inset,
    Math.min(trigger.right - width, window.innerWidth - width - inset),
  )
  const rawTop = openAbove ? trigger.top - menuHeight : trigger.bottom
  const targetTop = Math.max(inset, Math.min(rawTop, window.innerHeight - menuHeight - inset))
  menu.style.left = `${targetLeft}px`
  menu.style.top = `${targetTop}px`
}
function onColumnMenuToggle(event: Event) {
  const details = event.target as HTMLDetailsElement
  if (!details.open) {
    const menu = details.querySelector<HTMLElement>('.cm-data-table__column-options')
    if (menu?.matches(':popover-open')) menu.hidePopover()
    if (openColumnDetails === details) openColumnDetails = null
    return
  }
  requestAnimationFrame(() => positionColumnMenu(details))
}
function onColumnMenuClick(event: MouseEvent) {
  const details = (event.currentTarget as HTMLElement).closest('details')
  if (details) requestAnimationFrame(() => positionColumnMenu(details))
}
function onViewportResize() {
  closeColumnMenu()
  closeRowMenu()
}
function onDocumentScroll(event: Event) {
  const target = event.target
  if (
    target instanceof Element &&
    target.closest('.cm-data-table__column-options, .cm-data-table__context')
  )
    return
  closeColumnMenu()
  const activeElement = document.activeElement
  if (context.value && activeElement && contextElement.value?.contains(activeElement)) return
  closeRowMenu()
}
const dragColumn = ref<string | null>(null)
const context = shallowRef<{
  row: T
  key: string | number
  x: number
  y: number
  returnFocus: HTMLElement | null
} | null>(null)
const contextElement = ref<HTMLElement | null>(null)
const mounted = ref(false)

const columnId = (column: CmDataTableColumn<T>) => String(column.key)
const rowId = (row: T): string | number =>
  typeof props.rowKey === 'function' ? props.rowKey(row) : (row[props.rowKey] as string | number)
const cellValue = (row: T, column: CmDataTableColumn<T>) =>
  column.value ? column.value(row) : (row as Record<string, unknown>)[columnId(column)]
const displayValue = (row: T, column: CmDataTableColumn<T>) => {
  const value = cellValue(row, column)
  return column.format ? column.format(value, row) : value == null ? '' : String(value)
}

const orderedColumns = computed(() => {
  const order = preferences.value.order
  const positions = new Map(order.map((id, index) => [id, index]))
  return [...props.columns]
    .filter(
      (column) => column.visible !== false && !preferences.value.hidden.includes(columnId(column)),
    )
    .sort(
      (a, b) =>
        (positions.get(columnId(a)) ?? Number.MAX_SAFE_INTEGER) -
        (positions.get(columnId(b)) ?? Number.MAX_SAFE_INTEGER),
    )
})
const startOffsets = computed(() => {
  let offset = props.selectable ? selectionWidth.value : 0
  const result: Record<string, number> = {}
  for (const column of orderedColumns.value) {
    if (fixedSide(column) === 'start') {
      result[columnId(column)] = offset
      offset +=
        measuredWidths.value[columnId(column)] ??
        preferences.value.widths[columnId(column)] ??
        column.width ??
        160
    }
  }
  return result
})
const endOffsets = computed(() => {
  let offset = props.rowActions?.length ? actionWidth.value : 0
  const result: Record<string, number> = {}
  for (const column of [...orderedColumns.value].reverse()) {
    if (fixedSide(column) === 'end') {
      result[columnId(column)] = offset
      offset +=
        measuredWidths.value[columnId(column)] ??
        preferences.value.widths[columnId(column)] ??
        column.width ??
        160
    }
  }
  return result
})
const columnStyle = (column: CmDataTableColumn<T>) => {
  const id = columnId(column)
  const width = preferences.value.widths[id] ?? column.width
  const style: Record<string, string> = { minWidth: `${column.minWidth ?? 100}px` }
  if (width) {
    style.width = `${width}px`
    style.minWidth = `${column.minWidth ?? Math.min(width, 80)}px`
  }
  if (fixedSide(column) === 'start') {
    style.position = 'sticky'
    style.insetInlineStart = `${startOffsets.value[id] ?? 0}px`
  } else if (fixedSide(column) === 'end') {
    style.position = 'sticky'
    style.insetInlineEnd = `${endOffsets.value[id] ?? 0}px`
  }
  return style
}
const sortState = computed(() =>
  props.pagination === 'server' && props.sort !== undefined ? props.sort : localSort.value,
)
const usesCurrentPageQuery = computed(
  () => props.pagination === 'server' && props.serverQueryScope === 'current-page',
)
const filteredRows = computed(() => {
  if (props.pagination === 'server' && !usesCurrentPageQuery.value) return [...props.rows]
  const needle = query.value.trim().toLocaleLowerCase()
  return props.rows.filter((row) => {
    if (
      needle &&
      !orderedColumns.value.some((column) =>
        displayValue(row, column).toLocaleLowerCase().includes(needle),
      )
    )
      return false
    return orderedColumns.value.every((column) => {
      const filterValue = filterValues.value[columnId(column)]?.trim()
      if (!filterValue) return true
      return column.filter
        ? column.filter(cellValue(row, column), filterValue, row)
        : displayValue(row, column).toLocaleLowerCase().includes(filterValue.toLocaleLowerCase())
    })
  })
})
const sortedRows = computed(() => {
  const rows = filteredRows.value
  const sort = sortState.value
  if (!sort || (props.pagination === 'server' && !usesCurrentPageQuery.value)) return rows
  const column = props.columns.find((item) => columnId(item) === sort.key)
  if (!column) return rows
  const direction = sort.direction === 'asc' ? 1 : -1
  return [...rows].sort((a, b) => {
    const left = cellValue(a, column)
    const right = cellValue(b, column)
    if (left == null) return right == null ? 0 : -direction
    if (right == null) return direction
    if (typeof left === 'number' && typeof right === 'number') return (left - right) * direction
    return (
      String(left).localeCompare(String(right), undefined, { numeric: true, sensitivity: 'base' }) *
      direction
    )
  })
})
const resultCount = computed(() =>
  props.pagination === 'server' && !usesCurrentPageQuery.value
    ? (props.total ?? props.rows.length)
    : sortedRows.value.length,
)
const hasKnownTotal = computed(() => props.pagination !== 'server' || props.total !== undefined)
const pageCount = computed(() =>
  Math.max(
    1,
    Math.ceil(
      (props.pagination === 'server' ? (props.total ?? props.rows.length) : resultCount.value) /
        rowsPerPage.value,
    ),
  ),
)
const safePage = computed(() =>
  props.pagination === 'server' && props.total === undefined
    ? pageIndex.value
    : Math.min(pageIndex.value, pageCount.value),
)
const canGoNext = computed(() => {
  if (props.pagination === 'server') {
    if (props.hasNextPage !== undefined) return props.hasNextPage
    if (props.total !== undefined) return safePage.value < pageCount.value
    return props.rows.length >= rowsPerPage.value
  }
  return safePage.value < pageCount.value
})
const displayedTotal = computed(() =>
  props.pagination === 'server' ? props.total : resultCount.value,
)
const pagedRows = computed(() =>
  props.pagination === 'server'
    ? sortedRows.value
    : sortedRows.value.slice(
        (safePage.value - 1) * rowsPerPage.value,
        safePage.value * rowsPerPage.value,
      ),
)
const virtualStart = computed(() =>
  props.virtual ? Math.max(0, Math.floor(scrollTop.value / props.rowHeight) - props.overscan) : 0,
)
const virtualEnd = computed(() =>
  props.virtual
    ? Math.min(
        pagedRows.value.length,
        Math.ceil((scrollTop.value + (scrollElement.value?.clientHeight ?? 0)) / props.rowHeight) +
          props.overscan,
      )
    : pagedRows.value.length,
)
const renderedRows = computed(() =>
  props.loading || props.error ? [] : pagedRows.value.slice(virtualStart.value, virtualEnd.value),
)
const topSpacer = computed(() => virtualStart.value * props.rowHeight)
const bottomSpacer = computed(() =>
  Math.max(0, (pagedRows.value.length - virtualEnd.value) * props.rowHeight),
)
const allVisibleSelected = computed(
  () =>
    pagedRows.value.length > 0 &&
    pagedRows.value.every((row) => selectedKeys.value.has(rowId(row))),
)
const effectiveTotalScope = computed<CmDataTableScope>(() => {
  if (props.loading || props.error || usesCurrentPageQuery.value) return 'current-page'
  if (props.totalScope !== 'all-matching') return 'current-page'
  if (props.pagination === 'server')
    return props.total !== undefined &&
      props.summaryData !== undefined &&
      props.summaryData !== null
      ? 'all-matching'
      : 'current-page'
  return props.total !== undefined ? 'all-matching' : 'current-page'
})
const summaryScopeLabel = computed(() =>
  effectiveTotalScope.value === 'all-matching' ? 'All matching results' : 'Current page',
)
const tableColspan = computed(
  () =>
    orderedColumns.value.length + (props.selectable ? 1 : 0) + (props.rowActions?.length ? 1 : 0),
)

function setPage(next: number) {
  const page = Math.max(1, hasKnownTotal.value ? Math.min(pageCount.value, next) : next)
  pageIndex.value = page
  emit('update:page', page)
  if (scrollElement.value) scrollElement.value.scrollTop = 0
  emitServerQueryChange()
}
function setPageSize(value: string | number) {
  const size = Math.max(1, Number(value) || 1)
  rowsPerPage.value = size
  emit('update:page-size', size)
  if (pageIndex.value !== 1) {
    pageIndex.value = 1
    emit('update:page', 1)
  }
  if (scrollElement.value) scrollElement.value.scrollTop = 0
  emitServerQueryChange()
}
function setQuery(value: string) {
  query.value = value
  emit('update:search', value)
  handleLocalQueryChange()
}
function setFilter(key: string, value: string) {
  filterValues.value = { ...filterValues.value, [key]: value }
  emit('update:filters', { ...filterValues.value })
  handleLocalQueryChange()
}
function toggleSort(column: CmDataTableColumn<T>) {
  if (column.sortable === false) return
  const key = columnId(column)
  const next =
    sortState.value?.key === key
      ? sortState.value.direction === 'asc'
        ? { key, direction: 'desc' as const }
        : null
      : { key, direction: 'asc' as const }
  localSort.value = next
  emit('update:sort', next)
  handleLocalQueryChange()
}
function handleLocalQueryChange() {
  if (usesCurrentPageQuery.value) {
    if (scrollElement.value) scrollElement.value.scrollTop = 0
    return
  }
  resetPageForQuery()
  emitServerQueryChange()
}
function resetPageForQuery() {
  const changed = pageIndex.value !== 1
  if (pageIndex.value !== 1) {
    pageIndex.value = 1
    emit('update:page', 1)
  }
  if (scrollElement.value) scrollElement.value.scrollTop = 0
  return changed
}
function emitServerQueryChange() {
  if (props.pagination !== 'server') return
  emit('query-change', {
    page: pageIndex.value,
    pageSize: rowsPerPage.value,
    search: usesCurrentPageQuery.value ? '' : query.value,
    filters: usesCurrentPageQuery.value ? {} : { ...filterValues.value },
    sort: usesCurrentPageQuery.value ? null : localSort.value ? { ...localSort.value } : null,
  })
}
function toggleRow(row: T) {
  const key = rowId(row)
  const next = new Set(selectedKeys.value)
  const snapshots = new Map(selectedRowsByKey.value)
  if (next.has(key)) {
    next.delete(key)
    snapshots.delete(key)
  } else {
    next.add(key)
    snapshots.set(key, row)
  }
  selectedKeys.value = next
  selectedRowsByKey.value = snapshots
  emitSelection()
}
function togglePageSelection() {
  const next = new Set(selectedKeys.value)
  const snapshots = new Map(selectedRowsByKey.value)
  if (allVisibleSelected.value) {
    pagedRows.value.forEach((row) => {
      const key = rowId(row)
      next.delete(key)
      snapshots.delete(key)
    })
  } else {
    pagedRows.value.forEach((row) => {
      const key = rowId(row)
      next.add(key)
      snapshots.set(key, row)
    })
  }
  selectedKeys.value = next
  selectedRowsByKey.value = snapshots
  emitSelection()
}
function clearSelection() {
  selectedKeys.value = new Set()
  selectedRowsByKey.value = new Map()
  emitSelection()
}
function emitSelection() {
  const keys = [...selectedKeys.value].filter((key) => selectedRowsByKey.value.has(key))
  emit(
    'selection-change',
    keys,
    keys.map((key) => selectedRowsByKey.value.get(key) as T),
  )
}
function setDensity(value: CmDataTableDensity) {
  densityValue.value = value
  preferences.value = { ...preferences.value, density: value }
  emit('density-change', value)
}
function toggleVisibility(column: CmDataTableColumn<T>) {
  const id = columnId(column)
  const hidden = new Set(preferences.value.hidden)
  if (hidden.has(id)) hidden.delete(id)
  else if (orderedColumns.value.length > 1) hidden.add(id)
  preferences.value = { ...preferences.value, hidden: [...hidden] }
}
function setFixed(column: CmDataTableColumn<T>, side: CmDataTableFixed | null) {
  preferences.value = {
    ...preferences.value,
    fixed: { ...preferences.value.fixed, [columnId(column)]: side },
  }
}
const fixedSide = (column: CmDataTableColumn<T>) =>
  Object.prototype.hasOwnProperty.call(preferences.value.fixed, columnId(column))
    ? preferences.value.fixed[columnId(column)]
    : column.fixed
function updateWidth(id: string, width: number) {
  const column = props.columns.find((item) => columnId(item) === id)
  if (!column) return
  const clamped = Math.max(column.minWidth ?? 80, Math.min(column.maxWidth ?? 600, width))
  preferences.value = {
    ...preferences.value,
    widths: { ...preferences.value.widths, [id]: clamped },
  }
}
function startResize(event: PointerEvent, column: CmDataTableColumn<T>) {
  event.preventDefault()
  const id = columnId(column)
  const initialWidth = preferences.value.widths[id] ?? column.width ?? 160
  const startX = event.clientX
  const move = (next: PointerEvent) => updateWidth(id, initialWidth + next.clientX - startX)
  const finish = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', finish)
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', finish, { once: true })
}
function resizeByKey(event: KeyboardEvent, column: CmDataTableColumn<T>) {
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
  event.preventDefault()
  const id = columnId(column)
  updateWidth(
    id,
    (preferences.value.widths[id] ?? column.width ?? 160) + (event.key === 'ArrowRight' ? 12 : -12),
  )
}
function beginColumnDrag(id: string) {
  dragColumn.value = id
}
function dropColumn(targetId: string) {
  const from = dragColumn.value
  dragColumn.value = null
  if (!from || from === targetId) return
  const order = orderedColumns.value.map(columnId)
  const fromIndex = order.indexOf(from)
  const toIndex = order.indexOf(targetId)
  if (fromIndex < 0 || toIndex < 0) return
  order.splice(fromIndex, 1)
  order.splice(toIndex, 0, from)
  preferences.value = { ...preferences.value, order }
}
function openRowMenu(event: MouseEvent, row: T, returnFocus: HTMLElement | null) {
  if (!props.rowActions?.length) return
  const target = event.currentTarget
  const bounds =
    target instanceof HTMLElement
      ? target.getBoundingClientRect()
      : new DOMRect(event.clientX, event.clientY)
  const x = event.type === 'contextmenu' ? event.clientX : bounds.right
  const y = event.type === 'contextmenu' ? event.clientY : bounds.bottom
  context.value = {
    row,
    key: rowId(row),
    x: Math.max(0, Math.min(x, window.innerWidth - 220)),
    y: Math.max(0, Math.min(y, window.innerHeight - 220)),
    returnFocus,
  }
  void nextTick(() => {
    if (!context.value) return
    const firstAction = contextElement.value?.querySelector<HTMLButtonElement>(
      '[role="menuitem"]:not(:disabled)',
    )
    ;(firstAction ?? contextElement.value)?.focus({ preventScroll: true })
  })
  requestAnimationFrame(() => {
    if (!context.value) return
    const menu = contextElement.value
    if (menu) {
      context.value = {
        ...context.value,
        x: Math.max(
          8,
          Math.min(
            x - (event.type === 'contextmenu' ? 0 : menu.offsetWidth),
            window.innerWidth - menu.offsetWidth - 8,
          ),
        ),
        y: Math.max(8, Math.min(y, window.innerHeight - menu.offsetHeight - 8)),
      }
    }
  })
}
function showContextMenu(event: MouseEvent, row: T) {
  if (!props.rowActions?.length) return
  event.preventDefault()
  emit('row-contextmenu', row, event)
  openRowMenu(event, row, event.currentTarget as HTMLElement)
}
function closeRowMenu(restoreFocus = false) {
  const target = context.value?.returnFocus
  context.value = null
  if (restoreFocus) requestAnimationFrame(() => target?.isConnected && target.focus())
}
function onMenuKeydown(event: KeyboardEvent) {
  if (!context.value || !contextElement.value?.contains(event.target as Node)) return
  if (event.key === 'Escape') {
    event.preventDefault()
    closeRowMenu(true)
    return
  }
  if (event.key === 'Tab') {
    closeRowMenu()
    return
  }
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
  const items = [
    ...contextElement.value.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)'),
  ]
  if (!items.length) return
  event.preventDefault()
  const currentIndex = items.indexOf(document.activeElement as HTMLButtonElement)
  const nextIndex =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? items.length - 1
        : currentIndex < 0
          ? event.key === 'ArrowDown'
            ? 0
            : items.length - 1
          : (currentIndex + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
  items[nextIndex]?.focus({ preventScroll: true })
}
function runRowAction(action: CmDataTableRowAction<T>) {
  if (
    !context.value ||
    (typeof action.disabled === 'function' ? action.disabled(context.value.row) : action.disabled)
  )
    return
  emit('row-action', action.id, context.value.row)
  closeRowMenu(true)
}
function onOutsidePointer(event: PointerEvent) {
  if (openColumnDetails && !openColumnDetails.contains(event.target as Node)) closeColumnMenu()
  if (context.value && !contextElement.value?.contains(event.target as Node)) closeRowMenu()
}
function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && openColumnDetails) {
    event.preventDefault()
    closeColumnMenu(true)
  }
  onMenuKeydown(event)
}
function onScroll() {
  updateHorizontalOverflow()
  if (props.virtual && scrollElement.value) scrollTop.value = scrollElement.value.scrollTop
}
function loadPreferences() {
  if (!props.storageKey) return
  try {
    const saved = localStorage.getItem(props.storageKey)
    if (!saved) return
    const parsed = JSON.parse(saved) as Partial<TablePreferences>
    preferences.value = {
      widths: parsed.widths ?? {},
      hidden: parsed.hidden ?? [],
      order: parsed.order ?? [],
      density: parsed.density ?? props.density,
      fixed: parsed.fixed ?? {},
    }
    densityValue.value = preferences.value.density
  } catch {
    /* Invalid or unavailable browser storage is ignored. */
  }
}
function persistPreferences() {
  if (!mounted.value || !props.storageKey) return
  try {
    localStorage.setItem(props.storageKey, JSON.stringify(preferences.value))
  } catch {
    /* Storage may be disabled or full. */
  }
}

watch(
  () => props.page,
  (value) => {
    if (value !== undefined) pageIndex.value = Math.max(1, value)
  },
)
watch(
  () => props.pageSize,
  (value) => {
    if (value !== undefined) rowsPerPage.value = Math.max(1, value)
  },
)
watch(
  () => props.sort,
  (value) => {
    if (props.pagination === 'server') localSort.value = value ?? null
  },
)
watch(
  () => props.density,
  (value) => {
    densityValue.value = value
  },
)
watch(preferences, persistPreferences, { deep: true })
watch(
  () => props.rows,
  () => {
    if (props.pagination === 'client' && pageIndex.value > pageCount.value)
      pageIndex.value = pageCount.value
    if (props.pagination === 'client' && selectedKeys.value.size) {
      const snapshots = new Map(selectedRowsByKey.value)
      const existingRows = new Map(props.rows.map((row) => [rowId(row), row]))
      const nextKeys = new Set([...selectedKeys.value].filter((key) => existingRows.has(key)))
      for (const key of nextKeys) snapshots.set(key, existingRows.get(key) as T)
      for (const key of snapshots.keys()) {
        if (!nextKeys.has(key)) snapshots.delete(key)
      }
      selectedKeys.value = nextKeys
      selectedRowsByKey.value = snapshots
      emitSelection()
    } else if (props.pagination === 'server' && selectedKeys.value.size) {
      const snapshots = new Map(selectedRowsByKey.value)
      for (const row of props.rows) {
        const key = rowId(row)
        if (selectedKeys.value.has(key)) snapshots.set(key, row)
      }
      selectedRowsByKey.value = snapshots
    }
  },
)
onMounted(() => {
  loadPreferences()
  mounted.value = true
  widthObserver = new ResizeObserver(measureColumns)
  void observeColumns()
  window.addEventListener('resize', onViewportResize)
  document.addEventListener('scroll', onDocumentScroll, true)
  document.addEventListener('pointerdown', onOutsidePointer)
  document.addEventListener('keydown', onKeydown)
})
watch(
  [
    orderedColumns,
    () => preferences.value.widths,
    () => props.selectable,
    () => props.rowActions?.length,
  ],
  observeColumns,
)
onBeforeUnmount(() => {
  widthObserver?.disconnect()
  window.removeEventListener('resize', onViewportResize)
  document.removeEventListener('scroll', onDocumentScroll, true)
  document.removeEventListener('pointerdown', onOutsidePointer)
  document.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <section
    class="cm-data-table"
    data-cm-component="CmDataTable"
    :data-density="densityValue"
    :aria-busy="loading || undefined"
  >
    <div class="cm-data-table__filters" aria-label="Table filters">
      <label v-if="searchable" class="cm-data-table__search">
        <span class="cm-data-table__sr-only">Search table</span>
        <input
          :value="query"
          type="search"
          :placeholder="searchPlaceholder"
          @input="setQuery(($event.target as HTMLInputElement).value)"
        />
      </label>
      <div class="cm-data-table__field-filters">
        <label
          v-for="column in orderedColumns.filter((item) => item.filterable)"
          :key="columnId(column)"
          class="cm-data-table__filter"
        >
          <span>{{ column.label }}</span>
          <input
            :value="filterValues[columnId(column)] ?? ''"
            type="search"
            :aria-label="`Filter ${column.label}`"
            @input="setFilter(columnId(column), ($event.target as HTMLInputElement).value)"
          />
        </label>
        <slot name="filters" :filters="filterValues" :set-filter="setFilter" />
      </div>
      <div class="cm-data-table__column-menu">
        <details @toggle="onColumnMenuToggle">
          <summary @click="onColumnMenuClick">Columns</summary>
          <div class="cm-data-table__column-options" popover="manual">
            <div
              v-for="column in columns"
              :key="columnId(column)"
              class="cm-data-table__column-setting"
            >
              <label>
                <input
                  type="checkbox"
                  :checked="
                    !preferences.hidden.includes(columnId(column)) && column.visible !== false
                  "
                  :disabled="column.visible === false"
                  @change="toggleVisibility(column)"
                />
                {{ column.label }}
              </label>
              <select
                :aria-label="`${column.label} fixed position`"
                :value="fixedSide(column) ?? ''"
                @change="
                  setFixed(
                    column,
                    (($event.target as HTMLSelectElement).value || null) as CmDataTableFixed | null,
                  )
                "
              >
                <option value="">Not fixed</option>
                <option value="start">Pin to start</option>
                <option value="end">Pin to end</option>
              </select>
            </div>
            <label
              >Density
              <select
                :value="densityValue"
                @change="
                  setDensity(($event.target as HTMLSelectElement).value as CmDataTableDensity)
                "
              >
                <option value="compact">Compact</option>
                <option value="comfortable">Comfortable</option>
                <option value="spacious">Spacious</option>
              </select>
            </label>
          </div>
        </details>
      </div>
    </div>

    <div v-if="$slots.actions" class="cm-data-table__actions">
      <slot name="actions" :selected-keys="[...selectedKeys]" :selected-count="selectedKeys.size" />
    </div>
    <div v-if="selectedKeys.size" class="cm-data-table__selection" aria-live="polite">
      {{ selectedKeys.size }} selected
      <slot name="batch-actions" :selected-keys="[...selectedKeys]" :clear="clearSelection" />
    </div>

    <p v-if="hasHorizontalOverflow" class="cm-data-table__scroll-hint">
      Scroll horizontally to view more columns
    </p>
    <div
      ref="scrollElement"
      class="cm-data-table__scroll"
      tabindex="0"
      role="region"
      :aria-label="caption ? `${caption} scroll area` : 'Table scroll area'"
      :class="{ 'cm-data-table__scroll--virtual': virtual }"
      @scroll.passive="onScroll"
    >
      <table>
        <caption v-if="caption" class="cm-data-table__sr-only">
          {{
            caption
          }}
        </caption>
        <thead>
          <tr>
            <th v-if="selectable" class="cm-data-table__select-cell" scope="col">
              <input
                type="checkbox"
                aria-label="Select current page"
                :checked="allVisibleSelected"
                :indeterminate="selectedKeys.size > 0 && !allVisibleSelected"
                @change="togglePageSelection"
              />
            </th>
            <th
              v-for="column in orderedColumns"
              :key="columnId(column)"
              :data-column-key="columnId(column)"
              :data-fixed="fixedSide(column) || undefined"
              scope="col"
              :style="{ ...columnStyle(column), textAlign: column.align ?? 'start' }"
              :aria-sort="
                sortState?.key === columnId(column)
                  ? sortState.direction === 'asc'
                    ? 'ascending'
                    : 'descending'
                  : 'none'
              "
              draggable="true"
              @dragstart="beginColumnDrag(columnId(column))"
              @dragover.prevent
              @drop="dropColumn(columnId(column))"
            >
              <div class="cm-data-table__heading">
                <button
                  v-if="column.sortable !== false"
                  type="button"
                  class="cm-data-table__sort"
                  @click="toggleSort(column)"
                >
                  {{ column.label }}
                  <span aria-hidden="true">{{
                    sortState?.key === columnId(column)
                      ? sortState.direction === 'asc'
                        ? '↑'
                        : '↓'
                      : '↕'
                  }}</span>
                </button>
                <span v-else>{{ column.label }}</span>
              </div>
              <span
                class="cm-data-table__resize"
                role="separator"
                aria-orientation="vertical"
                :aria-valuenow="preferences.widths[columnId(column)] ?? column.width ?? 160"
                :aria-valuemin="column.minWidth ?? 80"
                :aria-valuemax="column.maxWidth ?? 600"
                :aria-label="`Resize ${column.label} column`"
                tabindex="0"
                @pointerdown="startResize($event, column)"
                @keydown="resizeByKey($event, column)"
              />
            </th>
            <th v-if="rowActions?.length" class="cm-data-table__action-cell" scope="col">
              Actions
            </th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-if="topSpacer && !loading && !error"
            aria-hidden="true"
            class="cm-data-table__spacer"
          >
            <td :colspan="tableColspan" :style="{ height: `${topSpacer}px` }" />
          </tr>
          <tr
            v-for="row in renderedRows"
            :key="rowId(row)"
            :class="{ 'cm-data-table__row--selected': selectedKeys.has(rowId(row)) }"
            @contextmenu="showContextMenu($event, row)"
            tabindex="-1"
          >
            <td v-if="selectable" class="cm-data-table__select-cell">
              <input
                type="checkbox"
                :aria-label="`Select row ${rowId(row)}`"
                :checked="selectedKeys.has(rowId(row))"
                @change="toggleRow(row)"
              />
            </td>
            <td
              v-for="column in orderedColumns"
              :key="columnId(column)"
              :data-fixed="fixedSide(column) || undefined"
              :style="{
                ...columnStyle(column),
                textAlign: column.align ?? 'start',
                ...(virtual ? { height: `${rowHeight}px`, maxHeight: `${rowHeight}px` } : {}),
              }"
            >
              <slot name="cell" :row="row" :column="column" :value="cellValue(row, column)">{{
                displayValue(row, column)
              }}</slot>
            </td>
            <td v-if="rowActions?.length" class="cm-data-table__action-cell">
              <button
                type="button"
                class="cm-data-table__row-action-trigger"
                aria-haspopup="menu"
                :aria-expanded="context?.key === rowId(row)"
                :aria-label="`Actions for row ${rowId(row)}`"
                @click="openRowMenu($event, row, $event.currentTarget as HTMLButtonElement)"
              >
                Actions
              </button>
            </td>
          </tr>
          <tr
            v-if="bottomSpacer && !loading && !error"
            aria-hidden="true"
            class="cm-data-table__spacer"
          >
            <td :colspan="tableColspan" :style="{ height: `${bottomSpacer}px` }" />
          </tr>
          <tr v-if="loading">
            <td class="cm-data-table__state" :colspan="tableColspan" role="status">
              <slot name="loading">Loading…</slot>
            </td>
          </tr>
          <tr v-else-if="error">
            <td class="cm-data-table__state" :colspan="tableColspan" role="alert">
              <slot name="error" :error="error"
                >{{ error }} <button type="button" @click="emit('retry')">Retry</button></slot
              >
            </td>
          </tr>
          <tr v-else-if="!renderedRows.length">
            <td class="cm-data-table__state" :colspan="tableColspan" role="status">
              <slot name="empty">{{ emptyText }}</slot>
            </td>
          </tr>
        </tbody>
        <tfoot v-if="$slots.summary && !loading && !error">
          <tr>
            <td :colspan="tableColspan">
              <span class="cm-data-table__summary-scope">{{ summaryScopeLabel }}</span><slot
                name="summary"
                :rows="pagedRows"
                :filtered-rows="filteredRows"
                :scope="effectiveTotalScope"
                :total="displayedTotal"
                :summary-data="summaryData"
              />
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
    <div class="cm-data-table__footer">
      <span v-if="hasKnownTotal">{{ resultCount }} results · {{ summaryScopeLabel }}</span>
      <span v-else
        >{{ pagedRows.length }} {{ pagedRows.length === 1 ? 'row' : 'rows' }} on this page ·
        {{ summaryScopeLabel }}</span
      >
      <label
        >Rows per page
        <select
          :value="rowsPerPage"
          @change="setPageSize(($event.target as HTMLSelectElement).value)"
        >
          <option v-for="size in pageSizeOptions" :key="size" :value="size">{{ size }}</option>
        </select>
      </label>
      <nav aria-label="Table pagination" class="cm-data-table__pagination">
        <button
          type="button"
          :disabled="safePage <= 1 || loading"
          aria-label="Previous page"
          @click="setPage(safePage - 1)"
        >
          Previous
        </button>
        <span v-if="hasKnownTotal">Page {{ safePage }} of {{ pageCount }}</span>
        <span v-else>Page {{ safePage }}</span>
        <button
          type="button"
          :disabled="!canGoNext || loading"
          aria-label="Next page"
          @click="setPage(safePage + 1)"
        >
          Next
        </button>
      </nav>
    </div>
    <div
      v-if="context"
      ref="contextElement"
      class="cm-data-table__context"
      role="menu"
      tabindex="-1"
      aria-label="Row actions"
      :style="{ left: `${context.x}px`, top: `${context.y}px` }"
    >
      <button
        v-for="action in rowActions"
        :key="action.id"
        type="button"
        role="menuitem"
        :disabled="
          typeof action.disabled === 'function' ? action.disabled(context.row) : action.disabled
        "
        :data-danger="action.danger || undefined"
        @click="runRowAction(action)"
      >
        {{ action.label }}
      </button>
    </div>
  </section>
</template>

<style>
.cm-data-table {
  --cm-table-cell-padding: 0.65rem;
  color: var(--cm-text-primary, var(--cm-text, #1d2733));
  font-family: var(--cm-font-body, inherit);
  font-size: var(--cm-font-size-base, 0.875rem);
  line-height: 1.45;
  background: var(--cm-surface, #fff);
  border: 1px solid var(--cm-border, #d9e0e8);
  border-radius: var(--cm-radius-md, var(--cm-radius, 0.6rem));
  min-width: 0;
  max-width: 100%;
  isolation: isolate;
}
.cm-data-table__filters {
  display: flex;
  align-items: end;
  flex-wrap: wrap;
  gap: 0.75rem;
  padding: 0.75rem;
}
.cm-data-table__search {
  display: grid;
  flex: 1 1 15rem;
  min-width: 0;
}
.cm-data-table__search input,
.cm-data-table__filter input,
.cm-data-table__footer select {
  min-height: var(--cm-control-height, 2.25rem);
  padding: 0.45rem 0.65rem;
  border: 1px solid var(--cm-border, #d9e0e8);
  border-radius: var(--cm-radius, 0.6rem);
  background: var(--cm-surface, #fff);
  color: inherit;
  font: inherit;
}
.cm-data-table__field-filters {
  display: flex;
  flex: 1 1 auto;
  flex-wrap: wrap;
  gap: 0.65rem;
}
.cm-data-table__filter {
  min-width: 0;
  flex: 1 1 9rem;
  display: grid;
  gap: 0.25rem;
  font-size: 0.8rem;
}
.cm-data-table__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  padding: 0 0.75rem 0.75rem;
}
.cm-data-table__selection {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  min-height: var(--cm-control-height, 2.25rem);
  padding: 0 0.75rem;
  background: color-mix(in srgb, var(--cm-accent, #2563eb) 8%, var(--cm-surface, #fff));
}
.cm-data-table__column-menu {
  position: relative;
}
.cm-data-table__column-menu summary {
  cursor: pointer;
  list-style: none;
  padding: 0.25rem 0.4rem;
  border-radius: 0.3rem;
}
.cm-data-table__column-options {
  position: fixed;
  inset: auto;
  margin: 0;
  z-index: var(--cm-layer-dropdown, 40);
  display: grid;
  box-sizing: border-box;
  gap: 0.35rem;
  min-width: min(10rem, calc(100vw - 1rem));
  max-width: calc(100vw - 1rem);
  max-height: 16rem;
  overflow: auto;
  padding: 0.55rem;
  border: 1px solid var(--cm-border, #d9e0e8);
  border-radius: 0.45rem;
  background: var(--cm-surface, #fff);
  box-shadow: 0 4px 14px rgb(0 0 0 / 12%);
  color: var(--cm-text, #1d2733);
}
.cm-data-table__column-options:popover-open {
  position: fixed;
  margin: 0;
}
.cm-data-table__column-setting {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
}
.cm-data-table__column-options label {
  display: flex;
  align-items: center;
  gap: 0.45rem;
  white-space: nowrap;
}
.cm-data-table__column-options select {
  min-height: 2rem;
  max-width: 10rem;
  border: 1px solid var(--cm-border, #d9e0e8);
  border-radius: 0.35rem;
  padding: 0.25rem 0.4rem;
  background: var(--cm-surface, #fff);
  color: inherit;
  font: inherit;
}
.cm-data-table__scroll-hint {
  margin: 0;
  padding: 0.25rem 0.75rem;
  color: var(--cm-muted, #64748b);
  font-size: 0.75rem;
}
.cm-data-table__scroll {
  max-width: 100%;
  overflow: auto;
  overscroll-behavior-inline: contain;
  scrollbar-width: thin;
}
.cm-data-table__scroll--virtual {
  max-height: 30rem;
}
.cm-data-table table {
  width: max-content;
  min-width: 100%;
  border-collapse: separate;
  border-spacing: 0;
}
.cm-data-table th,
.cm-data-table td {
  position: relative;
  box-sizing: border-box;
  padding: var(--cm-table-cell-padding) 0.75rem;
  overflow-wrap: anywhere;
  border-block-end: 1px solid var(--cm-border, #d9e0e8);
  background: var(--cm-surface, #fff);
  text-align: start;
}
.cm-data-table[data-density='compact'] {
  --cm-table-cell-padding: 0.35rem;
}
.cm-data-table[data-density='spacious'] {
  --cm-table-cell-padding: 0.9rem;
}
.cm-data-table thead th {
  position: sticky;
  inset-block-start: 0;
  z-index: 2;
  background: var(--cm-bg-subtle, var(--cm-surface-raised, #f7f9fc));
  white-space: nowrap;
}
.cm-data-table tbody tr.cm-data-table__row--selected td {
  background: color-mix(in srgb, var(--cm-accent, #2563eb) 10%, var(--cm-surface, #fff));
}
.cm-data-table tbody tr.cm-data-table__row--selected {
  font-weight: inherit;
}
.cm-data-table__heading {
  display: flex;
  align-items: center;
  gap: 0.35rem;
  justify-content: space-between;
}
.cm-data-table__sort {
  border: 0;
  padding: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}
.cm-data-table__resize {
  position: absolute;
  inset-block: 0;
  inset-inline-end: 0;
  z-index: 3;
  width: 0.55rem;
  cursor: col-resize;
  touch-action: none;
}
.cm-data-table__resize:focus-visible {
  outline: 2px solid var(--cm-focus, #2563eb);
  outline-offset: -2px;
}
.cm-data-table__select-cell {
  position: sticky !important;
  inset-inline-start: 0;
  z-index: 1;
  width: 2.75rem;
  min-width: 2.75rem;
  text-align: center !important;
}
.cm-data-table__action-cell {
  position: sticky !important;
  inset-inline-end: 0;
  z-index: 1;
  min-width: 6rem;
  width: 6rem;
  white-space: nowrap;
}
.cm-data-table :is(th, td)[data-fixed] {
  z-index: 1;
}
.cm-data-table thead :is([data-fixed], .cm-data-table__select-cell, .cm-data-table__action-cell) {
  z-index: 3;
}
.cm-data-table [data-fixed='start'],
.cm-data-table__select-cell {
  box-shadow: 1px 0 var(--cm-border, #d9e0e8);
}
.cm-data-table [data-fixed='end'],
.cm-data-table__action-cell {
  box-shadow: -1px 0 var(--cm-border, #d9e0e8);
}
.cm-data-table tbody tr:hover td {
  background: color-mix(in srgb, var(--cm-accent, #2563eb) 4%, var(--cm-surface, #fff));
}
.cm-data-table tbody td {
  font-variant-numeric: tabular-nums;
}
.cm-data-table__row-action-trigger {
  min-height: 2rem;
  border: 1px solid var(--cm-border, #d9e0e8);
  border-radius: 0.35rem;
  padding: 0.35rem 0.6rem;
  background: var(--cm-surface, #fff);
  color: inherit;
  font: inherit;
  cursor: pointer;
}
.cm-data-table__state {
  padding: 2rem !important;
  text-align: center !important;
  color: var(--cm-muted, #64748b);
}
.cm-data-table__spacer td {
  padding: 0 !important;
  border: 0;
}
.cm-data-table__summary-scope {
  display: inline-block;
  margin-inline-end: 0.75rem;
  color: inherit;
  font-size: 0.8rem;
}
.cm-data-table tfoot {
  position: sticky;
  inset-block-end: 0;
  z-index: 2;
}
.cm-data-table tfoot td {
  background: var(--cm-bg-subtle, var(--cm-surface-raised, #f7f9fc));
}
.cm-data-table__footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 0.75rem;
  padding: 0.75rem;
  font-size: 0.85rem;
}
.cm-data-table__pagination {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.cm-data-table__pagination button,
.cm-data-table__context button,
.cm-data-table__column-options button {
  min-height: 2rem;
  border: 1px solid var(--cm-border, #d9e0e8);
  border-radius: 0.35rem;
  padding: 0.35rem 0.6rem;
  background: var(--cm-surface, #fff);
  color: inherit;
  font: inherit;
  cursor: pointer;
}
.cm-data-table button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.cm-data-table__context {
  position: fixed;
  z-index: var(--cm-layer-dropdown, 40);
  display: grid;
  gap: 0.25rem;
  min-width: min(12rem, calc(100vw - 1rem));
  max-width: calc(100vw - 1rem);
  max-height: calc(100dvh - 1rem);
  overflow: auto;
  padding: 0.4rem;
  border: 1px solid var(--cm-border, #d9e0e8);
  border-radius: 0.45rem;
  background: var(--cm-surface, #fff);
  box-shadow: 0 5px 18px rgb(0 0 0 / 16%);
}
.cm-data-table__context [data-danger] {
  color: var(--cm-danger, #b42318);
}
.cm-data-table__sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
.cm-data-table :where(button, input, select, summary, [tabindex='0']):focus-visible {
  outline: 3px solid var(--cm-focus, #2563eb);
  outline-offset: 2px;
}
@media (max-width: 640px) {
  .cm-data-table__filters {
    align-items: stretch;
  }
  .cm-data-table__search,
  .cm-data-table__field-filters {
    flex-basis: 100%;
  }
  .cm-data-table__footer {
    align-items: flex-start;
    flex-direction: column;
  }
  .cm-data-table__pagination {
    flex-wrap: wrap;
    max-width: 100%;
    align-self: flex-start;
  }
  .cm-data-table__filters input {
    max-width: 100%;
    width: 100%;
    box-sizing: border-box;
  }
}
</style>
