<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Lock } from 'lucide-vue-next'
import { useEmployeesStore } from '@/stores/employees'
import type { AccessRole, PermissionCode } from '@/types'

type ScopeMode = 'all' | 'departments' | 'own'

const employees = useEmployeesStore()

const roleEditorOpen = ref(false)
const editingRoleId = ref<number | null>(null)
const roleName = ref('')
const rolePerms = ref<PermissionCode[]>([])
const scopeMode = ref<ScopeMode>('all')
const roleDepartmentIds = ref<number[]>([])
const roleSaving = ref(false)

const sectionPerms = computed(() => employees.catalog.filter((i) => i.group === 'section'))
const actionPerms = computed(() => employees.catalog.filter((i) => i.group === 'action'))

const emptyDepartmentScopeWarn = computed(
  () => roleEditorOpen.value && scopeMode.value === 'departments' && !roleDepartmentIds.value.length,
)

onMounted(() => {
  void employees.fetchRoles()
})

function scopeOf(role: AccessRole): ScopeMode {
  if (role.ownOnly) return 'own'
  return role.allDepartments ? 'all' : 'departments'
}

function openCreateRole(source?: AccessRole) {
  editingRoleId.value = null
  roleName.value = source ? `${source.name} (копия)` : ''
  rolePerms.value = source
    ? [...source.permissions]
    : ['section.chats', 'section.appeals', 'section.knowledge', 'action.write']
  scopeMode.value = source ? scopeOf(source) : 'all'
  roleDepartmentIds.value = source ? [...source.departmentIds] : []
  employees.error = ''
  roleEditorOpen.value = true
}

function openEditRole(role: AccessRole) {
  if (role.isSystem) return
  editingRoleId.value = role.id
  roleName.value = role.name
  rolePerms.value = [...role.permissions]
  scopeMode.value = scopeOf(role)
  roleDepartmentIds.value = [...role.departmentIds]
  employees.error = ''
  roleEditorOpen.value = true
}

function setScope(mode: ScopeMode) {
  scopeMode.value = mode
  if (mode !== 'departments') roleDepartmentIds.value = []
}

function togglePerm(code: PermissionCode) {
  if (rolePerms.value.includes(code)) {
    rolePerms.value = rolePerms.value.filter((c) => c !== code)
  } else {
    rolePerms.value = [...rolePerms.value, code]
  }
}

function toggleDepartment(id: number) {
  if (roleDepartmentIds.value.includes(id)) {
    roleDepartmentIds.value = roleDepartmentIds.value.filter((x) => x !== id)
  } else {
    roleDepartmentIds.value = [...roleDepartmentIds.value, id]
  }
}

function departmentNames(ids: number[]) {
  return ids
    .map((id) => employees.departments.find((d) => d.id === id)?.name)
    .filter(Boolean)
    .join(', ')
}

function scopeLabel(role: AccessRole) {
  if (role.ownOnly) return 'только свои'
  if (role.allDepartments) return 'все отделы'
  const names = departmentNames(role.departmentIds)
  return names || 'отделы не выбраны'
}

async function saveRole() {
  if (!roleName.value.trim()) return
  if (scopeMode.value === 'departments' && !roleDepartmentIds.value.length) {
    employees.error = 'Выберите хотя бы один отдел'
    return
  }
  roleSaving.value = true
  const ok = await employees.saveRole({
    id: editingRoleId.value ?? undefined,
    name: roleName.value.trim(),
    permissions: rolePerms.value,
    allDepartments: scopeMode.value !== 'departments',
    ownOnly: scopeMode.value === 'own',
    departmentIds: roleDepartmentIds.value,
  })
  roleSaving.value = false
  if (ok) {
    roleEditorOpen.value = false
    await employees.fetchRoles()
  }
}
</script>

<template>
  <div class="h-full overflow-auto p-6">
    <p v-if="employees.error" class="mb-3 text-sm text-danger">{{ employees.error }}</p>

    <div class="mb-4 flex items-end justify-between gap-3">
      <p class="max-w-2xl text-xs text-muted">
        Роль задаёт, что сотрудник видит: разделы, действия и область данных.
        Системные роли заблокированы: «Наблюдатель» видит всю компанию, а наблюдатель
        по отделу — это его копия с выбранными отделами.
      </p>
      <button
        type="button"
        class="shrink-0 rounded-xl bg-brand px-4 py-2 text-sm font-semibold text-white"
        @click="openCreateRole()"
      >
        Создать роль
      </button>
    </div>

    <div class="grid gap-3 md:grid-cols-2">
      <article
        v-for="r in employees.roles"
        :key="r.id"
        class="rounded-2xl border border-line bg-panel p-4"
      >
        <div class="mb-2 flex items-start justify-between gap-2">
          <div>
            <h3 class="flex items-center gap-1.5 text-sm font-semibold">
              {{ r.name }}
              <Lock v-if="r.isSystem" class="size-3.5 text-muted" title="Системная роль" />
            </h3>
            <p class="text-[11px] text-muted">
              {{ r.isSystem ? 'Системная · только копия' : 'Пользовательская' }}
              · видит: {{ scopeLabel(r) }}
              · {{ r.usersCount }} сотр.
            </p>
          </div>
          <div class="flex gap-2">
            <button
              v-if="!r.isSystem"
              type="button"
              class="rounded-lg border border-line px-2 py-1 text-xs"
              @click="openEditRole(r)"
            >
              Изменить
            </button>
            <button
              type="button"
              class="rounded-lg border border-line px-2 py-1 text-xs"
              @click="openCreateRole(r)"
            >
              Копия
            </button>
            <button
              v-if="!r.isSystem"
              type="button"
              class="rounded-lg border border-line px-2 py-1 text-xs text-danger"
              @click="employees.removeRole(r.id)"
            >
              Удалить
            </button>
          </div>
        </div>
        <div class="flex flex-wrap gap-1.5">
          <span
            v-for="p in r.permissions"
            :key="p"
            class="rounded bg-surface px-1.5 py-0.5 text-[10px] text-muted"
          >
            {{ employees.catalog.find((c) => c.code === p)?.label ?? p }}
          </span>
        </div>
      </article>
    </div>

    <div
      v-if="roleEditorOpen"
      class="fixed inset-0 z-40 flex items-center justify-center bg-black/40 p-4"
      @click.self="roleEditorOpen = false"
    >
      <div class="max-h-[90vh] w-full max-w-lg overflow-auto rounded-2xl border border-line bg-panel p-5 shadow-xl">
        <h3 class="mb-3 text-sm font-semibold">
          {{ editingRoleId ? 'Редактировать роль' : 'Новая роль' }}
        </h3>
        <input
          v-model="roleName"
          placeholder="Название"
          class="mb-3 w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm outline-none"
        />

        <div class="mb-3 rounded-xl border border-line bg-surface p-3">
          <div class="mb-1 text-xs font-semibold text-muted">Область данных</div>
          <p class="mb-2 text-[11px] text-muted">
            Чаты, обращения, клиенты и база знаний видны по этой области.
            Каналы отделов подключаются автоматически.
          </p>
          <label class="mb-1.5 flex items-start gap-2 text-sm">
            <input
              type="radio"
              :checked="scopeMode === 'all'"
              class="mt-0.5"
              @change="setScope('all')"
            />
            <span>Все отделы<span class="block text-[11px] text-muted">Полный доступ ко всем данным</span></span>
          </label>
          <label class="mb-1.5 flex items-start gap-2 text-sm">
            <input
              type="radio"
              :checked="scopeMode === 'departments'"
              class="mt-0.5"
              @change="setScope('departments')"
            />
            <span>Выбранные отделы<span class="block text-[11px] text-muted">Например, только «Отдел продаж»</span></span>
          </label>
          <div v-if="scopeMode === 'departments'" class="mb-2 flex flex-wrap gap-2 pl-6">
            <label
              v-for="d in employees.departments"
              :key="d.id"
              class="inline-flex items-center gap-1.5 rounded-lg border border-line bg-panel px-2.5 py-1.5 text-xs"
            >
              <input
                type="checkbox"
                :checked="roleDepartmentIds.includes(d.id)"
                @change="toggleDepartment(d.id)"
              />
              {{ d.name }}
            </label>
            <span v-if="!employees.departments.length" class="text-xs text-muted">Нет отделов</span>
          </div>
          <label class="flex items-start gap-2 text-sm">
            <input
              type="radio"
              :checked="scopeMode === 'own'"
              class="mt-0.5"
              @change="setScope('own')"
            />
            <span>
              Только свои
              <span class="block text-[11px] text-muted">
                Видит только назначенные ему чаты, обращения и клиентов
              </span>
            </span>
          </label>
          <p v-if="emptyDepartmentScopeWarn" class="mt-2 text-xs text-danger">
            Выберите хотя бы один отдел — иначе роль не увидит данных.
          </p>
        </div>

        <div class="mb-3">
          <div class="mb-1 text-xs font-semibold text-muted">Разделы</div>
          <p class="mb-2 text-[11px] text-muted">Доступ к экранам CRM (чтение).</p>
          <div class="grid gap-1.5 sm:grid-cols-2">
            <label
              v-for="item in sectionPerms"
              :key="item.code"
              class="flex items-center gap-2 text-sm"
            >
              <input
                type="checkbox"
                :checked="rolePerms.includes(item.code)"
                @change="togglePerm(item.code)"
              />
              {{ item.label }}
            </label>
          </div>
        </div>

        <div class="mb-4">
          <div class="mb-1 text-xs font-semibold text-muted">Действия</div>
          <p class="mb-2 text-[11px] text-muted">Что сотрудник может менять, кроме просмотра.</p>
          <div class="grid gap-1.5 sm:grid-cols-2">
            <label
              v-for="item in actionPerms"
              :key="item.code"
              class="flex items-center gap-2 text-sm"
            >
              <input
                type="checkbox"
                :checked="rolePerms.includes(item.code)"
                @change="togglePerm(item.code)"
              />
              {{ item.label }}
            </label>
          </div>
        </div>

        <div class="flex justify-end gap-2">
          <button
            type="button"
            class="rounded-xl border border-line px-3 py-2 text-sm"
            @click="roleEditorOpen = false"
          >
            Отмена
          </button>
          <button
            type="button"
            class="rounded-xl bg-brand px-3 py-2 text-sm font-semibold text-white disabled:opacity-50"
            :disabled="roleSaving"
            @click="saveRole"
          >
            Сохранить
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
