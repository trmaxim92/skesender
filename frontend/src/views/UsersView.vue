<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Pencil, Trash2 } from 'lucide-vue-next'
import Modal from '@/components/ui/Modal.vue'
import { useAuthStore } from '@/stores/auth'
import { useEmployeesStore } from '@/stores/employees'
import type { User } from '@/types'

const auth = useAuthStore()
const employees = useEmployeesStore()
const canManageUsers = computed(() => auth.can('action.manage_users'))

const name = ref('')
const email = ref('')
const password = ref('demo')
const accessRoleId = ref<number | null>(null)
const saving = ref(false)

const editOpen = ref(false)
const editSaving = ref(false)
const editing = ref<User | null>(null)
const editName = ref('')
const editEmail = ref('')
const editPassword = ref('')
const editRoleId = ref<number | null>(null)
const editActive = ref(true)

const deleteOpen = ref(false)
const deleteUser = ref<User | null>(null)
const deleteBusy = ref(false)
const deleteError = ref('')

onMounted(async () => {
  await Promise.all([employees.fetchEmployees(), employees.fetchRoles()])
  if (!accessRoleId.value && employees.roles.length) {
    const op = employees.roles.find((r) => r.slug === 'operator') ?? employees.roles[0]
    accessRoleId.value = op.id
  }
})

async function add() {
  if (!name.value.trim() || !email.value.trim() || !password.value || !accessRoleId.value) return
  saving.value = true
  const ok = await employees.addEmployee({
    name: name.value.trim(),
    email: email.value.trim(),
    password: password.value,
    accessRoleId: accessRoleId.value,
  })
  saving.value = false
  if (!ok) return
  name.value = ''
  email.value = ''
  password.value = 'demo'
}

function openEdit(user: User) {
  editing.value = user
  editName.value = user.name
  editEmail.value = user.email
  editPassword.value = ''
  editRoleId.value = user.accessRoleId ?? null
  editActive.value = user.isActive !== false
  editOpen.value = true
  employees.error = ''
}

function closeEdit() {
  editOpen.value = false
  editing.value = null
  editPassword.value = ''
}

async function saveEdit() {
  if (!editing.value || !editName.value.trim() || !editEmail.value.trim() || !editRoleId.value) return
  editSaving.value = true
  const payload: {
    name: string
    email: string
    accessRoleId: number
    isActive: boolean
    password?: string
  } = {
    name: editName.value.trim(),
    email: editEmail.value.trim(),
    accessRoleId: editRoleId.value,
    isActive: editActive.value,
  }
  if (editPassword.value.trim()) {
    payload.password = editPassword.value.trim()
  }
  const ok = await employees.updateEmployee(editing.value.id, payload)
  editSaving.value = false
  if (!ok) return
  closeEdit()
}

function openDelete(user: User) {
  if (user.id === auth.user?.id) return
  deleteUser.value = user
  deleteError.value = ''
  deleteOpen.value = true
}

function closeDelete() {
  if (deleteBusy.value) return
  deleteOpen.value = false
  deleteUser.value = null
  deleteError.value = ''
}

async function confirmDelete() {
  if (!deleteUser.value) return
  deleteBusy.value = true
  deleteError.value = ''
  employees.error = ''
  const ok = await employees.removeEmployee(deleteUser.value.id)
  deleteBusy.value = false
  if (!ok) {
    deleteError.value = employees.error || 'Не удалось удалить'
    return
  }
  deleteOpen.value = false
  deleteUser.value = null
}

function roleScopeLabel(user: { accessRoleId?: number | null }) {
  const role = employees.roles.find((r) => r.id === user.accessRoleId)
  if (!role) return '—'
  if (role.ownOnly) return 'Только свои'
  if (role.allDepartments) return 'Все отделы'
  if (!role.departmentIds?.length) return 'Отделы роли не заданы'
  return role.departmentIds
    .map((id) => employees.departments.find((d) => d.id === id)?.name)
    .filter(Boolean)
    .join(', ')
}
</script>

<template>
  <div class="h-full overflow-auto p-4 md:p-6">
    <p v-if="employees.error" class="mb-3 text-sm text-danger">{{ employees.error }}</p>

    <div v-if="canManageUsers" class="mb-6 max-w-5xl rounded-2xl border border-line bg-panel p-4">
      <h2 class="mb-3 text-sm font-semibold">Добавить пользователя</h2>
      <form class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" @submit.prevent="add">
        <input
          v-model="name"
          required
          placeholder="Имя"
          class="rounded-xl border border-line bg-surface px-3 py-2 text-sm outline-none ring-brand focus:ring-2"
        />
        <input
          v-model="email"
          required
          type="email"
          placeholder="Email"
          class="rounded-xl border border-line bg-surface px-3 py-2 text-sm outline-none ring-brand focus:ring-2"
        />
        <input
          v-model="password"
          required
          type="password"
          placeholder="Пароль"
          class="rounded-xl border border-line bg-surface px-3 py-2 text-sm outline-none ring-brand focus:ring-2"
        />
        <select
          v-model.number="accessRoleId"
          class="rounded-xl border border-line bg-surface px-3 py-2 text-sm outline-none"
        >
          <option v-for="r in employees.roles" :key="r.id" :value="r.id">{{ r.name }}</option>
        </select>
        <button
          type="submit"
          class="rounded-xl bg-brand px-3 py-2 text-sm font-semibold text-white disabled:opacity-50"
          :disabled="saving"
        >
          {{ saving ? '…' : 'Добавить' }}
        </button>
      </form>
      <p class="mt-3 text-[11px] text-muted">
        Что видит сотрудник и в каких отделах он числится — задаётся ролью
        (настройки → роли). Отдельные галочки отделов у сотрудника больше не нужны.
      </p>
    </div>

    <div class="overflow-x-auto rounded-2xl border border-line bg-panel">
      <p v-if="employees.loading" class="p-4 text-sm text-muted">Загрузка…</p>
      <table v-else class="w-full min-w-[640px] text-left text-sm">
        <thead class="border-b border-line bg-surface text-xs uppercase tracking-wide text-muted">
          <tr>
            <th class="px-4 py-3 font-semibold">Имя</th>
            <th class="px-4 py-3 font-semibold">Email</th>
            <th class="px-4 py-3 font-semibold">Роль</th>
            <th class="px-4 py-3 font-semibold">Доступ (из роли)</th>
            <th class="px-4 py-3 font-semibold">Статус</th>
            <th class="w-24 px-2 py-3" />
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="e in employees.employees"
            :key="e.id"
            class="border-b border-line align-top last:border-0"
            :class="e.isActive === false ? 'opacity-60' : ''"
          >
            <td class="px-4 py-3 font-medium">{{ e.name }}</td>
            <td class="px-4 py-3 font-mono text-xs text-muted">{{ e.email }}</td>
            <td class="px-4 py-3">
              {{ employees.roles.find((r) => r.id === e.accessRoleId)?.name || e.roleName || e.role }}
            </td>
            <td class="px-4 py-3 text-xs text-muted">{{ roleScopeLabel(e) }}</td>
            <td class="px-4 py-3">
              <span
                class="rounded-full px-2 py-0.5 text-[11px] font-semibold"
                :class="
                  e.isActive === false
                    ? 'bg-muted/15 text-muted'
                    : 'bg-ok/15 text-ok'
                "
              >
                {{ e.isActive === false ? 'Выкл.' : 'Активен' }}
              </span>
            </td>
            <td class="px-2 py-3">
              <div v-if="canManageUsers" class="flex items-center gap-1">
                <button
                  type="button"
                  class="inline-flex size-8 items-center justify-center rounded-lg border border-line text-muted transition hover:border-brand/40 hover:bg-brand-soft hover:text-brand"
                  title="Редактировать"
                  @click="openEdit(e)"
                >
                  <Pencil class="size-3.5" />
                </button>
                <button
                  v-if="e.id !== auth.user?.id"
                  type="button"
                  class="inline-flex size-8 items-center justify-center rounded-lg border border-line text-muted transition hover:border-danger/40 hover:bg-danger/10 hover:text-danger"
                  title="Удалить"
                  @click="openDelete(e)"
                >
                  <Trash2 class="size-3.5" />
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <Modal v-if="editOpen && editing" title="Редактировать пользователя" @close="closeEdit">
      <form class="space-y-4" @submit.prevent="saveEdit">
        <label class="block">
          <span class="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-muted">Имя</span>
          <input
            v-model="editName"
            required
            class="w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm outline-none ring-brand focus:ring-2"
          />
        </label>
        <label class="block">
          <span class="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-muted">Email</span>
          <input
            v-model="editEmail"
            required
            type="email"
            class="w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm outline-none ring-brand focus:ring-2"
          />
        </label>
        <label class="block">
          <span class="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-muted">
            Новый пароль
          </span>
          <input
            v-model="editPassword"
            type="password"
            placeholder="Оставьте пустым, чтобы не менять"
            minlength="4"
            class="w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm outline-none ring-brand focus:ring-2"
          />
        </label>
        <label class="block">
          <span class="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-muted">Роль</span>
          <select
            v-model.number="editRoleId"
            required
            class="w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm outline-none"
          >
            <option v-for="r in employees.roles" :key="r.id" :value="r.id">{{ r.name }}</option>
          </select>
        </label>
        <div class="rounded-xl border border-line bg-surface p-3 text-[11px] text-muted">
          Видимость чатов и отдел сотрудника определяются ролью. Чтобы изменить их —
          отредактируйте роль в разделе «Роли».
        </div>
        <label class="inline-flex cursor-pointer items-center gap-2 text-sm">
          <input v-model="editActive" type="checkbox" class="size-4 rounded border-line" />
          Активен
        </label>
        <div class="flex justify-end gap-2 pt-2">
          <button
            type="button"
            class="rounded-xl border border-line px-4 py-2 text-sm font-semibold text-muted transition hover:bg-surface"
            @click="closeEdit"
          >
            Отмена
          </button>
          <button
            type="submit"
            class="rounded-xl bg-brand px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
            :disabled="editSaving"
          >
            {{ editSaving ? '…' : 'Сохранить' }}
          </button>
        </div>
      </form>
    </Modal>

    <Modal v-if="deleteOpen && deleteUser" title="Удалить пользователя?" @close="closeDelete">
      <div class="space-y-4">
        <p class="text-sm text-muted">
          Пользователь
          <span class="font-semibold text-ink">{{ deleteUser.name }}</span>
          <span class="font-mono text-xs"> ({{ deleteUser.email }})</span>
          будет удалён безвозвратно. История чатов сохранится.
        </p>
        <p v-if="deleteError" class="text-sm text-danger">{{ deleteError }}</p>
        <div class="flex justify-end gap-2">
          <button
            type="button"
            class="rounded-xl border border-line px-4 py-2 text-sm font-semibold text-muted transition hover:bg-surface"
            :disabled="deleteBusy"
            @click="closeDelete"
          >
            Отмена
          </button>
          <button
            type="button"
            class="rounded-xl bg-danger px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
            :disabled="deleteBusy"
            @click="confirmDelete"
          >
            {{ deleteBusy ? '…' : 'Удалить' }}
          </button>
        </div>
      </div>
    </Modal>
  </div>
</template>
