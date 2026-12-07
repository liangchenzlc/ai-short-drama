export const $ = (id) => document.getElementById(id)
export function el(tag, cls, text) {
  const node = document.createElement(tag)
  if (cls) node.className = cls
  if (text != null) node.textContent = text
  return node
}
export const fmt = (value) => (typeof value === 'string' ? value : JSON.stringify(value, null, 2))
export const empty = (text, error = false) => el('p', 'empty' + (error ? ' err' : ''), text)
export const shortTime = (iso) => new Date(iso).toLocaleTimeString('zh-CN', { hour12: false })
export const day = (iso) =>
  new Date(iso).toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
export function button(text, action, cls = '') {
  const node = el('button', cls, text)
  node.type = 'button'
  node.onclick = action
  return node
}
export function badge(text, tone) {
  const node = el('span', 'badge', text)
  node.dataset.tone = tone
  return node
}
export const sources = {
  assistant: '创作助手',
  creative_intent: '创作意图判断',
  tool_selection: '工具选择',
  summarization: '上下文摘要',
  conversation_title: '会话命名',
}
export const statuses = {
  succeeded: '成功',
  completed: '完成',
  sent: '已发送',
  failed: '失败',
  running: '运行中',
  waiting: '等待中',
  cancelled: '已取消',
  ready: '待执行',
  prepared: '已准备',
  queued: '排队中',
  stopped: '已停止',
  conflict: '冲突',
  paused: '已暂停',
}
const events = {
  'run.started': '开始运行',
  'run.finished': '结束运行',
  'task.queued': '任务入队',
  'task.input.received': '收到输入',
  'task.input.applied': '应用输入',
  'task.succeeded': '任务完成',
  'task.paused': '任务暂停',
  'task.resumed': '恢复任务',
  'plan.updated': '更新计划',
  'question.requested': '请求用户确认',
  'question.answered': '收到用户答复',
  'run.waiting': '运行等待',
  'wait.ready': '等待就绪',
  'wait.requested': '发起等待',
  'conversation.title.updated': '更新会话标题',
  'control.applied': '已应用控制指令',
  'control.requested': '收到控制指令',
}
const skillNames = {
  runtime__load_skill: '加载 Skill',
  runtime__search_skills: '搜索 Skill',
  runtime__read_skill_resource: '读取 Skill 资源',
  runtime__release_skill: '释放 Skill',
  runtime__materialize_skill_resource: '提取 Skill 资源',
}
export const group = (i) =>
  i.kind === 'tool' && Object.hasOwn(skillNames, i.tool_name) ? 'skill' : i.kind
export const labels = {
  model: '模型',
  tool: '工具',
  skill: 'Skill',
  event: '事件',
  route: '路由',
  message: '消息',
}
export function title(i) {
  if (i.kind === 'model') return sources[i.source] || i.source || '模型调用'
  if (i.kind === 'tool') return skillNames[i.tool_name] || i.tool_name.split('__').at(-1)
  if (i.kind === 'event') return events[i.event_type] || i.event_type
  if (i.kind === 'route') return '最终路由'
  return i.role === 'user' ? '用户消息' : i.role === 'assistant' ? '助手消息' : i.role
}
function copy(value) {
  const btn = button(
    '复制',
    async () => {
      try {
        await navigator.clipboard.writeText(fmt(value))
        btn.textContent = '已复制'
      } catch {
        btn.textContent = '请选中文字复制'
      }
    },
    'copy',
  )
  return btn
}
function card(label, value, { open = false, tone } = {}) {
  const box = el('details', 'sheet'),
    head = el('summary'),
    left = el('span', 'cardTitle')
  let text = fmt(value) ?? ''
  if (typeof value === 'string' && /^[\s]*[\[{]/.test(value)) {
    try {
      text = JSON.stringify(JSON.parse(value), null, 2)
    } catch {
      /* Non-JSON prompt text stays verbatim. */
    }
  }
  left.append(
    tone ? badge(label, tone) : el('strong', '', label),
    el('span', 'preview', text.replace(/\s+/g, ' ').slice(0, 140)),
  )
  head.append(left)
  box.append(head)
  function fill() {
    if (!box.open || box.children.length > 1) return
    const tools = el('div', 'messageTools')
    tools.append(copy(value))
    box.append(tools, el('pre', '', text))
  }
  box.open = open
  fill()
  box.ontoggle = fill
  return box
}
function section(label, value) {
  const box = el('div', 'sheet'),
    head = el('div', 'sheetHead', label)
  head.append(copy(value))
  box.append(head, el('pre', '', fmt(value)))
  return box
}
function modelViews(data) {
  const messages = () =>
    data.messages.map((m, n) => {
      const { role, content, ...extra } = m
      // Keep tool-call IDs, typed Responses items and multimodal blocks visible.
      const value = Object.keys(extra).length
        ? { ...(content !== undefined ? { content } : {}), ...extra }
        : content
      return card(`${n + 1} · ${role || 'item'}`, value, {
        tone: role || 'item',
        open: n === data.messages.length - 1,
      })
    })
  const output = () =>
    data.output
      ? [section(data.output.source, data.output.value)]
      : [empty('尚无已保存的模型输出。')]
  const definitions = () =>
    data.tools.map((tool) => card(tool.function?.name || tool.name || tool.type, tool))
  return [
    [`输入 ${data.messages.length}`, messages, '这次调用没有已保存的输入消息。'],
    ['输出', output],
    [`工具定义 ${data.tools.length}`, definitions, '这次请求没有向模型提供工具定义。'],
    [
      '调用参数',
      () => [section('请求设置', data.settings), card('用量记录', data.usage, { open: true })],
    ],
  ]
}
export function inspect(i, data, scope, related = []) {
  const view = $('detail')
  view.replaceChildren()
  view.scrollTop = 0
  $('detailKind').textContent = {
    model: 'MODEL CALL',
    tool: 'TOOL CALL',
    skill: 'SKILL CALL',
    event: 'EVENT',
    route: 'ROUTE',
    message: 'MESSAGE',
  }[group(i)]
  const header = el('header', 'detailHeader'),
    line = el('div', 'titleLine')
  line.append(el('h3', '', title(i)))
  if (i.status)
    line.append(badge(statuses[i.status] || i.status, i.status === 'failed' ? 'error' : ''))
  const meta = el('div', 'meta')
  for (const v of [i.tool_name || i.source || i.event_type, scope, i.id && `ID ${i.id}`].filter(
    Boolean,
  ))
    meta.append(el('span', '', v))
  header.append(line, meta)
  view.append(header)
  if (related.length) {
    const links = el('div', 'related')
    links.append(el('span', '', i.kind === 'model' ? '调用记录' : '发起调用'))
    for (const link of related) links.append(button(link.label, link.go))
    header.append(links)
  }
  if (data.error) view.append(section('错误', data.error))
  if (i.kind === 'model') {
    const tabs = el('div', 'subtabs'),
      body = el('div'),
      views = modelViews(data)
    view.append(tabs, body)
    function select(n) {
      ;[...tabs.children].forEach((b, index) => b.setAttribute('aria-pressed', String(n === index)))
      const parts = views[n][1]()
      body.replaceChildren(...(parts.length ? parts : [empty(views[n][2])]))
    }
    views.forEach(([label], n) => tabs.append(button(label, () => select(n))))
    select(0)
    return
  }
  if (i.kind === 'tool') {
    if (i.tool_name === 'runtime__load_skill' && data.operation_result?.name) {
      const s = data.operation_result
      view.append(
        section('Skill 激活回执', {
          name: s.name,
          version: s.content_version,
          active: s.active,
          purpose: s.purpose,
          activation_id: s.activation_id,
        }),
      )
    }
    view.append(section('调用参数', data.arguments?.parsed ?? data.arguments))
    if (data.operation_error) view.append(section('执行错误', data.operation_error))
    if (data.operation_result != null) view.append(section('实际执行结果', data.operation_result))
    const msg = data.result?.message?.data
    if (msg)
      view.append(
        card('返回给 Agent 的 Tool Message', msg.content, {
          tone: 'tool',
          open: !data.operation_result,
        }),
      )
    if (data.result != null)
      view.append(
        card('工具调用回执', data.result, { open: !msg && data.operation_result == null }),
      )
    else if (data.operation_result == null) view.append(empty('尚无执行结果。'))
    view.append(
      card('关联记录', {
        turn_id: i.turn_id,
        provider_call_id: data.provider_call_id,
        operation_id: data.operation_id,
        status: data.operation_status,
      }),
    )
    return
  }
  if (i.kind === 'message') {
    view.append(section(data.role, data.content))
    if (data.references?.length) view.append(card('引用', data.references))
    if (data.artifacts?.length) view.append(card('产物', data.artifacts))
    return
  }
  view.append(
    section(
      i.kind === 'route' ? '运行保存的路由决定' : '事件内容',
      i.kind === 'route' ? data : data.payload,
    ),
  )
}
