export type Role = 'admin' | 'operator' | 'viewer'

export type PermissionCode =
  | 'section.chats'
  | 'section.appeals'
  | 'section.contacts'
  | 'section.mailing'
  | 'section.channels'
  | 'section.employees'
  | 'section.templates'
  | 'section.webhooks'
  | 'section.settings'
  | 'section.knowledge'
  | 'action.write'
  | 'action.manage_channels'
  | 'action.manage_users'
  | 'action.delete_appeals'

export interface KbArticleSummary {
  id: number
  folderId: number
  title: string
  slug: string
  isPublished: boolean
  updatedAt: string
}

export interface KbFolderNode {
  id: number
  parentId: number | null
  title: string
  icon: string | null
  sortOrder: number
  articles: KbArticleSummary[]
  children: KbFolderNode[]
}

export interface KbArticle {
  id: number
  folderId: number
  title: string
  slug: string
  bodyHtml: string
  isPublished: boolean
  createdById: number | null
  createdByName: string | null
  updatedById: number | null
  updatedByName: string | null
  createdAt: string
  updatedAt: string
}

export type ContactStatus = 'new' | 'in_work' | 'done'

export type ContactCallOutcome = 'answered' | 'no_answer' | 'rejected' | 'agreed' | 'callback'

export const contactStatusLabel: Record<ContactStatus, string> = {
  new: 'Новый',
  in_work: 'В работе',
  done: 'Завершён',
}

export const contactOutcomeLabel: Record<ContactCallOutcome, string> = {
  answered: 'Дозвонился',
  no_answer: 'Нет ответа',
  rejected: 'Отказ',
  agreed: 'Согласие',
  callback: 'Перезвонить',
}

export type FieldType = 'text' | 'textarea' | 'number' | 'phone' | 'select' | 'date' | 'bool' | 'link'
export type FieldScope = 'client' | 'appeal'

export type ChannelTransport = 'maxbot' | 'max' | 'telegram' | 'tgapi' | 'avito' | 'vk' | 'webchat'

export type ChannelStatus = 'online' | 'connecting' | 'qr_pending' | 'offline' | 'error'

export type MessageStatus = 'sending' | 'sent' | 'delivered' | 'read' | 'failed'

export type AppealStatus = 'open' | 'closed'

export type TemplateKind = 'general' | 'appeal_closed'

export interface User {
  id: number
  name: string
  email: string
  role: Role
  accessRoleId?: number | null
  roleName?: string | null
  permissions: PermissionCode[]
  allDepartments: boolean
  departmentIds: number[]
  isActive?: boolean
  presenceStatusId?: number | null
  presenceStatus?: PresenceStatus | null
  canWriteChats?: boolean
  /** Composer send shortcut: ctrl_enter | enter | button */
  sendMode?: SendMode
}

export type SendMode = 'enter' | 'ctrl_enter' | 'button'

export interface PresenceStatus {
  id: number
  name: string
  slug: string
  color: string
  sortOrder: number
  isSystem: boolean
  isActive: boolean
  participatesInRouting: boolean
  canWriteChats: boolean
  onDuty: boolean
}

export interface AppealStatusDef {
  id: number
  name: string
  slug: string
  color: string
  sortOrder: number
  isSystem: boolean
  isActive: boolean
  isTerminal: boolean
  needsCallback: boolean
  countsAsOpen: boolean
}

export interface PresenceEmployee {
  id: number
  name: string
  email: string
  roleName: string | null
  departmentIds: number[]
  isActive: boolean
  presenceStatus: PresenceStatus | null
}

export interface Department {
  id: number
  name: string
  slug: string
  isActive: boolean
  memberIds: number[]
  channelCount: number
  createdAt: string
}

export interface FieldDefinition {
  id: number
  scope: FieldScope
  departmentId: number | null
  key: string
  label: string
  fieldType: FieldType
  options: string[]
  required: boolean
  sortOrder: number
  isSystem: boolean
  isActive: boolean
}

export interface AccessRole {
  id: number
  name: string
  slug: string
  isSystem: boolean
  allDepartments: boolean
  ownOnly: boolean
  permissions: PermissionCode[]
  departmentIds: number[]
  usersCount: number
  createdAt: string
}

export interface PermissionCatalogItem {
  code: PermissionCode
  label: string
  group: 'section' | 'action'
}

export interface Channel {
  id: number
  name: string
  transport: ChannelTransport
  status: ChannelStatus
  identity: string
  unread: number
  connectedAt: string | null
  lastError?: string | null
  hasCredentials?: boolean
  departmentId?: number | null
  departmentName?: string | null
  publicKey?: string | null
}

export interface Dialog {
  id: string
  channelId: string
  contactName: string
  contactAvatarUrl?: string | null
  contactPhone: string
  lastMessage: string
  lastAt: string
  lastDirection?: 'in' | 'out' | null
  lastStatus?: MessageStatus | null
  unread: number
  assigneeId: number | null
  transport?: ChannelTransport | null
  appealId?: number | null
  appealNumber?: number | null
  appealStatus?: AppealStatus | null
  departmentId?: number | null
}

export interface Appeal {
  id: number
  dialogId: number
  number: number
  status: AppealStatus
  openedAt: string
  closedAt?: string | null
  closedById?: number | null
  closedByName?: string | null
}

export interface DialogSidebar {
  client: {
    contactName: string
    contactUsername?: string | null
    contactAvatarUrl?: string | null
    contactExternalId?: string | null
    contactPhone?: string | null
    channelId: number
    transport?: ChannelTransport | null
    channelName?: string | null
    dialogCreatedAt: string
    appealsCount: number
    assigneeId?: number | null
    assigneeName?: string | null
    departmentId?: number | null
  }
  currentAppeal: Appeal | null
  appeals: Appeal[]
  clientFields: FieldDefinition[]
  appealFields: FieldDefinition[]
  clientValues: Record<string, string>
  appealValues: Record<string, string>
}

export interface Message {
  id: string
  dialogId: string
  direction: 'in' | 'out'
  text: string
  at: string
  status: MessageStatus
  /** Provider/send failure detail when status=failed */
  deliveryError?: string | null
  operatorName?: string
  attachments?: MessageAttachment[]
  replyTo?: ReplyPreview | null
  editedAt?: string | null
  deletedAt?: string | null
  /** Manager-only note; never sent to the client */
  isInternal?: boolean
  /** Outbound from AI module */
  isAi?: boolean
  appealId?: number | null
  /** Local optimistic bubble not yet confirmed by API */
  pending?: boolean
}

export interface AiSuggestion {
  id: number
  dialogId: string
  messageId: string
  status: string
  draftText: string
  confidence: number
  intent: string | null
  needsHuman: boolean
  autoSent: boolean
}

export interface ReplyPreview {
  id: string
  text: string
  direction: 'in' | 'out'
  operatorName?: string | null
}

export interface MessageAttachment {
  id: number
  kind: 'image' | 'video' | 'audio' | 'file'
  fileName: string
  mimeType?: string | null
  sizeBytes?: number | null
  url: string
}

export interface TemplateCategory {
  id: string
  name: string
  icon: string | null
  sortOrder: number
  updatedAt: string
}

export interface Template {
  id: string
  name: string
  body: string
  transport: ChannelTransport | 'all'
  kind: TemplateKind
  categoryId: string | null
  categoryName: string | null
  hasMedia: boolean
  mediaCount: number
  mediaName: string | null
  attachments: { id: number; fileName: string; mimeType: string | null }[]
  isMine: boolean
  updatedAt: string
}

export interface TemplateGroup {
  categoryId: string | null
  categoryName: string
  categoryIcon: string | null
  templates: Template[]
}

export interface WebhookEndpoint {
  id: string
  url: string
  events: string[]
  active: boolean
}

export const transportLabel: Record<ChannelTransport, string> = {
  maxbot: 'MAX · бот',
  max: 'MAX · аккаунт',
  telegram: 'Telegram · бот',
  tgapi: 'Telegram · аккаунт',
  avito: 'Авито',
  vk: 'ВКонтакте',
  webchat: 'Виджет на сайт',
}

/** Short badge text for lists */
export const transportBadge: Record<ChannelTransport, string> = {
  maxbot: 'MAX',
  max: 'MAX',
  telegram: 'TG',
  tgapi: 'TG',
  avito: 'AV',
  vk: 'VK',
  webchat: 'WEB',
}

export const transportBadgeClass: Record<ChannelTransport, string> = {
  maxbot: 'bg-max text-white',
  max: 'bg-max text-white',
  telegram: 'bg-tg text-white',
  tgapi: 'bg-tg text-white',
  avito: 'bg-avito text-white',
  vk: 'bg-vk text-white',
  webchat: 'bg-brand text-white',
}

export const roleLabel: Record<Role, string> = {
  admin: 'Админ',
  operator: 'Оператор',
  viewer: 'Просмотр',
}

export const SECTION_BY_PATH: Record<string, PermissionCode> = {
  '/chats': 'section.chats',
  '/appeals': 'section.appeals',
  '/contacts': 'section.contacts',
  '/mailing': 'section.mailing',
  '/channels': 'section.channels',
  '/users': 'section.employees',
  '/roles': 'section.employees',
  '/departments': 'section.employees',
  '/employees': 'section.chats',
  '/webhooks': 'section.webhooks',
  '/knowledge': 'section.knowledge',
  '/settings': 'section.settings',
  '/settings/yandex-fleet': 'section.settings',
  '/settings/appeal-fields': 'section.settings',
  '/settings/client-fields': 'section.settings',
  '/settings/close-template': 'section.settings',
  '/settings/presence-statuses': 'section.settings',
  '/settings/system-news': 'section.settings',
  '/clients/stages': 'section.contacts',
}

export const FIRST_SECTION_PATHS = [
  '/chats',
  '/appeals',
  '/contacts',
  '/mailing',
  '/knowledge',
  '/channels',
  '/users',
  '/departments',
  '/webhooks',
  '/settings',
  '/settings/appeal-fields',
  '/settings/close-template',
] as const

export const statusLabel: Record<ChannelStatus, string> = {
  online: 'Онлайн',
  connecting: 'Подключение',
  qr_pending: 'Ожидает QR',
  offline: 'Офлайн',
  error: 'Ошибка',
}

export const messageStatusLabel: Record<MessageStatus, string> = {
  sending: 'Отправляется…',
  sent: 'Отправлено',
  delivered: 'Доставлено',
  read: 'Прочитано',
  failed: 'Ошибка',
}

export const appealStatusLabel: Record<AppealStatus, string> = {
  open: 'Открыто',
  closed: 'Закрыто',
}

export const templateKindLabel: Record<TemplateKind, string> = {
  general: 'Обычный',
  appeal_closed: 'Закрытие обращения',
}

/** Индикатор набора текста собеседником (не статус сообщения в БД). */
export const typingLabel = 'печатает…'
