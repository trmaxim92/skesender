import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import type { PermissionCode } from '@/types'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { guest: true },
    },
    {
      path: '/',
      component: () => import('@/layouts/CabinetLayout.vue'),
      meta: { requiresAuth: true },
      children: [
        { path: '', redirect: '/chats' },
        {
          path: 'chats',
          name: 'chats',
          component: () => import('@/views/ChatsView.vue'),
          meta: { permission: 'section.chats' },
        },
        {
          path: 'appeals',
          name: 'appeals',
          component: () => import('@/views/AppealsView.vue'),
          meta: { permission: 'section.appeals' },
        },
        {
          path: 'appeals/:appealId',
          name: 'appeal-detail',
          component: () => import('@/views/AppealDetailView.vue'),
          meta: { permission: 'section.appeals' },
        },
        {
          path: 'contacts',
          name: 'contacts',
          component: () => import('@/views/contacts/ContactsView.vue'),
          meta: { permission: 'section.contacts' },
        },
        {
          path: 'contacts/:contactId',
          name: 'contact-detail',
          component: () => import('@/views/contacts/ContactDetailView.vue'),
          meta: { permission: 'section.contacts' },
        },
        {
          path: 'clients/stages',
          name: 'client-stages',
          component: () => import('@/views/settings/AppealStatusesView.vue'),
        },
        {
          path: 'settings/appeal-statuses',
          redirect: '/clients/stages',
        },
        {
          path: 'mailing',
          name: 'mailing',
          component: () => import('@/views/MailingView.vue'),
          meta: { permission: 'section.mailing' },
        },
        {
          path: 'channels',
          name: 'channels',
          component: () => import('@/views/ChannelsView.vue'),
          meta: { permission: 'section.channels' },
        },
        {
          path: 'employees',
          name: 'employees',
          component: () => import('@/views/EmployeesPresenceView.vue'),
        },
        {
          path: 'users',
          name: 'users',
          component: () => import('@/views/UsersView.vue'),
          meta: { permission: 'section.employees' },
        },
        {
          path: 'roles',
          name: 'roles',
          component: () => import('@/views/RolesView.vue'),
          meta: { permission: 'section.employees' },
        },
        {
          path: 'departments',
          name: 'departments',
          component: () => import('@/views/settings/DepartmentsView.vue'),
          meta: { permission: 'section.employees' },
        },
        {
          path: 'settings/departments',
          redirect: '/departments',
        },
        {
          path: 'news',
          name: 'news',
          component: () => import('@/views/NewsView.vue'),
        },
        {
          path: 'profile',
          name: 'profile',
          component: () => import('@/views/profile/ProfileView.vue'),
        },
        {
          path: 'profile/templates',
          name: 'profile-templates',
          component: () => import('@/views/profile/MyTemplatesView.vue'),
        },
        {
          path: 'templates',
          redirect: '/profile/templates',
        },
        {
          path: 'settings',
          name: 'settings',
          component: () => import('@/views/settings/SettingsHomeView.vue'),
        },
        {
          path: 'settings/close-template',
          name: 'close-template',
          component: () => import('@/views/settings/CloseTemplateView.vue'),
          meta: { permission: 'section.settings' },
        },
        {
          path: 'settings/dispatcher',
          name: 'settings-dispatcher',
          component: () => import('@/views/settings/DispatcherView.vue'),
          meta: { permission: 'section.settings' },
        },
        {
          path: 'settings/ai',
          name: 'settings-ai',
          component: () => import('@/views/settings/AiSettingsView.vue'),
          meta: { permission: 'section.settings' },
        },
        {
          path: 'settings/ai-answers',
          name: 'settings-ai-answers',
          component: () => import('@/views/settings/AiAnswersView.vue'),
          meta: { permission: 'section.settings' },
        },
        {
          path: 'settings/presence-statuses',
          name: 'presence-statuses',
          component: () => import('@/views/settings/PresenceStatusesView.vue'),
          meta: { permission: 'section.settings' },
        },
        {
          path: 'settings/system-news',
          name: 'system-news',
          component: () => import('@/views/settings/SystemNewsView.vue'),
          meta: { permission: 'section.settings' },
        },
        {
          path: 'webhooks',
          name: 'webhooks',
          component: () => import('@/views/WebhooksView.vue'),
          meta: { permission: 'section.webhooks' },
        },
        {
          path: 'knowledge',
          name: 'knowledge',
          component: () => import('@/views/knowledge/KnowledgeView.vue'),
          meta: { permission: 'section.knowledge' },
        },
        {
          path: 'knowledge/:articleId',
          name: 'knowledge-article',
          component: () => import('@/views/knowledge/KnowledgeView.vue'),
          meta: { permission: 'section.knowledge' },
        },
        {
          path: 'settings/yandex-fleet',
          name: 'settings-yandex-fleet',
          component: () => import('@/views/settings/YandexFleetView.vue'),
          meta: { permission: 'section.settings' },
        },
        {
          path: 'settings/appeal-fields',
          name: 'settings-appeal-fields',
          component: () => import('@/views/settings/AppealFieldsView.vue'),
          meta: { permission: 'section.settings' },
        },
        {
          path: 'settings/client-fields',
          name: 'settings-client-fields',
          component: () => import('@/views/settings/ClientFieldsView.vue'),
          meta: { permission: 'section.settings' },
        },
      ],
    },
  ],
})

let hydrated = false

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  auth.startSessionSync()
  if (!hydrated) {
    hydrated = true
    await auth.hydrate()
  }
  if (to.meta.requiresAuth && !auth.isAuthenticated) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  if (to.meta.guest && auth.isAuthenticated) {
    return auth.firstAllowedPath()
  }
  if (auth.isAuthenticated) {
    if (to.name === 'settings') {
      if (
        !auth.can('section.settings') &&
        !auth.can('section.channels') &&
        !auth.can('section.webhooks')
      ) {
        return auth.firstAllowedPath()
      }
    }
    if (to.name === 'employees') {
      if (!auth.can('section.chats') && !auth.can('section.employees')) {
        return auth.firstAllowedPath()
      }
    } else if (to.name === 'client-stages') {
      if (!auth.can('section.contacts') && !auth.can('section.settings')) {
        return auth.firstAllowedPath()
      }
    } else {
      const perm = to.meta.permission as PermissionCode | undefined
      if (perm && !auth.can(perm)) {
        return auth.firstAllowedPath()
      }
    }
  }
  return true
})

export default router
