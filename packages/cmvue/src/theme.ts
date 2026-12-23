/**
 * Lightweight runtime controls for the CMVue design axes.
 *
 * Import `@cmvue/ui/theme.css` once in the application entry point. This module
 * only applies data attributes and never installs globals during import.
 */

export const CM_THEMES = [
  'minimal',
  'developer',
  'future',
  'enterprise',
  'finance',
  'studio',
] as const
export const CM_MODES = ['light', 'dark', 'system'] as const
export const CM_DENSITIES = ['compact', 'comfortable', 'spacious'] as const
export const CM_LAYOUTS = ['sidebar', 'topbar', 'rail', 'workspace', 'focus'] as const

export type CmTheme = (typeof CM_THEMES)[number]
export type CmMode = (typeof CM_MODES)[number]
export type CmResolvedMode = Exclude<CmMode, 'system'>
export type CmDensity = (typeof CM_DENSITIES)[number]
export type CmLayout = (typeof CM_LAYOUTS)[number]

export interface CmThemePreferences {
  theme: CmTheme
  mode: CmMode
  density: CmDensity
  layout: CmLayout
}

export const CM_THEME_COMBINATION_COUNT =
  CM_THEMES.length * 2 * CM_DENSITIES.length * CM_LAYOUTS.length

export const DEFAULT_CM_THEME_PREFERENCES: Readonly<CmThemePreferences> = Object.freeze({
  theme: 'minimal',
  mode: 'system',
  density: 'comfortable',
  layout: 'sidebar',
})

export const CM_THEME_STORAGE_KEY = 'cmvue:preferences:v1'

const valid = <T extends readonly string[]>(options: T, value: unknown): value is T[number] =>
  typeof value === 'string' && options.includes(value)

export function isCmThemePreferences(value: unknown): value is CmThemePreferences {
  if (typeof value !== 'object' || value === null) return false
  const candidate = value as Record<string, unknown>
  return (
    valid(CM_THEMES, candidate.theme) &&
    valid(CM_MODES, candidate.mode) &&
    valid(CM_DENSITIES, candidate.density) &&
    valid(CM_LAYOUTS, candidate.layout)
  )
}

export function normalizeCmThemePreferences(value: unknown): CmThemePreferences {
  if (isCmThemePreferences(value)) return { ...value }
  if (typeof value !== 'object' || value === null) return { ...DEFAULT_CM_THEME_PREFERENCES }
  const candidate = value as Record<string, unknown>
  return {
    theme: valid(CM_THEMES, candidate.theme) ? candidate.theme : DEFAULT_CM_THEME_PREFERENCES.theme,
    mode: valid(CM_MODES, candidate.mode) ? candidate.mode : DEFAULT_CM_THEME_PREFERENCES.mode,
    density: valid(CM_DENSITIES, candidate.density)
      ? candidate.density
      : DEFAULT_CM_THEME_PREFERENCES.density,
    layout: valid(CM_LAYOUTS, candidate.layout)
      ? candidate.layout
      : DEFAULT_CM_THEME_PREFERENCES.layout,
  }
}

export function enumerateCmThemeCombinations(): CmThemePreferences[] {
  const combinations: CmThemePreferences[] = []
  for (const theme of CM_THEMES) {
    for (const mode of ['light', 'dark'] as const) {
      for (const density of CM_DENSITIES) {
        for (const layout of CM_LAYOUTS) combinations.push({ theme, mode, density, layout })
      }
    }
  }
  return combinations
}

export interface CmThemeControllerOptions {
  /** Target defaults to `document.documentElement`; injectable for embedded roots and tests. */
  target?: HTMLElement
  /** Storage defaults to localStorage. Pass null to disable persistence. */
  storage?: Storage | null
  /** Override the media query source. */
  colorScheme?: MediaQueryList | null
  /** Override storage key when an application needs isolated preference scopes. */
  storageKey?: string
  /** Initial values take precedence over saved preferences. */
  initial?: Partial<CmThemePreferences>
}

export interface CmThemeController {
  getPreferences(): CmThemePreferences
  setPreferences(update: Partial<CmThemePreferences>): CmThemePreferences
  reset(): CmThemePreferences
  dispose(): void
}

function safeRead(storage: Storage | null, key: string): unknown {
  if (!storage) return undefined
  try {
    const raw = storage.getItem(key)
    return raw ? JSON.parse(raw) : undefined
  } catch {
    return undefined
  }
}

function safeWrite(storage: Storage | null, key: string, value: CmThemePreferences): void {
  try {
    storage?.setItem(key, JSON.stringify(value))
  } catch {
    // Private browsing, disabled storage, or quota exhaustion must not break theming.
  }
}

function resolveMode(mode: CmMode, colorScheme: MediaQueryList | null): CmResolvedMode {
  return mode === 'system' ? (colorScheme?.matches ? 'dark' : 'light') : mode
}

/**
 * Creates a target-scoped theme controller. Call `dispose()` when its owning app
 * unmounts; it removes system and cross-tab listeners.
 */
export function createCmThemeController(options: CmThemeControllerOptions = {}): CmThemeController {
  const target =
    options.target ?? (typeof document !== 'undefined' ? document.documentElement : undefined)
  if (!target) throw new Error('createCmThemeController requires a target outside the browser')

  const storageKey = options.storageKey ?? CM_THEME_STORAGE_KEY
  let storage = options.storage
  if (storage === undefined) {
    try {
      storage = typeof localStorage === 'undefined' ? null : localStorage
    } catch {
      storage = null
    }
  }
  let colorScheme = options.colorScheme
  if (colorScheme === undefined) {
    colorScheme =
      typeof window !== 'undefined' && typeof window.matchMedia === 'function'
        ? window.matchMedia('(prefers-color-scheme: dark)')
        : null
  }

  const saved = normalizeCmThemePreferences(safeRead(storage, storageKey))
  let preferences = normalizeCmThemePreferences({ ...saved, ...options.initial })
  let disposed = false

  const apply = (persist: boolean) => {
    target.dataset.cmTheme = preferences.theme
    target.dataset.cmMode = resolveMode(preferences.mode, colorScheme ?? null)
    target.dataset.cmModePreference = preferences.mode
    target.dataset.cmDensity = preferences.density
    target.dataset.cmLayout = preferences.layout
    if (persist) safeWrite(storage ?? null, storageKey, preferences)
  }
  const onColorSchemeChange = () => {
    if (!disposed && preferences.mode === 'system') apply(false)
  }
  const onStorage = (event: StorageEvent) => {
    if (event.key !== storageKey || !event.newValue) return
    try {
      const next: unknown = JSON.parse(event.newValue)
      if (isCmThemePreferences(next)) {
        preferences = next
        apply(false)
      }
    } catch {
      // Ignore malformed values written by another tab or application version.
    }
  }

  apply(false)
  colorScheme?.addEventListener?.('change', onColorSchemeChange)
  if (typeof window !== 'undefined') window.addEventListener('storage', onStorage)

  return {
    getPreferences: () => ({ ...preferences }),
    setPreferences(update) {
      if (disposed) throw new Error('CMVue theme controller has been disposed')
      preferences = normalizeCmThemePreferences({ ...preferences, ...update })
      apply(true)
      return { ...preferences }
    },
    reset() {
      if (disposed) throw new Error('CMVue theme controller has been disposed')
      preferences = { ...DEFAULT_CM_THEME_PREFERENCES }
      apply(true)
      return { ...preferences }
    },
    dispose() {
      if (disposed) return
      disposed = true
      colorScheme?.removeEventListener?.('change', onColorSchemeChange)
      if (typeof window !== 'undefined') window.removeEventListener('storage', onStorage)
    },
  }
}
