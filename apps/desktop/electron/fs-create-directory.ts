import fs from 'node:fs'
import path from 'node:path'

const WINDOWS_INVALID_CHARACTER_RE = /[<>:"|?*]/
const WINDOWS_RESERVED_NAME_RE = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?$/i

function hasControlCharacter(value: string): boolean {
  return [...value].some(character => {
    const code = character.charCodeAt(0)

    return code <= 0x1f || code === 0x7f
  })
}

export interface CreateDirectoryDeps {
  directoryExists: (value: string) => boolean
  expandUserPath: (value: string) => string
  platform?: NodeJS.Platform
  resolveRequestedPathForIpc: (value: string, options: { purpose: string }) => string
}

export async function createDirectoryForIpc(
  parentPath: unknown,
  newName: unknown,
  { directoryExists, expandUserPath, platform = process.platform, resolveRequestedPathForIpc }: CreateDirectoryDeps
): Promise<{ path: string }> {
  const rawParent = String(parentPath || '').trim()
  const name = String(newName || '').trim()

  if (
    !rawParent ||
    !name ||
    name === '.' ||
    name === '..' ||
    name.includes('/') ||
    name.includes('\\') ||
    hasControlCharacter(name)
  ) {
    throw new Error('Invalid folder name')
  }

  if (Buffer.byteLength(name, 'utf8') > 255) {
    throw new Error('Folder name is too long')
  }

  if (
    platform === 'win32' &&
    (WINDOWS_INVALID_CHARACTER_RE.test(name) || WINDOWS_RESERVED_NAME_RE.test(name) || name.endsWith('.'))
  ) {
    throw new Error('Invalid folder name on Windows')
  }

  const parent = resolveRequestedPathForIpc(expandUserPath(rawParent), { purpose: 'Create directory' })

  if (!directoryExists(parent)) {
    throw new Error('Parent directory does not exist')
  }

  const target = path.join(parent, name)

  if (fs.existsSync(target)) {
    throw new Error(`"${name}" already exists`)
  }

  await fs.promises.mkdir(target)

  return { path: target }
}
