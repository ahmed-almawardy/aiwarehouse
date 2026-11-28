#!/usr/bin/env node
/**
 * Verify that every relative source import in app/ points to a real file.
 * This intentionally uses only Node built-ins, so it can run before npm install.
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const projectRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const appRoot = path.join(projectRoot, 'app')
const sourceExtensions = ['.ts', '.tsx', '.js', '.jsx', '.vue', '.mjs', '.json']
const sourceExtensionsToScan = new Set(['.ts', '.tsx', '.js', '.jsx', '.vue', '.mjs'])
const failures = []
let inspectedFiles = 0
let inspectedImports = 0

function walk(directory) {
  if (!fs.existsSync(directory)) return
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const absolute = path.join(directory, entry.name)
    if (entry.isDirectory()) walk(absolute)
    else if (sourceExtensionsToScan.has(path.extname(entry.name))) inspectFile(absolute)
  }
}

function resolveLocalImport(importer, specifier) {
  const base = path.resolve(path.dirname(importer), specifier)
  const candidates = path.extname(base)
    ? [base]
    : [base, ...sourceExtensions.map(extension => `${base}${extension}`), ...sourceExtensions.map(extension => path.join(base, `index${extension}`))]
  return candidates.find(candidate => fs.existsSync(candidate) && fs.statSync(candidate).isFile())
}

function inspectFile(filePath) {
  inspectedFiles += 1
  const source = fs.readFileSync(filePath, 'utf8')
  const importPattern = /(?:\bfrom\s*|\bimport\s*)['"](\.{1,2}\/[^'"]+)['"]/g
  for (const match of source.matchAll(importPattern)) {
    inspectedImports += 1
    const specifier = match[1]
    if (!resolveLocalImport(filePath, specifier)) {
      failures.push(`${path.relative(projectRoot, filePath)} -> ${specifier}`)
    }
  }
}

walk(appRoot)
if (failures.length) {
  console.error('Missing relative frontend import(s):')
  for (const failure of failures) console.error(`  - ${failure}`)
  process.exitCode = 1
} else {
  console.log(`Frontend import check passed: ${inspectedImports} relative imports in ${inspectedFiles} source files.`)
}
