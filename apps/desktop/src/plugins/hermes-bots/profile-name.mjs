const ASCII_SLUG_CHAR = /^[a-z0-9_-]$/
const UNICODE_WORD_CHAR = /^[\p{L}\p{N}]$/u

export function slugifyProfileName(value) {
  const tokens = []

  for (const char of String(value || '')
    .normalize('NFKD')
    .toLowerCase()) {
    if (ASCII_SLUG_CHAR.test(char)) {
      tokens.push(char)
    } else if (UNICODE_WORD_CHAR.test(char)) {
      tokens.push(`-u${char.codePointAt(0).toString(16)}-`)
    } else {
      tokens.push('-')
    }
  }

  return tokens
    .join('')
    .replace(/-+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 64)
}

export function botProfileIdentity(name, title) {
  const enteredName = String(name || '').trim()
  const slug = slugifyProfileName(enteredName)
  const enteredTitle = String(title || '').trim()

  return {
    slug,
    title: enteredTitle || (enteredName !== slug ? enteredName : '')
  }
}
