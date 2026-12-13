import type { Component } from 'vue'
import {
  Bot,
  FileText,
  FormInput,
  GitBranch,
  IdCard,
  MessageSquareText,
  Radio,
  CircleDot,
  Webhook,
  Newspaper,
  Truck,
} from 'lucide-vue-next'
import type { PermissionCode } from '@/types'

export type SettingsNavLeaf = {
  to: string
  label: string
  description: string
  icon: Component
  permission: PermissionCode
}

export type SettingsNavGroup = {
  id: string
  title: string
  description: string
  items: SettingsNavLeaf[]
}

/** Logical settings sections (sidebar + /settings hub). */
export const SETTINGS_NAV_GROUPS: SettingsNavGroup[] = [
  {
    id: 'integrations',
    title: 'Интеграции',
    description: 'Каналы, webhooks и внешние сервисы',
    items: [
      {
        to: '/channels',
        label: 'Каналы',
        description: 'Telegram, MAX и другие каналы связи',
        icon: Radio,
        permission: 'section.channels',
      },
      {
        to: '/webhooks',
        label: 'Webhooks',
        description: 'Уведомления во внешние системы',
        icon: Webhook,
        permission: 'section.webhooks',
      },
      {
        to: '/settings/yandex-fleet',
        label: 'Яндекс Fleet',
        description: 'Исполнители парка → контакты CRM',
        icon: Truck,
        permission: 'section.settings',
      },
    ],
  },
  {
    id: 'cards',
    title: 'Карточки',
    description: 'Поля клиента, обращения и шаблон закрытия',
    items: [
      {
        to: '/settings/appeal-fields',
        label: 'Поля обращения',
        description: 'Набор полей по отделам (поддержка, продажи…)',
        icon: FormInput,
        permission: 'section.settings',
      },
      {
        to: '/settings/client-fields',
        label: 'Поля клиента',
        description: 'Общие поля и доп. поля отделов',
        icon: IdCard,
        permission: 'section.settings',
      },
      {
        to: '/settings/close-template',
        label: 'Закрытие обращения',
        description: 'Системный шаблон при закрытии',
        icon: FileText,
        permission: 'section.settings',
      },
    ],
  },
  {
    id: 'automation',
    title: 'Автоматизация',
    description: 'Правила диспетчера и сценарии',
    items: [
      {
        to: '/settings/dispatcher',
        label: 'Диспетчер',
        description: 'Гибкие правила: событие → условия → действия',
        icon: GitBranch,
        permission: 'section.settings',
      },
      {
        to: '/settings/ai',
        label: 'ИИ (GigaChat)',
        description: 'Рекомендации и автоответы по отделам',
        icon: Bot,
        permission: 'section.settings',
      },
      {
        to: '/settings/ai-answers',
        label: 'База ответов',
        description: 'Вопросы водителей и готовые ответы ИИ',
        icon: MessageSquareText,
        permission: 'section.settings',
      },
    ],
  },
  {
    id: 'employees',
    title: 'Сотрудники',
    description: 'Присутствие и права на смене',
    items: [
      {
        to: '/settings/presence-statuses',
        label: 'Статусы присутствия',
        description: 'Автораспределение и право писать',
        icon: CircleDot,
        permission: 'section.settings',
      },
    ],
  },
  {
    id: 'system',
    title: 'Система',
    description: 'Внутренние объявления кабинета',
    items: [
      {
        to: '/settings/system-news',
        label: 'Новости системы',
        description: 'Объявления в колокольчике сотрудников',
        icon: Newspaper,
        permission: 'section.settings',
      },
    ],
  },
]

export function isSettingsPath(path: string): boolean {
  if (path === '/settings' || path.startsWith('/settings/')) return true
  if (path.startsWith('/channels')) return true
  if (path.startsWith('/webhooks')) return true
  return false
}

export function settingsLeafTitle(path: string): string | null {
  for (const group of SETTINGS_NAV_GROUPS) {
    for (const item of group.items) {
      if (path === item.to || path.startsWith(`${item.to}/`)) return item.label
    }
  }
  if (path === '/settings' || path.startsWith('/settings?')) return 'Настройки'
  return null
}
