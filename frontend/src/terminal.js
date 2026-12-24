// KoKo v5 的二进制帧头为版本、类型、4 字节大端长度，终端数据另带 4 字节终端 ID。
const INPUT = 1, OUTPUT = 2, COMMAND = 3, ERROR = 4, CREATE = 6, CLOSE = 7
const encoder = new TextEncoder()
const decoder = new TextDecoder()

function packet(kind, payload, id) {
  const input = kind === INPUT
  const body = input ? payload : encoder.encode(JSON.stringify(payload))
  const offset = input ? 10 : 6
  const frame = new Uint8Array(offset + body.length)
  const view = new DataView(frame.buffer)
  frame[0] = 1
  frame[1] = kind
  view.setUint32(2, frame.length - 6)
  if (input) view.setUint32(6, id)
  frame.set(body, offset)
  return frame
}

const closedReasons = {
  idle_disconnect: '终端空闲时间过长，连接已断开。',
  max_session_timeout: '已达到本次连接的最长时间。',
  permission_expired: '使用权限已到期。',
  admin_terminate: '本次会话已结束。',
  connect_failed: '无法连接目标服务器，请检查服务器状态或联系管理员。',
}

export function openTerminal({ token_id, ticket }, { dimensions, output, ready, disconnected }) {
  if (!token_id || !ticket) throw Error('未获取到终端连接凭证，请重试。')
  const url = new URL('/koko/ws/terminal/', window.location.href)
  url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
  url.search = new URLSearchParams({ token: token_id, ticket })
  const ws = new WebSocket(url, 'JMS-KOKO')
  ws.binaryType = 'arraybuffer'
  let terminalId, requested = false, stopped = false
  const startup = setTimeout(() => stop('建立连接超时，请重试。'), 30_000)
  const heartbeat = setInterval(() => send(COMMAND, { command: 'PING' }), 25_000)

  function send(kind, data) {
    if (ws.readyState === WebSocket.OPEN) ws.send(packet(kind, data, terminalId))
  }
  function stop(message, notify = true) {
    if (stopped) return
    stopped = true
    clearTimeout(startup)
    clearInterval(heartbeat)
    if (terminalId) send(CLOSE, { terminalId })
    ws.close()
    if (notify) disconnected(message)
  }
  function handle(data) {
    const view = new DataView(data)
    if (view.getUint8(0) !== 1 || view.getUint32(2) !== view.byteLength - 6) throw Error()
    const kind = view.getUint8(1)
    if (kind === OUTPUT) {
      if (terminalId && view.getUint32(6) === terminalId) output(new Uint8Array(data, 10))
      return
    }
    const msg = JSON.parse(decoder.decode(new Uint8Array(data, 6)))
    if (kind === CLOSE) return stop(closedReasons[msg.reason])
    if (kind === ERROR) return stop('终端连接失败，请检查权限或服务器的使用状态。')
    if (kind !== COMMAND) return
    if (msg.command === 'PING') send(COMMAND, { command: 'PONG' })
    if (msg.command === 'CONNECT' && !requested) {
      requested = true
      send(CREATE, { requestId: 'shell', params: dimensions() })
    }
    if (msg.command === 'created' && msg.requestId === 'shell' && msg.terminalId && !terminalId) {
      terminalId = msg.terminalId
      clearTimeout(startup)
      ready()
    }
  }
  ws.onmessage = ({ data }) => {
    if (stopped) return
    try {
      handle(data)
    } catch {
      stop('终端数据格式异常，连接已关闭。')
    }
  }
  ws.onclose = () => stop()
  return {
    input(data) {
      if (stopped || !terminalId) return
      const bytes = typeof data === 'string' ? encoder.encode(data) : data
      for (let pos = 0; pos < bytes.length; pos += 8192) send(INPUT, bytes.subarray(pos, pos + 8192))
    },
    resize() {
      if (stopped || !terminalId) return
      send(COMMAND, {
        command: 'TERMINAL_RESIZE',
        terminalId,
        params: { data: JSON.stringify(dimensions()) },
      })
    },
    close: () => stop(undefined, false),
  }
}
