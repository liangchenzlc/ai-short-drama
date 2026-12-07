import {
  $,
  el,
  empty,
  shortTime,
  day,
  button,
  badge,
  group,
  labels,
  title,
  statuses,
  inspect,
} from './detail.js'

const paths = '/api/conversations',
  requests = new Map()
let sessions = [],
  more = false,
  conv = null,
  run = null,
  rid = '',
  mode = 'trace',
  filter = 'all',
  selected = null,
  query = '',
  debounce
const convPath = () => `${paths}/${conv.id}`
const runPath = () => `${convPath()}/runs/${rid}`
function cancel(...slots) {
  for (const key of slots) {
    requests.get(key)?.abort()
    requests.delete(key)
  }
}
async function load(slot, path, ok, fail) {
  cancel(slot)
  const ctl = new AbortController()
  requests.set(slot, ctl)
  try {
    const res = await fetch(path, { signal: ctl.signal })
    if (!res.ok)
      throw Error(
        res.status === 404
          ? '记录已不存在，可刷新会话。'
          : `读取失败（HTTP ${res.status}），请检查数据库后刷新。`,
      )
    const value = await res.json()
    if (!ctl.signal.aborted) ok(value)
  } catch (e) {
    if (!ctl.signal.aborted) fail(e.message)
  }
}
const mark = (node, on) => node.setAttribute('aria-current', String(on))
function drawSessions() {
  const list = $('sessions')
  list.replaceChildren()
  for (const s of sessions) {
    const b = button(
      '',
      () => {
        $('sidebar').classList.remove('isOpen')
        openConversation(s)
      },
      'session',
    )
    mark(b, s.id === conv?.id)
    b.title = `${s.title} · ${s.id}`
    const desc = el('div', 'rowMeta')
    desc.append(
      el('span', 'stamp', `#${s.id.slice(-8)}`),
      el('span', 'stamp', day(s.updated_at) + ' ' + shortTime(s.updated_at).slice(0, 5)),
    )
    b.append(el('strong', '', s.title || '未命名会话'), desc)
    list.append(b)
  }
  if (more) list.append(button('加载更多会话', () => listSessions(true), 'more'))
  if (!sessions.length) list.append(empty(query ? '没有匹配的会话。' : '数据库中还没有会话。'))
}
function listSessions(append = false, keep = null) {
  const params = new URLSearchParams({ q: query, offset: append ? sessions.length : 0 })
  return load(
    'list',
    `${paths}?${params}`,
    (data) => {
      sessions = append ? [...sessions, ...data.items] : data.items
      more = data.more
      drawSessions()
      if (!append && sessions.length)
        openConversation(sessions.find((s) => s.id === keep?.cid) || sessions[0], keep)
      if (!append && !sessions.length) {
        reset()
        $('title').textContent = query ? '没有匹配的会话' : '暂无会话'
        $('contextMeta').replaceChildren()
        $('steps').replaceChildren(empty('没有可显示的记录。'))
      }
    },
    (msg) => {
      $('sessions').replaceChildren(empty(msg, true))
    },
  )
}
function reset() {
  cancel('conversation', 'run', 'detail')
  conv = null
  run = null
  rid = ''
  selected = null
  $('runs').replaceChildren()
  $('runs').hidden = true
  $('filters').replaceChildren()
  $('steps').replaceChildren()
  $('count').textContent = ''
  clearDetail()
}
function clearDetail(text = '选择左侧记录查看详情。') {
  $('detailKind').textContent = ''
  $('detail').replaceChildren(empty(text))
}
function updateNav() {
  $('traceTab').setAttribute('aria-pressed', String(mode === 'trace'))
  $('chatTab').setAttribute('aria-pressed', String(mode === 'chat'))
  $('runs').hidden = mode === 'chat' || !conv?.runs?.length
  $('listTitle').textContent = mode === 'trace' ? '时间线' : '消息列表'
}
function openConversation(s, keep) {
  reset()
  conv = s
  filter = keep?.filter || 'all'
  mode = keep?.mode || 'trace'
  drawSessions()
  updateNav()
  $('title').textContent = s.title || '未命名会话'
  $('title').title = s.title
  $('contextMeta').replaceChildren()
  $('steps').replaceChildren(empty('读取会话…'))
  load(
    'conversation',
    convPath(),
    (data) => {
      conv = data
      const meta = $('contextMeta')
      meta.replaceChildren()
      for (const val of [
        `ID ${data.id}`,
        `${data.runs.length} 次运行`,
        `${data.messages.length} 条会话消息`,
      ])
        meta.append(el('span', '', val))
      const select = $('runs')
      for (const [idx, r] of data.runs.entries()) {
        const opt = el(
          'option',
          '',
          `运行 ${data.runs.length - idx} · ${day(r.created_at)} ${shortTime(r.created_at)} · ${statuses[r.status] || r.status}${r.trigger ? ' · ' + r.trigger : ''}`,
        )
        opt.value = r.id
        select.append(opt)
      }
      rid = (data.runs.find((r) => r.id === keep?.rid) || data.runs[0])?.id || ''
      select.value = rid
      if (!rid && data.messages.length) mode = 'chat'
      openMode(keep?.item)
    },
    (msg) => {
      $('steps').replaceChildren(empty(msg, true))
    },
  )
}
function drawRunMeta() {
  const box = $('contextMeta')
  box.querySelectorAll('.runMeta').forEach((n) => n.remove())
  if (!run) return
  if (run.model) box.append(el('span', 'runMeta', `模型 ${run.model}`))
  if (run.error)
    box.append(
      el('span', 'runMeta err', `运行错误：${run.error.code || run.error.message || '有错误记录'}`),
    )
}
function openMode(prefer) {
  cancel('run', 'detail')
  updateNav()
  run = null
  drawRunMeta()
  selected = null
  clearDetail()
  $('filters').replaceChildren()
  $('count').textContent = ''
  if (!conv?.runs) return
  if (mode === 'chat') {
    draw(prefer)
    return
  }
  if (!rid) {
    $('steps').replaceChildren(empty('这个会话没有运行记录。'))
    return
  }
  $('steps').replaceChildren(empty('读取运行轨迹…'))
  load(
    'run',
    runPath(),
    (data) => {
      run = data
      drawRunMeta()
      draw(prefer)
    },
    (msg) => {
      $('steps').replaceChildren(empty(msg, true))
    },
  )
}
function items() {
  if (mode === 'chat')
    return conv.messages.map((m) => ({ ...m, messageKind: m.kind, kind: 'message' }))
  const items = run?.items || []
  // The final route has no timestamp; label it as a snapshot rather than inventing an event.
  return run?.route ? [...items, { kind: 'route', id: 'snapshot' }] : items
}
function draw(prefer) {
  const all = items()
  const options = $('filters')
  options.replaceChildren()
  const choices =
    mode === 'trace'
      ? [
          ['all', '全部'],
          ['model', '模型'],
          ['tool', '工具'],
          ['skill', 'Skill'],
          ['event', '事件'],
        ]
      : []
  const matches = (i, k) => k === 'all' || group(i) === k || (k === 'event' && i.kind === 'route')
  for (const [k, txt] of choices) {
    const b = button(txt, () => {
      filter = k
      draw(selected?.id)
    })
    b.setAttribute('aria-pressed', String(k === filter))
    options.append(b)
  }
  const list = $('steps')
  list.replaceChildren()
  const visible = all.filter((i) => mode === 'chat' || matches(i, filter))
  $('count').textContent = `${visible.length} 条`
  for (const [n, i] of visible.entries()) {
    const b = button('', () => openItem(i, true), 'step')
    b.dataset.id = i.id
    b.dataset.kind = group(i)
    const line = el('div', 'rowTop')
    line.append(
      el('strong', '', title(i)),
      el('span', 'stamp', i.created_at ? shortTime(i.created_at) : '快照'),
    )
    const meta = el('div', 'rowMeta')
    meta.append(
      el('span', 'stepNo', String(n + 1).padStart(2, '0')),
      el('span', '', labels[group(i)]),
    )
    if (i.status)
      meta.append(badge(statuses[i.status] || i.status, i.status === 'failed' ? 'error' : ''))
    b.append(line, meta)
    const sub = i.preview || i.target || i.tool_name || i.source || i.event_type
    if (sub) b.append(el('div', 'sub', sub))
    list.append(b)
  }
  const first =
    visible.find((i) => i.id === prefer) || visible.find((i) => i.kind === 'model') || visible[0]
  if (first) {
    openItem(first)
    return
  }
  cancel('detail')
  selected = null
  list.append(empty(mode === 'chat' ? '没有已保存的会话消息。' : '没有这类执行记录。'))
  clearDetail()
}
function openItem(i, scroll = false) {
  selected = i
  cancel('detail')
  for (const b of $('steps').children) mark(b, b.dataset.id === i.id)
  if (scroll && matchMedia('(max-width:760px)').matches)
    document.querySelector('.inspect').scrollIntoView({ block: 'start' })
  const scope = run?.scopes.find((s) => s.id === i.scope_id)
  const context = scope ? `Scope ${scope.scope_key}${i.turn_no ? ' · Turn ' + i.turn_no : ''}` : ''
  if (i.kind === 'route') {
    inspect(i, run.route)
    return
  }
  const related = (run?.items || [])
    .filter((next) =>
      i.kind === 'tool' ? next.id === i.turn_id : i.kind === 'model' && next.turn_id === i.id,
    )
    .map((next) => ({
      label: title(next) + ' →',
      go: () => {
        filter = 'all'
        draw(next.id)
        $('steps').querySelector('[aria-current=true]')?.scrollIntoView({ block: 'nearest' })
      },
    }))
  clearDetail('读取记录…')
  const path =
    i.kind === 'message' ? `${convPath()}/messages/${i.id}` : `${runPath()}/${i.kind}/${i.id}`
  load(
    'detail',
    path,
    (data) => inspect(i, data, context, related),
    (msg) => {
      $('detail').replaceChildren(empty(msg, true))
    },
  )
}
$('search').addEventListener('input', () => {
  clearTimeout(debounce)
  cancel('list')
  query = $('search').value.trim()
  debounce = setTimeout(() => listSessions(), 180)
})
$('refresh').onclick = () => {
  clearTimeout(debounce)
  listSessions(false, { cid: conv?.id, rid, mode, filter, item: selected?.id })
}
$('runs').onchange = () => {
  rid = $('runs').value
  filter = 'all'
  openMode()
}
$('traceTab').onclick = () => {
  mode = 'trace'
  openMode()
}
$('chatTab').onclick = () => {
  mode = 'chat'
  openMode()
}
$('mobileSessions').onclick = () => {
  const open = $('sidebar').classList.toggle('isOpen')
  if (open) $('search').focus()
}
listSessions()
