import type { Draft, SubtitleCue } from './types'

const TAG_RE = /<[^<>]{1,64}>|\{[^{}]{1,64}\}/g
const SPEAKER_PREFIX_RE = /^[-\u2013\u2014]\s*/

const SCRIPT_PATTERNS: ReadonlyArray<[string, RegExp]> = [
  ['kana', /[\u3040-\u30FF]/g],
  ['hangul', /[\uAC00-\uD7AF\u1100-\u11FF\u3130-\u318F]/g],
  ['cjk', /[\u3400-\u9FFF]/g],
  ['cyrillic', /[\u0400-\u04FF]/g],
  ['arabic', /[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]/g],
  ['devanagari', /[\u0900-\u097F]/g],
  ['thai', /[\u0E00-\u0E7F]/g],
  ['latin', /[A-Za-z]/g],
]

function dominantScript(line: string): string | null {
  const cleaned = line.replace(TAG_RE, '').replace(SPEAKER_PREFIX_RE, '').trim()
  if (!cleaned) return null
  const counts: Record<string, number> = {}
  for (const [name, re] of SCRIPT_PATTERNS) {
    const matches = cleaned.match(re)
    if (matches?.length) counts[name] = matches.length
  }
  const keys = Object.keys(counts)
  if (!keys.length) return null
  if (counts.kana && counts.kana + (counts.cjk || 0) >= (counts.latin || 0)) return 'kana'
  if (counts.hangul && counts.hangul + (counts.cjk || 0) >= (counts.latin || 0)) return 'hangul'
  return keys.reduce((best, cur) => (counts[cur] > counts[best] ? cur : best), keys[0])
}

const LATIN_DIACRITIC_MARKERS: ReadonlyArray<[string, RegExp]> = [
  ['es', /[¿¡ñÑ]/],
  ['pt', /[ãõÃÕ]/],
  ['fr', /[œæŒÆêëîïûùàâç]/],
  ['de', /[ßäöüÄÖÜ]/],
  ['vi', /[ăâđêôơưĂÂĐÊÔƠƯ]/],
  ['tr', /[ğışİĞŞ]/],
  ['pl', /[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]/],
]

const LATIN_STOPWORDS: Record<string, ReadonlySet<string>> = {
  en: new Set(['the', 'and', 'is', 'are', 'you', 'we', 'to', 'of', 'that', 'this', 'for', 'with', 'welcome', 'hello', 'today', 'our', 'your', 'not', 'but', 'have']),
  es: new Set(['el', 'la', 'los', 'las', 'que', 'de', 'en', 'es', 'por', 'para', 'con', 'una', 'un', 'todos', 'hola', 'bienvenidos', 'hoy', 'como', 'pero', 'del']),
  pt: new Set(['o', 'a', 'os', 'as', 'que', 'de', 'em', 'para', 'com', 'uma', 'um', 'não', 'olá', 'hoje', 'mas', 'mais', 'você', 'nós']),
  fr: new Set(['le', 'la', 'les', 'des', 'est', 'que', 'dans', 'pour', 'avec', 'une', 'bonjour', 'bienvenue', 'nous', 'vous', 'mais', 'plus', 'sont', 'pas']),
  de: new Set(['der', 'die', 'das', 'und', 'ist', 'nicht', 'ein', 'eine', 'mit', 'für', 'wir', 'sie', 'ich', 'hallo', 'willkommen', 'heute', 'aber', 'auch']),
}

function latinSublanguage(line: string): string | null {
  const cleaned = line.replace(TAG_RE, '').replace(SPEAKER_PREFIX_RE, '').trim()
  if (!cleaned) return null
  const words = cleaned.toLowerCase().match(/[a-zà-öø-ÿā-ž']+/g) || []
  if (!words.length) return null
  const scores: Record<string, number> = {}
  for (const [lang, re] of LATIN_DIACRITIC_MARKERS) {
    if (re.test(cleaned)) scores[lang] = (scores[lang] || 0) + 3
  }
  for (const [lang, vocab] of Object.entries(LATIN_STOPWORDS)) {
    const hits = words.filter(w => vocab.has(w)).length
    if (hits) scores[lang] = (scores[lang] || 0) + hits * 2
  }
  const ranked = Object.entries(scores).sort((a, b) => b[1] - a[1])
  if (!ranked.length) return null
  const [topLang, topScore] = ranked[0]
  const secondScore = ranked[1]?.[1] ?? 0
  return topScore >= 2 && topScore > secondScore ? topLang : null
}

/** Detect whether raw SRT text contains bilingual cues (two distinct scripts or Latin languages in a single cue). */
export function detectBilingualSrtText(raw: string): boolean {
  if (!raw || !raw.includes('-->')) return false
  const blocks = raw.replace(/\r\n?/g, '\n').split(/\n{2,}/)
  let checked = 0
  let bilingual = 0
  for (const block of blocks) {
    const lines = block.split('\n').map(line => line.trim()).filter(Boolean)
    const arrowIdx = lines.findIndex(line => line.includes('-->'))
    if (arrowIdx < 0) continue
    const textLines = lines.slice(arrowIdx + 1)
    if (!textLines.length) continue
    checked += 1
    if (textLines.length >= 2) {
      const scripts = new Set<string>()
      for (const line of textLines) {
        const script = dominantScript(line)
        if (script) scripts.add(script)
      }
      const compatibleJapanese = scripts.size === 2 && scripts.has('cjk') && scripts.has('kana')
      if (scripts.size >= 2 && !compatibleJapanese) {
        bilingual += 1
      } else if (textLines.length === 2 && scripts.size === 1 && scripts.has('latin')) {
        const lang0 = latinSublanguage(textLines[0])
        const lang1 = latinSublanguage(textLines[1])
        if (lang0 && lang1 && lang0 !== lang1) bilingual += 1
      }
    }
    if (checked >= 40) break
  }
  return bilingual > 0 && bilingual >= Math.max(1, Math.floor(checked / 4))
}

/** Read secondary/original caption text from a SubtitleCue or PackagingCue. */
export function cueSecondaryText(cue?: Pick<SubtitleCue, 'source_text' | 'original'> | null): string {
  return String(cue?.source_text || cue?.original || '').trim()
}

/** Progressive disclosure: show the Editor bilingual switch only when the draft has bilingual data or cross-language translation. */
export function hasBilingualCapability(draft: Draft, cues: ReadonlyArray<SubtitleCue>): boolean {
  if (draft.subtitle_mode === 'bilingual') return true
  if (draft.language && draft.language !== 'source') return true
  const pkg = draft.packaging
  if (pkg && pkg.source_language !== 'other' && pkg.audience_language !== pkg.source_language) return true
  const allCues = pkg?.cues?.length ? pkg.cues : cues
  return allCues.some(cue => {
    const sec = cueSecondaryText(cue)
    return Boolean(sec && sec !== cue.text.trim())
  })
}
