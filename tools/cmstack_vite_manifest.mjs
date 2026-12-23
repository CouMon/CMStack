import { lstatSync, mkdirSync, readdirSync, renameSync, rmdirSync } from 'node:fs'
import { dirname, isAbsolute, relative, resolve, sep } from 'node:path'

function isPathInside(parent, candidate) {
  const path = relative(parent, candidate)
  return path !== '' && path !== '..' && !path.startsWith(`..${sep}`) && !isAbsolute(path)
}

function assertDirectory(path, { create = false } = {}) {
  try {
    const info = lstatSync(path)
    if (!info.isDirectory() || info.isSymbolicLink()) {
      throw new Error(`Unsafe Vite manifest directory: ${path}`)
    }
  } catch (error) {
    if (error.code !== 'ENOENT' || !create) throw error
    mkdirSync(path)
  }
}

function ensureDestinationDirectory(appRoot, destinationDirectory) {
  if (!isPathInside(appRoot, destinationDirectory)) {
    throw new Error(`Vite manifest destination is outside the app root: ${destinationDirectory}`)
  }

  const relativePath = relative(appRoot, destinationDirectory)
  let current = appRoot
  assertDirectory(current)
  for (const segment of relativePath.split(sep)) {
    current = resolve(current, segment)
    assertDirectory(current, { create: true })
  }
}

function assertNoManifestBasename(directory) {
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    if (entry.name === 'manifest.json') {
      throw new Error(`Vite manifest remains in published dist: ${resolve(directory, entry.name)}`)
    }
    if (entry.isDirectory() && !entry.isSymbolicLink()) {
      assertNoManifestBasename(resolve(directory, entry.name))
    }
  }
}

export function cmstackViteManifestRelocation() {
  let resolvedConfig

  return {
    name: 'cmstack-vite-manifest-relocation',
    apply: 'build',
    configResolved(config) {
      resolvedConfig = config
    },
    writeBundle() {
      if (!resolvedConfig)
        throw new Error('Vite config was not resolved before manifest relocation')

      const appRoot = resolve(resolvedConfig.root, '..')
      const distRoot = resolve(resolvedConfig.build.outDir)
      if (!isPathInside(resolvedConfig.root, distRoot)) {
        throw new Error(`Vite dist directory is outside the web root: ${distRoot}`)
      }
      const distInfo = lstatSync(distRoot)
      if (!distInfo.isDirectory() || distInfo.isSymbolicLink()) {
        throw new Error(`Unsafe Vite dist directory: ${distRoot}`)
      }

      const sourceDirectory = resolve(distRoot, '.vite')
      const sourceManifest = resolve(sourceDirectory, 'manifest.json')
      if (!isPathInside(distRoot, sourceManifest)) {
        throw new Error(`Vite manifest source is outside dist: ${sourceManifest}`)
      }

      let sourceDirectoryInfo
      let sourceManifestInfo
      try {
        sourceDirectoryInfo = lstatSync(sourceDirectory)
        sourceManifestInfo = lstatSync(sourceManifest)
      } catch (error) {
        throw new Error(`Vite build did not emit ${sourceManifest}`, { cause: error })
      }
      if (
        !sourceDirectoryInfo.isDirectory() ||
        sourceDirectoryInfo.isSymbolicLink() ||
        !sourceManifestInfo.isFile() ||
        sourceManifestInfo.isSymbolicLink()
      ) {
        throw new Error(`Unsafe Vite manifest source: ${sourceManifest}`)
      }

      const destinationDirectory = resolve(appRoot, '.cmstack', 'build')
      ensureDestinationDirectory(appRoot, destinationDirectory)
      const destinationManifest = resolve(destinationDirectory, 'vite-manifest.json')
      try {
        const destinationInfo = lstatSync(destinationManifest)
        if (!destinationInfo.isFile() || destinationInfo.isSymbolicLink()) {
          throw new Error(`Unsafe Vite manifest destination: ${destinationManifest}`)
        }
      } catch (error) {
        if (error.code !== 'ENOENT') throw error
      }

      renameSync(sourceManifest, destinationManifest)
      try {
        rmdirSync(sourceDirectory)
      } catch (error) {
        if (error.code !== 'ENOTEMPTY' && error.code !== 'EEXIST') throw error
      }
      assertNoManifestBasename(distRoot)
    },
  }
}
