import { api } from '@/api/client'
import type { Channel, ChannelTransport, ChannelStatus, PermissionCode, Role, User } from '@/types'

interface ApiUser {
  id: number
  email: string
  name: string
  role: Role
  is_active?: boolean
  access_role_id?: number | null
  role_name?: string | null
  permissions?: string[]
  all_channels?: boolean
  channel_ids?: number[]
  department_ids?: number[]
  presence_status_id?: number | null
  presence_status?: {
    id: number
    name: string
    slug: string
    color: string
    sort_order: number
    is_system: boolean
    is_active: boolean
    participates_in_routing: boolean
    can_write_chats: boolean
    on_duty: boolean
  } | null
  can_write_chats?: boolean
  send_mode?: 'ctrl_enter' | 'enter' | 'button'
}

export type { ApiUser }

interface ApiChannel {
  id: number
  name: string
  transport: ChannelTransport
  status: ChannelStatus
  identity: string
  external_id: string | null
  connected_at: string | null
  last_error: string | null
  created_at: string
  has_credentials: boolean
  department_id?: number | null
  department_name?: string | null
  public_key?: string | null
}

interface TokenResponse {
  access_token: string
  token_type: string
}

interface ChannelConnectResult {
  channel: ApiChannel
  bot: Record<string, unknown> | null
}

export function mapUser(u: ApiUser): User {
  return {
    id: u.id,
    email: u.email,
    name: u.name,
    role: u.role,
    accessRoleId: u.access_role_id ?? null,
    roleName: u.role_name ?? null,
    permissions: (u.permissions ?? []) as PermissionCode[],
    allChannels: !!u.all_channels,
    channelIds: u.channel_ids ?? [],
    departmentIds: u.department_ids ?? [],
    isActive: u.is_active,
    presenceStatusId: u.presence_status_id ?? null,
    presenceStatus: u.presence_status
      ? {
          id: u.presence_status.id,
          name: u.presence_status.name,
          slug: u.presence_status.slug,
          color: u.presence_status.color,
          sortOrder: u.presence_status.sort_order,
          isSystem: u.presence_status.is_system,
          isActive: u.presence_status.is_active,
          participatesInRouting: u.presence_status.participates_in_routing,
          canWriteChats: u.presence_status.can_write_chats,
          onDuty: u.presence_status.on_duty,
        }
      : null,
    canWriteChats: u.can_write_chats !== false,
    sendMode:
      u.send_mode === 'enter' || u.send_mode === 'button' || u.send_mode === 'ctrl_enter'
        ? u.send_mode
        : 'ctrl_enter',
  }
}

export function mapChannel(ch: ApiChannel): Channel {
  return {
    id: ch.id,
    name: ch.name,
    transport: ch.transport,
    status: ch.status,
    identity: ch.identity,
    unread: 0,
    connectedAt: ch.connected_at,
    lastError: ch.last_error,
    hasCredentials: ch.has_credentials,
    departmentId: ch.department_id ?? null,
    departmentName: ch.department_name ?? null,
    publicKey: ch.public_key ?? ch.external_id ?? null,
  }
}

export async function loginRequest(email: string, password: string) {
  return api<TokenResponse>('/api/auth/login', {
    method: 'POST',
    auth: false,
    json: { email, password },
  })
}

export async function meRequest() {
  return api<ApiUser>('/api/auth/me')
}

export async function refreshTokenRequest() {
  return api<TokenResponse>('/api/auth/refresh', { method: 'POST' })
}

export async function updateMeRequest(payload: {
  name?: string
  send_mode?: 'ctrl_enter' | 'enter' | 'button'
}) {
  return api<ApiUser>('/api/auth/me', {
    method: 'PATCH',
    json: payload,
  })
}

export async function changePasswordRequest(currentPassword: string, newPassword: string) {
  return api<TokenResponse>('/api/auth/me/password', {
    method: 'POST',
    json: { current_password: currentPassword, new_password: newPassword },
  })
}

export async function listChannelsRequest() {
  return api<ApiChannel[]>('/api/channels')
}

export async function connectMaxBotRequest(
  token: string,
  name?: string,
  departmentId?: number | null,
) {
  return api<ChannelConnectResult>('/api/channels/maxbot', {
    method: 'POST',
    json: { token, name: name || null, department_id: departmentId ?? null },
  })
}

export async function connectTelegramBotRequest(
  token: string,
  name?: string,
  departmentId?: number | null,
) {
  return api<ChannelConnectResult>('/api/channels/telegram', {
    method: 'POST',
    json: { token, name: name || null, department_id: departmentId ?? null },
  })
}

export async function connectWebchatRequest(name?: string, departmentId?: number | null) {
  return api<ChannelConnectResult>('/api/channels/webchat', {
    method: 'POST',
    json: { name: name || null, department_id: departmentId ?? null, allowed_origins: [] },
  })
}

export async function connectAvitoRequest(
  clientId: string,
  clientSecret: string,
  name?: string,
  departmentId?: number | null,
  userId?: string | null,
) {
  return api<ChannelConnectResult>('/api/channels/avito', {
    method: 'POST',
    json: {
      client_id: clientId,
      client_secret: clientSecret,
      user_id: userId || null,
      name: name || null,
      department_id: departmentId ?? null,
    },
  })
}

export interface MaxQrStartResponse {
  channel: ApiChannel
  qr_url: string
  status: string
}

export interface MaxQrStatusResponse {
  channel_id: number
  status: string
  qr_url: string | null
  identity: string | null
  hint: string | null
  error: string | null
  channel: ApiChannel | null
}

export async function startMaxQrRequest(name?: string, departmentId?: number | null) {
  return api<MaxQrStartResponse>('/api/channels/max/qr/start', {
    method: 'POST',
    json: { name: name || null, department_id: departmentId ?? null },
  })
}

export async function startTelegramQrRequest(
  name?: string,
  departmentId?: number | null,
  proxy?: string | null,
) {
  return api<MaxQrStartResponse>('/api/channels/tgapi/qr/start', {
    method: 'POST',
    json: {
      name: name || null,
      department_id: departmentId ?? null,
      proxy: proxy?.trim() || null,
    },
  })
}

export async function maxQrStatusRequest(channelId: number) {
  return api<MaxQrStatusResponse>(`/api/channels/${channelId}/qr/status`)
}

export async function maxQr2faRequest(channelId: number, password: string) {
  return api<MaxQrStatusResponse>(`/api/channels/${channelId}/qr/2fa`, {
    method: 'POST',
    json: { password },
  })
}

export async function reconnectChannelRequest(id: number) {
  return api<ApiChannel>(`/api/channels/${id}/reconnect`, { method: 'POST' })
}

export interface ApiChannelTestResult {
  ok: boolean
  transport: string
  identity: string | null
  bot: Record<string, unknown> | null
  poller_running: boolean
  poll_marker: number | null
  updates_pending: number
  update_types: string[]
  webhook_subscriptions: string[]
  webhooks_cleared: string[]
  hint: string | null
  error: string | null
  last_error: string | null
}

export type ChannelTestResult = {
  ok: boolean
  transport: string
  identity: string | null
  bot: Record<string, unknown> | null
  pollerRunning: boolean
  pollMarker: number | null
  updatesPending: number
  updateTypes: string[]
  webhookSubscriptions: string[]
  webhooksCleared: string[]
  hint: string | null
  error: string | null
  lastError: string | null
}

export function mapChannelTestResult(r: ApiChannelTestResult): ChannelTestResult {
  return {
    ok: r.ok,
    transport: r.transport,
    identity: r.identity,
    bot: r.bot,
    pollerRunning: r.poller_running,
    pollMarker: r.poll_marker,
    updatesPending: r.updates_pending,
    updateTypes: r.update_types ?? [],
    webhookSubscriptions: r.webhook_subscriptions ?? [],
    webhooksCleared: r.webhooks_cleared ?? [],
    hint: r.hint,
    error: r.error,
    lastError: r.last_error,
  }
}

export async function testChannelRequest(id: number, clearWebhooks = true) {
  return api<ApiChannelTestResult>(`/api/channels/${id}/test`, {
    method: 'POST',
    json: { clear_webhooks: clearWebhooks },
  })
}

export interface ApiChannelEvent {
  id: number
  channel_id: number
  channel_name: string | null
  transport: ChannelTransport | null
  level: string
  kind: string
  message: string
  detail: string | null
  created_at: string
}

export type ChannelEvent = {
  id: number
  channelId: number
  channelName: string | null
  transport: ChannelTransport | null
  level: 'info' | 'warn' | 'error' | string
  kind: string
  message: string
  detail: string | null
  createdAt: string
}

export function mapChannelEvent(e: ApiChannelEvent): ChannelEvent {
  return {
    id: e.id,
    channelId: e.channel_id,
    channelName: e.channel_name,
    transport: e.transport,
    level: e.level,
    kind: e.kind,
    message: e.message,
    detail: e.detail,
    createdAt: e.created_at,
  }
}

export async function listChannelEventsRequest(params?: {
  channelId?: number | null
  limit?: number
}) {
  const q = new URLSearchParams()
  if (params?.channelId != null) q.set('channel_id', String(params.channelId))
  if (params?.limit != null) q.set('limit', String(params.limit))
  const suffix = q.toString() ? `?${q}` : ''
  return api<ApiChannelEvent[]>(`/api/channels/events${suffix}`)
}

export async function deleteChannelRequest(id: number) {
  return api<void>(`/api/channels/${id}`, { method: 'DELETE' })
}
