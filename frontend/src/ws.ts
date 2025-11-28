// ws.ts (完整版 - 已修正 U+00A0 和拼写错误)

// 1. 类型定义已更新
export type WSClientOptions = {
  url: string
  userId: string // <-- 您已正确添加
  heartbeatIntervalMs?: number
  reconnectDelayMs?: number
}

export type WSState = 'disconnected' | 'connecting' | 'connected'

export class WSClient {
  private options: Required<WSClientOptions>
  private socket: WebSocket | null = null
  private heartbeatTimer: number | null = null
  private reconnectTimer: number | null = null
  public state: WSState = 'disconnected'
  public lastPongAt: number | null = null
  public lastClose?: { code: number; reason: string }

  // <--- 新增：用于断线重连时，记住玩家所在的房间
  private currentRoomId: string | null = null
  private currentName: string | null = null

  onStateChange?: (state: WSState) => void
  onHello?: (payload: any) => void
  onJoined?: (payload: { roomId: string; name: string }) => void
  onErrorMsg?: (payload: { message: string }) => void
  onState?: (payload: any) => void

  constructor(options: WSClientOptions) {
    // <--- 修改：确保 userId 被正确保存到 this.options
    this.options = {
      url: options.url,
      userId: options.userId, // <--- 新增：保存 userId
      heartbeatIntervalMs: options.heartbeatIntervalMs ?? 10_000,
      reconnectDelayMs: options.reconnectDelayMs ?? 2_000,
    }
  }

  connect() {
    if (this.socket && (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING)) {
      return
    }
    this.setState('connecting')
    const ws = new WebSocket(this.options.url)
    this.socket = ws

    ws.onopen = () => {
      this.setState('connected')
      this.startHeartbeat()

      // <--- 新增：实现断线自动重连
      // 如果我们之前在某个房间，现在重连成功了，就自动重新加入
      if (this.currentRoomId && this.currentName) {
        console.log(`Reconnecting to room ${this.currentRoomId} as ${this.currentName}`)
        this.join(this.currentRoomId, this.currentName)
      }
    }

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(String(event.data))
        const type = data?.type
        const payload = data?.payload
        if (type === 'hello') this.onHello?.(payload)
        else if (type === 'joined') this.onJoined?.(payload)
        else if (type === 'state') this.onState?.(payload)
        else if (type === 'pong') this.lastPongAt = Date.now()
        else if (type === 'error') this.onErrorMsg?.(payload)
      } catch {
        // ignore non-JSON
      }
    }

    ws.onclose = (ev) => {
      this.lastClose = { code: ev.code, reason: ev.reason }
      this.cleanup()
      this.scheduleReconnect()
    }

    ws.onerror = () => {
      // will also trigger close
    }
  }

  disconnect() {
    // <--- 新增：当用户主动断开时，清除房间信息，防止下次自动加入
    this.currentRoomId = null
    this.currentName = null
    this.cleanup()
    this.socket?.close()
    this.socket = null
  }

  private startHeartbeat() {
    this.stopHeartbeat()
    this.heartbeatTimer = window.setInterval(() => {
      this.send({ type: 'ping', payload: { ts: Date.now() } })
    }, this.options.heartbeatIntervalMs)
  }

  private stopHeartbeat() {
    if (this.heartbeatTimer) {
      clearInterval(this.heartbeatTimer)
      this.heartbeatTimer = null
    }
  }

  private scheduleReconnect() {
    if (this.reconnectTimer) return
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null
      this.connect()
    }, this.options.reconnectDelayMs)
  }

  private cleanup() {
    this.stopHeartbeat()
    this.setState('disconnected')
  }

  private setState(state: WSState) {
    this.state = state
    this.onStateChange?.(state)
  }

  send(obj: any) {
    if (this.socket && this.socket.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify(obj))
    }
  }

  // --- 关键修改 ---
  join(roomId: string, name: string) {
    // <--- 新增：保存房间和名字，以便重连时使用
    this.currentRoomId = roomId
    this.currentName = name

    // <--- 修改：在 payload 中自动添加 userId
    this.send({ 
      type: 'join', 
      payload: { 
        roomId, 
        name, 
        userId: this.options.userId // <-- 从构造函数中获取ID
      } 
    })
  }

  // --- 以下游戏内方法保持不变 ---

  start(roomId: string) {
    this.send({ type: 'start', payload: { roomId } })
  }

  draw(roomId: string) {
    this.send({ type: 'draw', payload: { roomId } })
  }

  discard(roomId: string, tile: string) {
    this.send({ type: 'discard', payload: { roomId, tile } })
  }

  claim(roomId: string, claim: { id: string }) {
    // <--- 修正：移除了多余的 "POST:"
    this.send({ type: 'claim', payload: { roomId, claim } })
  }

  ting(roomId: string) {
    this.send({ type: 'ting', payload: { roomId } })
  }

  tingCancel(roomId: string) {
    this.send({ type: 'ting_cancel', payload: { roomId } })
  }

  rollDice(roomId: string) {
    this.send({ type: 'roll_dice', payload: { roomId } })
  }
}