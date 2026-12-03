import DOMPurify from 'dompurify'
import type { Config } from 'dompurify'

/**
 * Sanitize author-supplied HTML (knowledge base articles, drafts).
 * DOMPurify strips scripts, event handlers and javascript: URLs.
 */
const KB_SANITIZE_CONFIG: Config = {
  FORBID_TAGS: ['script', 'style', 'iframe', 'object', 'embed', 'form', 'input', 'button', 'link', 'meta'],
  FORBID_ATTR: ['onerror', 'onload', 'onclick', 'srcdoc'],
  ALLOW_DATA_ATTR: true,
}

export function sanitizeKbHtml(html: string | null | undefined): string {
  if (!html) return ''
  return DOMPurify.sanitize(html, KB_SANITIZE_CONFIG)
}
