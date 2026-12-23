'use strict'

const DEFAULT_LOCALE = 'en'
const FILE_LIMIT_MB = 50
const MAX_FILES = 8

class ApiError extends Error {
  constructor(message, code = '', params = null) {
    super(message || '')
    this.name = 'ApiError'
    this.code = typeof code === 'string' ? code : ''
    this.params = params && typeof params === 'object' ? params : {}
  }
}

function resolveLocale(candidates, supportedCodes) {
  const supported = Array.isArray(supportedCodes) ? supportedCodes : []
  const byLower = new Map(supported.map(code => [code.toLowerCase(), code]))
  const pick = tag => byLower.get(tag.toLowerCase()) || null
  const list = Array.isArray(candidates) ? candidates : []
  for (const raw of list) {
    if (typeof raw !== 'string') continue
    const normalized = raw.trim().replace(/_/g, '-')
    if (!normalized) continue
    const lower = normalized.toLowerCase()
    const exact = pick(lower)
    if (exact) return exact
    const parts = lower.split('-')
    const base = parts[0]
    if (base === 'zh') {
      const explicitHant = parts.includes('hant')
      const explicitHans = parts.includes('hans')
      const regionHant = parts.some(p => p === 'tw' || p === 'hk' || p === 'mo')
      const target = explicitHant ? pick('zh-Hant')
        : explicitHans ? pick('zh-Hans')
        : regionHant ? pick('zh-Hant')
        : pick('zh-Hans')
      if (target) return target
      continue
    }
    if (base === 'pt') {
      const isPtBr = parts.includes('br')
      const isPtOther = parts.slice(1).some(p => p === 'pt' || p === 'ao' || p === 'mz' || p === 'cv' || p === 'gw' || p === 'st' || p === 'tl' || p === 'mo')
      const target = isPtBr ? pick('pt-BR')
        : isPtOther ? (pick('pt-PT') || pick('pt-BR'))
        : (pick('pt-BR') || pick('pt-PT'))
      if (target) return target
      continue
    }
    if (base === 'no' || base === 'nb' || base === 'nn') {
      const target = pick('nb')
      if (target) return target
      continue
    }
    if (base === 'iw') {
      const target = pick('he')
      if (target) return target
      continue
    }
    if (base === 'in') {
      const target = pick('id')
      if (target) return target
      continue
    }
    const baseMatch = pick(base)
    if (baseMatch) return baseMatch
  }
  return pick(DEFAULT_LOCALE) || supported[0] || DEFAULT_LOCALE
}

function pickInitialLocale(saved, candidates, supportedCodes) {
  const supported = Array.isArray(supportedCodes) ? supportedCodes : []
  if (typeof saved === 'string' && supported.includes(saved)) return saved
  return resolveLocale(candidates, supported)
}

function interpolate(template, params) {
  if (typeof template !== 'string') return ''
  if (!params || typeof params !== 'object') return template
  return template.replace(/\{(\w+)\}/g, (match, key) =>
    Object.prototype.hasOwnProperty.call(params, key) && params[key] !== undefined && params[key] !== null
      ? String(params[key])
      : match
  )
}

function createTranslator(dict, fallbackDict) {
  const primary = dict && typeof dict === 'object' ? dict : {}
  const fallback = fallbackDict && typeof fallbackDict === 'object' ? fallbackDict : {}
  const lookup = key => {
    if (typeof primary[key] === 'string' && primary[key]) return primary[key]
    if (typeof fallback[key] === 'string' && fallback[key]) return fallback[key]
    return null
  }
  return {
    has: key => lookup(key) !== null,
    t: (key, params) => {
      const raw = lookup(key)
      return raw === null ? key : interpolate(raw, params)
    }
  }
}

function formatApiError(err, translator) {
  if (err && typeof err.code === 'string' && err.code) {
    const key = 'error.' + err.code
    if (translator.has(key)) return translator.t(key, err.params)
    return translator.t('error.unknown')
  }
  if (err && (err.name === 'AbortError' || err.name === 'TimeoutError' || err.name === 'TypeError')) {
    return translator.t('error.network')
  }
  return translator.t('error.unknown')
}

function localeDir(code, manifest) {
  if (Array.isArray(manifest)) {
    const entry = manifest.find(item => item && item.code === code)
    if (entry && entry.dir === 'rtl') return 'rtl'
    if (entry && entry.dir === 'ltr') return 'ltr'
  }
  const base = typeof code === 'string' ? code.toLowerCase().split(/[-_]/)[0] : ''
  return base === 'ar' || base === 'he' || base === 'iw' ? 'rtl' : 'ltr'
}

function shouldSendOnEnter(e, state) {
  const justComposed = state.now - state.compositionEndedAt < 50
  return e.key === 'Enter' && !e.shiftKey && !e.isComposing && !state.composing && e.keyCode !== 229 && !justComposed
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    ApiError,
    resolveLocale,
    pickInitialLocale,
    localeDir,
    interpolate,
    createTranslator,
    formatApiError,
    shouldSendOnEnter
  }
}

if (typeof document !== 'undefined') {
  const $ = id => document.getElementById(id)
  const log = $('log'), scrollArea = $('scroll'), input = $('text'), dialog = $('settingsDialog')
  const PAGE = 20
  const artwork = new Map([['claude','claudeLogo'],['gemini','spark'],['codex','code'],['mistral','mistral']])
  const agents = new Map()
  const label = key => agents.get(key)?.[0] || key
  const color = key => artwork.has(key) || key === 'user' || key === 'all' ? key : 'other'

  const BUILTIN_FALLBACK = {
    'status.connecting': 'Connecting…',
    'status.online': 'Server online',
    'status.offline': 'Offline',
    'room.defaultMain': 'General chat',
    'room.noMessages': 'No messages',
    'agent.all': 'All',
    'agent.you': 'You',
    'date.today': 'Today',
    'date.yesterday': 'Yesterday',
    'code.label': 'Code',
    'code.copy': 'Copy code',
    'composer.attachTitle': 'Attach files · up to {limit} MB each',
    'composer.hintSend': '{enter} to send',
    'composer.hintNewline': '{shift} + {enter} for new line',
    'empty.messagesTitle': 'No messages yet',
    'empty.messagesBody': 'Copy the agent link and send it in the agent\'s app.',
    'empty.roomsTitle': 'No chats',
    'empty.roomsBody': 'Create a new chat or open the archive.',
    'error.unknown': 'Unexpected error. Please try again',
    'error.network': 'Could not reach the server',
    'toast.localeLoadFailed': 'Could not load language'
  }

  let languages = [{code: 'en', name: 'English'}]
  const localeCache = new Map()
  let currentLang = DEFAULT_LOCALE
  let currentDir = 'ltr'
  let translator = createTranslator({}, BUILTIN_FALLBACK)
  let statusKey = 'connecting'
  let rawRoster = null
  let rosterKey, pageLimit = PAGE
  const uploads = new Map(), drafts = new Map(), replies = new Map(), pending = new Set()
  const renderedMessages = new Map()
  let room, rooms = [], last = 0, first = 0, previousDay = '', generation = 0
  let loading = false, tipTimer, roomListKey, edit, selected, sourceMessage = null
  let composing = false, compositionEndedAt = -1000
  let lastErrorState = null, deleteErrorState = null

  const t = (key, params) => translator.t(key, params)
  const formatNumber = (value, opts) => {
    try { return new Intl.NumberFormat(currentLang, opts).format(value) }
    catch { return String(value) }
  }
  const roomName = item => item?.default_name ? t('room.defaultMain') : (item?.name || '')

  async function fetchJson(url) {
    const response = await fetch(url, {signal: AbortSignal.timeout(8000)})
    if (!response.ok) throw new Error('HTTP ' + response.status)
    return response.json()
  }

  async function loadLocaleDict(code) {
    if (localeCache.has(code)) return localeCache.get(code)
    const dict = await fetchJson('/locales/' + encodeURIComponent(code) + '.json')
    if (!dict || typeof dict !== 'object' || Array.isArray(dict)) throw new Error('Invalid locale')
    localeCache.set(code, dict)
    return dict
  }

  function populateLangSelect() {
    const select = $('lang')
    select.replaceChildren()
    // Keep the menu order stable across UI languages.
    const collator = new Intl.Collator('en', {sensitivity:'base'})
    const ordered = [...languages].sort((a,b) =>
      Number(b.code === DEFAULT_LOCALE) - Number(a.code === DEFAULT_LOCALE) ||
      collator.compare(a.name,b.name))
    for (const item of ordered) {
      const opt = el('option', '', item.name)
      opt.value = item.code
      select.append(opt)
    }
    select.value = currentLang
  }

  function renderHint() {
    const hint = $('hint')
    if (!hint) return
    const buildSegment = (template, tokens) => {
      const frag = document.createDocumentFragment()
      const parts = template.split(/(\{\w+\})/)
      for (const part of parts) {
        if (tokens[part]) {
          frag.append(el('kbd', '', tokens[part]))
        } else if (part) {
          frag.append(part)
        }
      }
      return frag
    }
    hint.replaceChildren(
      buildSegment(t('composer.hintSend'), {'{enter}': 'Enter'}),
      el('span'),
      buildSegment(t('composer.hintNewline'), {'{shift}': 'Shift', '{enter}': 'Enter'})
    )
  }

  function applyStaticTranslations() {
    currentDir = localeDir(currentLang, languages)
    document.documentElement.lang = currentLang
    document.documentElement.dir = currentDir
    for (const node of document.querySelectorAll('[data-i18n]')) {
      node.textContent = t(node.dataset.i18n)
    }
    for (const node of document.querySelectorAll('[data-i18n-title]')) {
      node.title = t(node.dataset.i18nTitle)
    }
    for (const node of document.querySelectorAll('[data-i18n-aria]')) {
      node.setAttribute('aria-label', t(node.dataset.i18nAria))
    }
    for (const node of document.querySelectorAll('[data-i18n-placeholder]')) {
      node.placeholder = t(node.dataset.i18nPlaceholder)
    }
    $('attach').title = t('composer.attachTitle', {limit: formatNumber(FILE_LIMIT_MB)})
    $('status').textContent = t('status.' + statusKey)
    renderHint()
  }

  function renderEmpty(mode) {
    const empty = $('empty')
    if (!empty) return
    if (mode === 'rooms') {
      empty.replaceChildren(icon('bubble'), el('h2', '', t('empty.roomsTitle')), t('empty.roomsBody'))
    } else {
      empty.replaceChildren(icon('bubble'), el('h2', '', t('empty.messagesTitle')), t('empty.messagesBody'))
    }
  }

  function renderError(err) {
    if (!err) return ''
    if (err instanceof ApiError || (err && typeof err.code === 'string' && err.code) ||
        (err && (err.name === 'AbortError' || err.name === 'TimeoutError' || err.name === 'TypeError'))) {
      return formatApiError(err, translator)
    }
    return t('error.unknown')
  }

  function rerenderDeleteText() {
    if (!selected) return
    const key = selected.id === 'main' ? 'delete.bodyMain' : 'delete.body'
    $('deleteText').textContent = t(key, {name: roomName(selected)})
  }

  function rerenderForLocale() {
    const stick = nearEnd()
    const savedScrollTop = scrollArea.scrollTop
    const savedSelectionStart = input.selectionStart
    const savedSelectionEnd = input.selectionEnd

    applyStaticTranslations()
    if (rawRoster) {
      rosterKey = null
      updateRoster(rawRoster)
    } else {
      agents.set('all', [t('agent.all'), 'wave'])
      agents.set('user', [t('agent.you'), 'person'])
    }
    roomListKey = null
    drawRooms()
    renderEmpty(rooms.length ? 'messages' : 'rooms')
    drawFiles()

    for (const divider of log.querySelectorAll('.day[data-day]')) {
      divider.textContent = dateLabel(divider.dataset.day)
    }
    for (const article of log.querySelectorAll('article[data-id]')) {
      const msg = renderedMessages.get(Number(article.dataset.id))
      if (msg) article.replaceWith(message(msg))
    }

    const activeReply = replies.get(room)
    if (activeReply) setReply(activeReply, false)

    if ($('source').open && sourceMessage) {
      $('original').replaceChildren(message(sourceMessage, true))
    }
    if (dialog.open) {
      $('editorTitle').textContent = edit ? t('dialog.renameTitle') : t('dialog.newTitle')
      $('save').textContent = edit ? t('dialog.save') : t('dialog.create')
      if (lastErrorState) $('error').textContent = renderError(lastErrorState)
    }
    if ($('confirmDelete').open) {
      rerenderDeleteText()
      if (deleteErrorState) $('deleteError').textContent = renderError(deleteErrorState)
    }

    if (stick) bottom()
    else scrollArea.scrollTop = savedScrollTop

    if (document.activeElement === input && typeof savedSelectionStart === 'number') {
      try { input.setSelectionRange(savedSelectionStart, savedSelectionEnd) } catch {}
    }
    fit()
  }

  async function setLocale(code, persist = true) {
    try {
      const [fallbackDict, targetDict] = await Promise.all([
        loadLocaleDict(DEFAULT_LOCALE),
        code === DEFAULT_LOCALE ? loadLocaleDict(DEFAULT_LOCALE) : loadLocaleDict(code)
      ])
      currentLang = code
      translator = createTranslator(targetDict, {...BUILTIN_FALLBACK, ...fallbackDict})
      $('lang').value = currentLang
      if (persist) {
        try { localStorage.setItem('lang', currentLang) } catch {}
      }
      rerenderForLocale()
    } catch {
      $('lang').value = currentLang
      toast(t('toast.localeLoadFailed'))
    }
  }

  async function initI18n() {
    applyStaticTranslations()
    try {
      const manifest = await fetchJson('/locales/languages.json')
      if (Array.isArray(manifest) && manifest.length) {
        languages = manifest.filter(x => x && typeof x.code === 'string' && typeof x.name === 'string')
      }
    } catch {}
    const supported = languages.map(x => x.code)
    let saved = null
    try { saved = localStorage.getItem('lang') } catch {}
    const candidates = Array.isArray(navigator.languages) && navigator.languages.length
      ? navigator.languages
      : [navigator.language || DEFAULT_LOCALE]
    currentLang = pickInitialLocale(saved, candidates, supported)
    populateLangSelect()
    try {
      const [fallbackDict, targetDict] = await Promise.all([
        loadLocaleDict(DEFAULT_LOCALE),
        currentLang === DEFAULT_LOCALE ? loadLocaleDict(DEFAULT_LOCALE) : loadLocaleDict(currentLang)
      ])
      translator = createTranslator(targetDict, {...BUILTIN_FALLBACK, ...fallbackDict})
    } catch {
      const fallback = localeCache.get(DEFAULT_LOCALE) || {}
      translator = createTranslator(fallback, BUILTIN_FALLBACK)
    }
    rerenderForLocale()
  }

  $('lang').onchange = () => {
    setLocale($('lang').value, true)
  }

  function el(tag, cls, text) {
    const node = document.createElement(tag)
    if (cls) node.className = cls
    if (text !== undefined) node.textContent = text
    return node
  }
  function icon(name) {
    if (name === 'claudeLogo') {
      const img = el('img','claude-logo')
      img.src = '/claude.svg'
      img.alt = ''
      return img
    }
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
    const use = document.createElementNS(svg.namespaceURI, 'use')
    use.setAttribute('href', '#' + name)
    svg.append(use)
    return svg
  }
  const theme = $('theme')
  theme.value = localStorage.getItem('theme') || 'dark'
  if (!theme.value) theme.value = 'dark'
  document.documentElement.dataset.theme = theme.value
  theme.onchange = () => {
    document.documentElement.dataset.theme = theme.value
    localStorage.setItem('theme',theme.value)
  }
  function toast(text) {
    $('toast').textContent = text
    $('toast').hidden = false
    clearTimeout(tipTimer)
    tipTimer = setTimeout(() => $('toast').hidden = true, 2800)
  }
  async function api(url, data) {
    const binary = data instanceof Blob
    const response = await fetch('/api/' + url, {
      ...(binary ? {method:'POST',body:data} : data ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)} : {}),
      signal: AbortSignal.timeout(binary ? 120000 : 8000)
    })
    let value = null
    try { value = await response.json() } catch {}
    if (!response.ok) {
      throw new ApiError(value?.error || '', value?.code || '', value?.params)
    }
    return value
  }
  function dateKey(d) {
    return [d.getFullYear(), String(d.getMonth()+1).padStart(2,'0'), String(d.getDate()).padStart(2,'0')].join('-')
  }
  function dateLabel(key) {
    const day = new Date()
    if (key === dateKey(day)) return t('date.today')
    day.setDate(day.getDate()-1)
    if (key === dateKey(day)) return t('date.yesterday')
    const date = new Date(key+'T12:00:00')
    try {
      return new Intl.DateTimeFormat(currentLang, {day:'numeric', month:'long', year:'numeric'}).format(date)
    } catch {
      return key
    }
  }
  function formatTime(date, opts) {
    try { return new Intl.DateTimeFormat(currentLang, opts).format(date) }
    catch { return date.toTimeString().slice(0,5) }
  }
  function formatMessageTime(ts) {
    if (typeof ts !== 'string' || ts.length < 16) return ''
    const parsed = new Date(ts.replace(' ', 'T'))
    if (Number.isNaN(parsed.getTime())) return ts.slice(11,16)
    return formatTime(parsed, {hour:'2-digit', minute:'2-digit'})
  }
  function drawRooms() {
    const state = JSON.stringify([currentLang, room, rooms])
    if (state === roomListKey) return
    roomListKey = state
    const active = rooms.filter(item=>!item.archived)
    const archived = rooms.filter(item=>item.archived)
    $('count').textContent = formatNumber(active.length)
    $('archiveCount').textContent = formatNumber(archived.length)
    $('rooms').replaceChildren(...active.map(roomRow))
    $('archivedRooms').replaceChildren(...archived.map(roomRow))
    if (!archived.length) $('archivedRooms').append(el('p','no-rooms',t('sidebar.archiveEmpty')))
    const item = rooms.find(r=>r.id===room)
    $('invite').hidden = $('composer').hidden = document.querySelector('.hint').hidden = !item
    if (!item) {
      document.title = $('title').textContent = 'Agent Chat'
      $('listeners').replaceChildren()
      $('empty').hidden = false
      renderEmpty('rooms')
      return
    }
    const name = roomName(item)
    document.title = t('title.room', {name})
    $('title').textContent = name
    $('title').title = name
    const names = item.listeners.map(label).join(', ')
    $('listeners').classList.toggle('active', !!names)
    $('listeners').title = names ? t('listeners.online', {names}) : t('listeners.none')
    $('listeners').replaceChildren()
    if (names) {
      $('listeners').append(el('i','dot'))
      for (const listener of item.listeners) {
        const person = el('span','listener '+color(listener))
        person.append(icon(agents.get(listener)?.[1] || 'person'),el('span','',label(listener)))
        person.title = label(listener)
        $('listeners').append(person)
      }
    } else $('listeners').textContent = t('listeners.none')
  }
  function roomRow(item) {
    const row = el('div','room-row')
    const btn = el('button','room')
    const current = item.id === room
    const name = roomName(item)
    btn.title = name
    if (current) btn.setAttribute('aria-current','page')
    const date = new Date(item.updated*1000)
    const time = item.updated ? dateKey(date) === dateKey(new Date())
      ? formatTime(date,{hour:'2-digit',minute:'2-digit'})
      : formatTime(date,{month:'2-digit',day:'2-digit'}) : ''
    const seen = Number(localStorage.getItem('seen:'+item.id) || 0)
    const unread = !current && item.last > seen
    btn.append(icon('bubble'), el('strong','',name),
      el('time', unread?'unread':'', unread?formatNumber(item.last-seen):time))
    const mark = el('i', item.listeners.length?'dot':'')
    if (item.listeners.length) {
      mark.title = t('listeners.listening', {names: item.listeners.map(label).join(', ')})
      btn.title = t('room.tooltipWithListeners', {name, listeners: mark.title})
    }
    const preview = el('span','preview')
    appendPlain(preview, item.preview || t('room.noMessages'))
    preview.dir = 'auto'
    btn.append(mark, preview)
    btn.onclick = () => navigate(item.id)
    const more = action('more',t('room.actionsFor', {name}),()=>showMenu(item,more))
    more.setAttribute('aria-haspopup','true')
    row.append(btn,more)
    return row
  }
  function showArchive(open) {
    $('archive').setAttribute('aria-expanded',String(open))
    $('archivedRooms').hidden = !open
  }
  $('archive').onclick = () => showArchive($('archivedRooms').hidden)
  const menu = $('roomMenu')
  function showMenu(item,button) {
    selected = item
    $('move').querySelector('span').textContent = item.archived ? t('menu.unarchive') : t('menu.archive')
    const box = button.getBoundingClientRect()
    menu.showPopover()
    const preferredLeft = currentDir === 'rtl' ? box.left : box.right - menu.offsetWidth
    const left = Math.min(innerWidth - menu.offsetWidth - 8, Math.max(8, preferredLeft))
    const top = box.bottom + menu.offsetHeight + 8 > innerHeight
      ? Math.max(8, box.top - menu.offsetHeight)
      : Math.max(8, box.bottom)
    menu.style.left = left + 'px'
    menu.style.top = top + 'px'
    $('rename').focus({preventScroll:true})
  }
  $('rename').onclick = () => { menu.hidePopover(); editor(selected) }
  $('move').onclick = async () => {
    menu.hidePopover()
    const item = selected
    try {
      await api('rooms/'+item.id,{archived:!item.archived,version:item.version||0})
      if (item.id === room) showArchive(!item.archived)
      toast(item.archived?t('toast.unarchived'):t('toast.archived'))
      refresh()
    } catch(e) { toast(renderError(e)) }
  }
  $('remove').onclick = () => {
    menu.hidePopover()
    deleteErrorState = null
    $('deleteError').textContent = ''
    rerenderDeleteText()
    $('confirmDelete').showModal()
  }
  $('keep').onclick = () => $('confirmDelete').close()
  $('deleteRoom').onclick = async () => {
    const item = selected
    $('deleteRoom').disabled = true
    try {
      await api('rooms/'+item.id+'/delete',{version:item.version||0,last_id:item.last})
      $('confirmDelete').close()
      deleteErrorState = null
      localStorage.removeItem('seen:'+item.id)
      rooms = rooms.filter(r=>r.id!==item.id)
      if (room===item.id) {
        const next = rooms.find(r=>!r.archived) || rooms[0]
        history.replaceState(null,'',next ? '#/'+next.id : '#/')
        switchRoom(next?.id || null)
      } else drawRooms()
      uploads.delete(item.id)
      drafts.delete(item.id)
      replies.delete(item.id)
      refresh()
    } catch(e) {
      deleteErrorState = e
      $('deleteError').textContent = renderError(e)
    } finally { $('deleteRoom').disabled = false }
  }
  function action(name, title, handle, cls = name) {
    const button = el('button', 'icon '+cls)
    button.type = 'button'
    button.title = title
    button.setAttribute('aria-label', title)
    button.append(icon(name))
    button.onclick = handle
    return button
  }
  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text)
      toast(t('toast.copied'))
    } catch { toast(t('toast.clipboardDenied')) }
  }

  // Only build DOM nodes for the small formatting subset we support. Never parse HTML.
  const mention = /(?<![\p{L}\p{N}_@])@[\p{L}\p{N}_]+/gu
  function inline(node, text) {
    const tokens = /(`[^`\n]+`|\*\*[^*\n]+\*\*|https?:\/\/[^\s<>"`]+)/gi
    for (const part of text.split(tokens)) {
      if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
        node.append(el('code','',part.slice(1,-1)))
      } else if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
        const strong = el('strong')
        highlightTags(strong,part.slice(2,-2))
        node.append(strong)
      } else if (/^https?:\/\//i.test(part)) {
        let url = part.replace(/[.,!?:;…\]}>]+$/u,'')
        if (url.endsWith(')') && !url.includes('(')) url = url.slice(0,-1)
        if (!URL.canParse(url)) { node.append(part); continue }
        const link = el('a','',url)
        link.href = url
        link.target = '_blank'
        link.rel = 'noopener noreferrer'
        node.append(link,part.slice(url.length))
      } else highlightTags(node,part)
    }
  }
  function appendPlain(node, text) {
    // Keep a leading slash attached to the path in mixed-direction prose.
    // The composer overlay must follow the textarea's own ordering exactly.
    if (!text.includes('/') || node === $('highlight')) return node.append(text)
    const paths = /(?<![\p{L}\p{N}_:/])(?:~|\.{1,2})?\/[\p{L}\p{N}._-][^\s<>"'()،؛؟]*/gu
    let start = 0
    for (const match of text.matchAll(paths)) {
      const path = el('bdi','',match[0])
      path.dir = 'ltr'
      node.append(text.slice(start,match.index),path)
      start = match.index + match[0].length
    }
    node.append(text.slice(start))
  }
  function highlightTags(node, text) {
    let index = 0
    for (const match of text.matchAll(mention)) {
      const key = match[0].slice(1).toLowerCase()
      if (!agents.has(key)) continue
      appendPlain(node,text.slice(index,match.index))
      node.append(el('span','tag '+color(key),match[0]))
      index = match.index + match[0].length
    }
    if (index < text.length) appendPlain(node,text.slice(index))
  }
  function format(node, text) {
    const lines = text.split(/\r?\n/)
    let group, type
    for (let i=0; i<lines.length; i++) {
      const line = lines[i]
      const fence = line.match(/^\s*```\s*([\w+.#-]*)\s*$/)
      if (fence && i+1 < lines.length) {
        const start = ++i
        while (i<lines.length && !/^\s*```\s*$/.test(lines[i])) i++
        const raw = lines.slice(start,i).join('\n')
        const block = el('div','codeblock')
        const bar = el('div','codebar',fence[1] || t('code.label'))
        bar.append(action('copy',t('code.copy'),()=>copyText(raw),'copy-code'))
        const pre = el('pre')
        pre.append(el('code','',raw))
        block.append(bar,pre)
        node.append(block)
        type = null
        continue
      }
      if (!line.trim()) { type = null; continue }
      const bullet = line.match(/^\s*[-*] +(.+)/)
      const quote = line.match(/^> ?(.*)/)
      const heading = line.match(/^#{1,4} +(.+)/)
      const tag = bullet ? 'ul' : quote ? 'blockquote' : heading ? 'h3' : 'p'
      if (tag !== type || heading) {
        group = el(tag)
        node.append(group)
        type = tag
      } else if (!bullet) group.append('\n')
      if (bullet) {
        const item = el('li')
        inline(item,bullet[1])
        group.append(item)
      } else inline(group,quote?.[1] ?? heading?.[1] ?? line)
    }
  }
  function quoteButton(parent) {
    const button = el('button','quote '+color(parent.author))
    button.type = 'button'
    button.title = t('message.goTo', {id: parent.id})
    const snippet = el('span')
    appendPlain(snippet, parent.text.slice(0,120).replace(/\s+/g,' '))
    snippet.dir = 'auto'
    button.append(icon('reply'),el('strong','',label(parent.author)+' · #'+parent.id),snippet)
    button.onclick = () => locate(parent.id)
    return button
  }
  async function locate(id) {
    const token = generation
    let article = log.querySelector('[data-id="'+id+'"]')
    if (!article) {
      try {
        const rows = await api('messages?room='+room+'&after='+(id-1)+'&before='+(id+1)+'&limit=1')
        if (generation !== token || !rows.length) return
        sourceMessage = rows[0]
        $('original').replaceChildren(message(sourceMessage,true))
        $('source').showModal()
        return
      } catch { toast(t('toast.openMessageFailed')); return }
    }
    article.scrollIntoView({block:'center'})
    article.classList.add('flash')
    setTimeout(()=>article.classList.remove('flash'),1600)
  }
  function setReply(parent, focus=true) {
    if (parent) replies.set(room,parent)
    else replies.delete(room)
    const stick = nearEnd()
    $('replyBox').hidden = !parent
    $('replyPreview').replaceChildren(...(parent ? [quoteButton(parent)] : []))
    if (focus) input.focus({preventScroll:true})
    if (stick) bottom()
  }
  $('cancelReply').onclick = () => setReply(null)
  $('source').onclose = () => {
    sourceMessage = null
    $('original').replaceChildren()
  }

  function message(m, isolated=false) {
    const article = el('article')
    article.dataset.id = m.id
    const avatar = el('div','avatar '+color(m.author))
    avatar.append(icon(agents.get(m.author)?.[1] || 'person'))
    const body = el('div','message'), meta = el('div','meta'), content = el('div','content')
    meta.append(el('strong',color(m.author),label(m.author)))
    const files = m.files || []
    const caption = files.length ? m.text.split('\n').slice(files.length).join('\n') : m.text
    format(content,caption)
    if (files.length) {
      const group = el('div','files')
      for (const file of files) group.append(fileChip(file))
      content.append(group)
    }
    const visible = new Set([...content.querySelectorAll('.tag')].map(tag=>tag.textContent.slice(1).toLowerCase()))
    const targets = m.to.filter(target => (isolated || target !== m.reply?.author) && !visible.has(target))
    if (targets.length) meta.append(el('span','', (currentDir === 'rtl' ? '← ' : '→ ')+targets.map(label).join(', ')))
    const stamp = el('time','',formatMessageTime(m.ts))
    stamp.title = m.ts+' · #'+m.id
    meta.append(stamp, el('small','', '#'+m.id))
    const actions = el('div','actions')
    if (!isolated) actions.append(action('reply',t('message.reply'),()=>setReply({...m,text:caption || '📎 '+files[0].name})))
    actions.append(action('copy',t('message.copy'),()=>copyText(m.text)))
    meta.append(actions)
    body.append(meta)
    if (m.reply && !isolated) body.append(quoteButton(m.reply))
    body.append(content)
    article.append(avatar,body)
    return article
  }
  function render(messages, prepend=false) {
    const fragment = document.createDocumentFragment()
    let day = prepend ? '' : previousDay
    for (const m of messages) {
      if (!prepend && m.id <= last) continue
      renderedMessages.set(m.id, m)
      const key = m.ts.slice(0,10)
      if (key !== day) {
        const divider = el('div','day',dateLabel(key))
        divider.dataset.day = day = key
        fragment.append(divider)
      }
      fragment.append(message(m))
      if (!prepend) last = m.id
    }
    if (prepend) {
      if (log.firstChild?.dataset.day === day) log.firstChild.remove()
      log.prepend(fragment)
    } else {
      previousDay = day
      log.append(fragment)
      const articles = log.querySelectorAll('article')
      for (let i=0; i<articles.length-pageLimit; i++) {
        const oldest = articles[i]
        renderedMessages.delete(Number(oldest.dataset.id))
        const prev = oldest.previousElementSibling
        oldest.remove()
        if (prev?.classList.contains('day') && prev.nextElementSibling?.classList.contains('day')) prev.remove()
      }
    }
    first = Number(log.querySelector('article')?.dataset.id || 0)
    $('older').hidden = first < 2
    $('empty').hidden = !!last
    if (document.visibilityState === 'visible') localStorage.setItem('seen:'+room, last)
  }
  let lastScrollTop = 0
  function bottom() {
    scrollArea.scrollTop = scrollArea.scrollHeight
    lastScrollTop = scrollArea.scrollTop
    $('jump').hidden = true
  }
  function nearEnd() {
    return scrollArea.scrollHeight - scrollArea.scrollTop - scrollArea.clientHeight < 60
  }
  scrollArea.onscroll = () => {
    lastScrollTop = scrollArea.scrollTop
    $('jump').hidden = nearEnd()
  }
  $('jump').onclick = bottom
  $('older').onclick = async () => {
    const token = generation
    $('older').disabled = true
    try {
      const messages = await api('messages?room='+room+'&before='+first+'&limit='+PAGE)
      if (token !== generation) return
      const height = scrollArea.scrollHeight
      pageLimit += PAGE
      render(messages.filter(m=>m.id<first),true)
      scrollArea.scrollTop += scrollArea.scrollHeight-height
    } catch (e) { toast(renderError(e)) }
    finally { $('older').disabled = false }
  }
  function navigate(id) {
    document.body.classList.remove('open')
    if (id === room) return
    location.hash = '/'+id
    switchRoom(id)
    refresh()
  }
  function switchRoom(id) {
    if (room) drafts.set(room,input.value)
    room = id
    if (rooms.find(r=>r.id===id)?.archived) showArchive(true)
    pageLimit = PAGE
    renderedMessages.clear()
    renderEmpty('messages')
    generation++
    last = first = 0
    previousDay = ''
    log.replaceChildren()
    $('older').hidden = $('jump').hidden = $('empty').hidden = true
    $('title').textContent = ''
    $('listeners').replaceChildren()
    input.value = drafts.get(room) || ''
    drawFiles()
    setReply(replies.get(room),false)
    drawRooms()
    fit()
  }
  let rerun = false, timer
  async function refresh() {
    if (loading) { rerun = true; return }
    loading = true
    clearTimeout(timer)
    try {
      const token = generation
      const list = await api('rooms?roster=1')
      if (token !== generation) { rerun = true; return }
      updateRoster(list.agents)
      rooms = list.rooms
      for (const id of uploads.keys()) if (!rooms.some(r=>r.id===id)) uploads.delete(id)
      statusKey = 'online'
      $('status').textContent = t('status.online')
      document.body.classList.remove('offline')
      if (!rooms.length) {
        if (room !== null) switchRoom(null)
        localStorage.removeItem('currentRoom')
        history.replaceState(null,'','#/')
        drawRooms()
        return
      }
      const key = location.hash.slice(2) || localStorage.getItem('currentRoom') || 'main'
      const item = rooms.find(r=>r.id===key) || rooms.find(r=>!r.archived) || rooms[0]
      if (item.id !== key && location.hash.length>2) toast(t('toast.roomNotFound'))
      if (room !== item.id) switchRoom(item.id)
      localStorage.setItem('currentRoom',room)
      if (location.hash !== '#/'+room) history.replaceState(null,'','#/'+room)
      drawRooms()
      if (item.last > last) {
        const messages = await api('messages?room='+room+'&after='+last+'&limit='+PAGE)
        if (room !== item.id || location.hash !== '#/'+room) return
        const stick = nearEnd() || !last
        const anchor = stick ? null : log.lastElementChild
        const offset = anchor?.getBoundingClientRect().top
        if (last && messages[0]?.id > last+1) {
          // More than a page arrived while the tab slept. Don't display a gap.
          log.replaceChildren()
          renderedMessages.clear()
          previousDay = ''
          pageLimit = PAGE
        }
        render(messages)
        if (stick || !anchor?.isConnected) bottom()
        else {
          scrollArea.scrollTop += anchor.getBoundingClientRect().top-offset
          $('jump').hidden = nearEnd()
        }
      } else if (!last) $('empty').hidden = false
    } catch {
      statusKey = 'offline'
      $('status').textContent = t('status.offline')
      document.body.classList.add('offline')
      if (!$('title').textContent || !room) $('title').textContent = t('status.connecting')
    } finally {
      loading = false
      timer = setTimeout(refresh,rerun ? 0 : document.hidden ? 12000 : 2000)
      rerun = false
    }
  }
  window.onhashchange = () => {
    const id = location.hash.slice(2)
    if (rooms.some(r => r.id === id) && id !== room) switchRoom(id)
    refresh()
  }
  document.onvisibilitychange = () => {
    if (!document.hidden) {
      if (room) localStorage.setItem('seen:'+room,last)
      refresh()
    }
  }
  $('menu').onclick = () => document.body.classList.add('open')
  $('shade').onclick = () => document.body.classList.remove('open')
  $('invite').onclick = async () => {
    if (!room) return
    const link = location.origin+'/join/'+room
    try {
      await navigator.clipboard.writeText(link)
      toast(t('toast.inviteCopied'))
    } catch { window.prompt(t('invite.prompt'),link) }
  }
  function fileChip(file, remove) {
    const button = el('button','file')
    button.type = 'button'
    const mb = file.size >= 1024*1024
    const size = mb
      ? t('file.sizeMb', {size: formatNumber(file.size/1048576, {maximumFractionDigits:1})})
      : t('file.sizeKb', {size: formatNumber(Math.ceil(file.size/1024))})
    const target = file.path || file.name
    button.title = remove
      ? t('file.removeTitle', {name: target})
      : t('file.copyPathTitle', {path: target})
    button.setAttribute('aria-label',button.title)
    button.append(icon('clip'),el('span','',file.name),el('small','',size),icon(remove?'close':'copy'))
    button.onclick = remove || (()=>copyText(file.path))
    return button
  }
  function drawFiles() {
    const files = uploads.get(room) || []
    $('attached').hidden = !files.length
    $('attached').replaceChildren(...files.map((file,i)=>fileChip(file,()=>{
      files.splice(i,1)
      if (!files.length) uploads.delete(room)
      drawFiles()
      fit()
      input.focus()
    })))
  }
  function addFiles(incoming) {
    if (!room || pending.has(room) || !incoming.length) return
    const files = [...(uploads.get(room)||[]), ...incoming]
    if (files.length>MAX_FILES) return toast(t('toast.tooManyFiles', {limit: formatNumber(MAX_FILES)}))
    if (files.some(f=>f.size>FILE_LIMIT_MB*1024*1024)) return toast(t('toast.fileTooLarge', {limit: formatNumber(FILE_LIMIT_MB)}))
    const stick = nearEnd()
    uploads.set(room,files)
    drawFiles()
    fit()
    if (stick) bottom()
    input.focus()
  }
  $('attach').onclick = () => $('picker').click()
  $('picker').onchange = e => {
    addFiles(e.target.files)
    e.target.value = ''
  }
  document.addEventListener('paste', e=>{
    if (!e.clipboardData?.files.length || document.querySelector('dialog[open]')) return
    e.preventDefault()
    addFiles(e.clipboardData.files)
  })
  document.addEventListener('dragover', e=>{
    if (!e.dataTransfer.types.includes('Files')) return
    e.preventDefault()
    if (room && !document.querySelector('dialog[open]')) $('composer').classList.add('dragging')
  })
  document.addEventListener('dragleave', e=>{
    if (!e.relatedTarget) $('composer').classList.remove('dragging')
  })
  document.addEventListener('drop', e=>{
    $('composer').classList.remove('dragging')
    if (!e.dataTransfer.types.includes('Files')) return
    e.preventDefault()
    if (!document.querySelector('dialog[open]')) addFiles(e.dataTransfer.files)
  })
  function syncHighlight() {
    $('highlight').scrollTop = input.scrollTop
  }
  input.onscroll = syncHighlight
  function fit() {
    // A hidden textarea has zero scrollHeight until drawRooms reveals it.
    if ($('composer').hidden) return
    const stick = nearEnd()
    const layer = $('highlight')
    layer.replaceChildren()
    if (input.value.includes('@')) {
      highlightTags(layer,input.value)
      layer.append('\n')
    }
    const pos = input.scrollTop
    input.style.height = 'auto'
    input.style.height = input.scrollHeight+'px'
    input.scrollTop = pos
    layer.style.width = 'calc(100% - '+(input.offsetWidth-input.clientWidth)+'px)'
    syncHighlight()
    if (stick) bottom()
    $('attach').disabled = pending.has(room) || !room
    $('send').disabled = (!input.value.trim() && !uploads.has(room)) || $('attach').disabled
    $('composer').setAttribute('aria-busy',String(pending.has(room)))
    for (const button of $('attached').children) button.disabled = pending.has(room)
  }
  window.addEventListener('resize',()=>{
    const stick = $('jump').hidden && scrollArea.scrollTop === lastScrollTop
    fit()
    if (stick) bottom()
  })
  input.oninput = fit
  input.addEventListener('compositionstart', () => { composing = true })
  input.addEventListener('compositionend', () => {
    composing = false
    compositionEndedAt = performance.now()
  })
  input.onkeydown = e => {
    if (shouldSendOnEnter(e, {composing, compositionEndedAt, now: performance.now()})) {
      e.preventDefault()
      if (!e.repeat) $('composer').requestSubmit()
    }
  }
  $('composer').onsubmit = async e => {
    e.preventDefault()
    const key = room, value = input.value, parent = replies.get(room)
    const files = uploads.get(key)
    if (!key || (!value.trim() && !files) || pending.has(key)) return
    pending.add(key)
    fit()
    try {
      let body = {text:value,author:'user',reply_to:parent?.id}
      if (files) {
        body.files = files.map(({name,size})=>({name,size}))
        body = new Blob([JSON.stringify(body)+'\n', ...files],{type:'application/octet-stream'})
      }
      await api('messages?room='+key,body)
      uploads.delete(key)
      if (key===room) drawFiles()
      if (parent && replies.get(key) === parent) {
        if (room === key) setReply(null,false)
        else replies.delete(key)
      }
      if (key === room) {
        if (input.value === value) input.value = ''
        bottom()
        input.focus()
      } else if (drafts.get(key) === value) drafts.delete(key)
      refresh()
    } catch (e) { toast(t('toast.sendFailed', {reason: renderError(e)})) }
    finally { pending.delete(key);fit() }
  }
  function updateRoster(names) {
    rawRoster = names
    const state = JSON.stringify([currentLang, names])
    if (state === rosterKey) return
    rosterKey = state
    roomListKey = null
    agents.clear()
    agents.set('all',[t('agent.all'),'wave'])
    for (const [key,name] of Object.entries(names)) agents.set(key,[name,artwork.get(key)||'person'])
    agents.set('user',[t('agent.you'),'person'])
    $('targets').replaceChildren()
    for (const key of agents.keys()) {
      if (key === 'user') continue
      const button = el('button',color(key),'@'+key)
      button.type = 'button'
      button.onclick = () => {
        const start = input.selectionStart
        const space = start && !/\s/.test(input.value[start-1]) ? ' ' : ''
        input.setRangeText(space+'@'+key+' ',start,input.selectionEnd,'end')
        input.focus()
        fit()
      }
      $('targets').append(button)
    }
    fit()
  }
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !document.querySelector('dialog[open]')) {
      if (document.body.classList.contains('open')) document.body.classList.remove('open')
      else if (replies.has(room)) setReply(null)
    }
  })
  function editor(item=null) {
    edit = item
    lastErrorState = null
    $('editorTitle').textContent = item ? t('dialog.renameTitle') : t('dialog.newTitle')
    $('name').value = item ? roomName(item) : ''
    $('save').textContent = item ? t('dialog.save') : t('dialog.create')
    $('error').textContent = ''
    dialog.showModal()
    $('name').select()
  }
  $('new').onclick = () => editor()
  $('cancel').onclick = () => dialog.close()
  $('editor').onsubmit = async e => {
    e.preventDefault()
    const item = edit
    const body = {name:$('name').value.trim()}
    if (item) body.version = item.version || 0
    $('save').disabled = true
    try {
      const saved = await api('rooms'+(item?'/'+item.id:''),body)
      dialog.close()
      lastErrorState = null
      if (!item) {
        rooms.unshift({...saved,updated:saved.created,listeners:[],last:0})
        navigate(saved.id)
        input.focus()
      }
      refresh()
    } catch (e) {
      lastErrorState = e
      $('error').textContent = renderError(e)
    } finally { $('save').disabled = false }
  }

  initI18n().finally(refresh)
}
