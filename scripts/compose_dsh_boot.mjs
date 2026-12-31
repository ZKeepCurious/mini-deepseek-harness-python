/**
 * 从 deepseek-harness 已 bundle 的 web client 包组装 boot-manifest.json，
 * 供 mini `miniharness/web/dsh_boot.py` 注入 index 并由 `dsh_plugins.py` 服务 `/plugins`。
 */
import { createHash } from 'node:crypto'
import { createRequire } from 'node:module'
import { readFileSync, writeFileSync, mkdirSync, existsSync, statSync, globSync, readdirSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const MINI_ROOT = resolve(__dirname, '..')
const DSH_ROOT = process.env.MINIHARNESS_DSH_ROOT
  ? resolve(process.env.MINIHARNESS_DSH_ROOT)
  : resolve(MINI_ROOT, '..', 'deepseek-harness')

const OUT_DIR = process.env.MINIHARNESS_OFFICIAL_DSH_BOOT_MANIFEST
  ? dirname(resolve(process.env.MINIHARNESS_OFFICIAL_DSH_BOOT_MANIFEST))
  : join(MINI_ROOT, '.official-dsh')
const OUT_FILE = process.env.MINIHARNESS_OFFICIAL_DSH_BOOT_MANIFEST
  ?? join(OUT_DIR, 'boot-manifest.json')

const BUNDLE_LAYERS = ['packages/bundle/base', 'packages/bundle/web-app'].map(dir => ({
  dir: join(DSH_ROOT, dir),
  manifest: join(DSH_ROOT, dir, 'package.json'),
}))

for (const layer of BUNDLE_LAYERS) {
  if (!existsSync(layer.manifest)) {
    throw new Error(`compose_dsh_boot: missing ${layer.manifest}; set MINIHARNESS_DSH_ROOT`)
  }
}

const bundleResolvers = BUNDLE_LAYERS.map(layer => createRequire(layer.manifest))
const webBundleResolver = bundleResolvers[1]
if (webBundleResolver === undefined) throw new Error('compose_dsh_boot: web bundle resolver missing')

const appBoot = await import(pathToFileURL(webBundleResolver.resolve('@deepseek-ai/dsh-app-boot')).href)
const clientModules = await import(pathToFileURL(webBundleResolver.resolve('@deepseek-ai/dsh-client-modules')).href)
const { orderByModuleGraph } = clientModules

const workspacePackageManifests = new Map(
  globSync('packages/*/*/package.json', { cwd: DSH_ROOT }).map(relative => {
    const path = join(DSH_ROOT, relative)
    const pkg = JSON.parse(readFileSync(path, 'utf8'))
    if (pkg.name === undefined) throw new Error(`compose_dsh_boot: package has no name: ${path}`)
    return [pkg.name, path]
  }),
)

function resolveClientExport(packagePath, pkg) {
  const declared = pkg.exports?.['./client']
  const relative = typeof declared === 'string' ? declared : declared?.default
  if (relative === undefined) {
    throw new Error(`compose_dsh_boot: ${pkg.name ?? packagePath} has dsh.client but no ./client export`)
  }
  return resolve(dirname(packagePath), relative)
}

const comboReference = (ids, rev) =>
  `plugins/??${ids.map(id => `${id}/client.js`).join(',')}&rev=${rev}`

function artifactRevision(filePath) {
  const st = statSync(filePath)
  const hash = createHash('sha1')
  hash.update('plugin-artifact')
  hash.update('\0')
  for (const part of [String(st.mtimeMs), String(st.ctimeMs ?? st.mtimeMs), String(st.size)]) {
    hash.update(`${Buffer.byteLength(part)}:`)
    hash.update(part)
  }
  return hash.digest('hex').slice(0, 8)
}

function loadWebPlugins() {
  const entries = appBoot.composeEntries(BUNDLE_LAYERS.map(layer => {
    const declared = JSON.parse(readFileSync(layer.manifest, 'utf8')).dsh.bundle
    return appBoot.bundlePatchPaths(layer.dir, declared).flatMap(patch =>
      appBoot.loadOverlayPatches('compose_dsh_boot', patch))
  }))
  const plugins = []
  for (const entry of entries) {
    if (entry.disabled === true || typeof entry.name !== 'string') continue
    if (SKIP_CORDIS_RUNNER && S2_EXCLUDED_WEB_CLIENTS.has(entry.name)) continue
    const packagePath = workspacePackageManifests.get(entry.name)
    if (packagePath === undefined) continue
    const pkg = JSON.parse(readFileSync(packagePath, 'utf8'))
    const declaration = pkg.dsh?.client
    if (declaration?.platform !== 'web') continue
    const bundlePath = resolveClientExport(packagePath, pkg)
    if (!existsSync(bundlePath)) {
      throw new Error(
        `compose_dsh_boot: missing built client bundle ${bundlePath}; run upstream client bundle first`,
      )
    }
    const rev = artifactRevision(bundlePath)
    plugins.push({
      id: entry.name,
      bundlePath,
      rev,
      url: comboReference([entry.name], rev),
      ...(declaration.inject === undefined ? {} : { inject: declaration.inject }),
      ...(declaration.external === undefined ? {} : { external: declaration.external }),
      ...(declaration.immediately === true ? { immediately: true } : {}),
    })
  }
  return orderByModuleGraph(plugins)
}

const CLIENT_MODULES_ID = '@deepseek-ai/dsh-client-modules'
const BOOTSTRAP_IDS = [CLIENT_MODULES_ID]

// S1 shim 已落地：默认保留 ui-cordis / cordis-client-runner。仅当显式跳过时省略（设计稿 §8 S2）。
const S2_EXCLUDED_WEB_CLIENTS = new Set([
  '@deepseek-ai/dsh-cordis-client-runner',
  '@deepseek-ai/dsh-client-ui-cordis',
])
const SKIP_CORDIS_RUNNER = ['1', 'true', 'yes', 'on'].includes(
  (process.env.MINIHARNESS_OFFICIAL_DSH_SKIP_CORDIS_RUNNER ?? '').trim().toLowerCase(),
)

function batchRev(entryIds, plugins) {
  const byId = new Map(plugins.map(p => [p.id, p]))
  const joined = entryIds.map(id => byId.get(id).rev).join('\0')
  return createHash('sha1').update(joined).digest('hex').slice(0, 8)
}

function buildGraph(plugins) {
  const bootstrapEntries = plugins
    .map(p => p.id)
    .filter(id => BOOTSTRAP_IDS.includes(id))
  const applicationEntries = plugins
    .map(p => p.id)
    .filter(id => !BOOTSTRAP_IDS.includes(id))
  const entries = plugins.map(({ bundlePath: _bundlePath, ...entry }) => entry)
  const batches = []
  if (bootstrapEntries.length > 0) {
    const rev = batchRev(bootstrapEntries, plugins)
    batches.push({
      phase: 'bootstrap',
      url: comboReference(bootstrapEntries, rev),
      rev,
      entries: bootstrapEntries,
    })
  }
  if (applicationEntries.length > 0) {
    const rev = batchRev(applicationEntries, plugins)
    batches.push({
      phase: 'application',
      url: comboReference(applicationEntries, rev),
      rev,
      entries: applicationEntries,
    })
  }
  const rev = createHash('sha1').update(JSON.stringify({ entries, batches })).digest('hex').slice(0, 8)
  return { rev, entries, batches }
}

function routeKey(documentRelativeUrl) {
  return documentRelativeUrl.startsWith('/') ? documentRelativeUrl : `/${documentRelativeUrl}`
}

const CLIENT_CHUNK_FILE = /^[a-zA-Z0-9_.-]+\.js(\.map)?$/

function chunkContentType(fileName) {
  return fileName.endsWith('.map') ? 'application/json; charset=utf-8' : 'text/javascript; charset=utf-8'
}

function buildRoutes(graph, plugins) {
  const byId = new Map(plugins.map(p => [p.id, p]))
  const routes = {}
  for (const plugin of plugins) {
    routes[routeKey(plugin.url)] = { kind: 'file', path: plugin.bundlePath }
    const libDir = dirname(plugin.bundlePath)
    for (const fileName of readdirSync(libDir)) {
      if (fileName === 'client.node.js' || fileName.startsWith('client.node.')) continue
      if (!CLIENT_CHUNK_FILE.test(fileName)) continue
      const chunkPath = join(libDir, fileName)
      if (!existsSync(chunkPath)) continue
      const key = `/plugins/${plugin.id}/${fileName}?rev=${plugin.rev}`
      routes[key] = {
        kind: 'file',
        path: chunkPath,
        content_type: chunkContentType(fileName),
      }
    }
  }
  for (const batch of graph.batches) {
    routes[routeKey(batch.url)] = {
      kind: 'concat',
      paths: batch.entries.map(id => {
        const plugin = byId.get(id)
        if (plugin === undefined) throw new Error(`batch references unknown plugin ${id}`)
        return plugin.bundlePath
      }),
    }
  }
  return routes
}

function buildPackageAssets(plugins) {
  const packageAssets = {}
  for (const plugin of plugins) {
    const packagePath = workspacePackageManifests.get(plugin.id)
    if (packagePath === undefined) continue
    const pkg = JSON.parse(readFileSync(packagePath, 'utf8'))
    const assetExport = pkg.exports?.['./assets/*']
    if (assetExport === undefined) continue
    const target = typeof assetExport === 'string' ? assetExport : assetExport?.default
    if (typeof target !== 'string') continue
    const assetsRoot = resolve(dirname(packagePath), target.replace(/\/?\*$/u, ''))
    if (!existsSync(assetsRoot)) continue
    const files = globSync('**/*', { cwd: assetsRoot, nodir: true })
    if (files.length === 0) continue
    const mapping = {}
    for (const rel of files) {
      const normalized = rel.replace(/\\/g, '/')
      mapping[normalized] = join(assetsRoot, rel)
    }
    packageAssets[plugin.id] = mapping
  }
  return packageAssets
}

const plugins = loadWebPlugins()
const graph = buildGraph(plugins)
const routes = buildRoutes(graph, plugins)
const packageAssets = buildPackageAssets(plugins)
if (Object.keys(packageAssets).length > 0) {
  routes.__package_assets__ = packageAssets
}

mkdirSync(OUT_DIR, { recursive: true })
const payload = { dshRoot: DSH_ROOT, graph, routes, pluginCount: plugins.length }
writeFileSync(OUT_FILE, `${JSON.stringify(payload, null, 2)}\n`, 'utf8')
process.stdout.write(`wrote ${OUT_FILE} (${plugins.length} web client plugins)\n`)