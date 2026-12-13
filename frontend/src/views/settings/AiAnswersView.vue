<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { LoaderCircle, Plus, Save, Search, Trash2 } from 'lucide-vue-next'
import {
  createAiAnswer,
  deleteAiAnswer,
  listAiAnswers,
  updateAiAnswer,
  type ApiAiLearning,
} from '@/api/ai'
import { listDepartmentsRequest, mapDepartment } from '@/api/settings'
import { ApiError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import type { Department } from '@/types'

const auth = useAuthStore()
const canWrite = computed(() => auth.can('action.write'))

const AI_DEPARTMENT_KEY = 'skysender.ai.settings.department'
const departments = ref<Department[]>([])
const departmentId = ref<number | null>(null)
const selectedDepartmentName = computed(
  () => departments.value.find((d) => d.id === departmentId.value)?.name ?? '',
)

const items = ref<ApiAiLearning[]>([])
const drafts = ref<Record<number, { question: string; answer: string }>>({})
const search = ref('')
const loading = ref(false)
const busyId = ref<number | null>(null)
const creating = ref(false)
const newQuestion = ref('')
const newAnswer = ref('')
const error = ref('')
const ok = ref('')

const inputClass =
  'w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm outline-none ring-brand focus:ring-2 disabled:opacity-60'
const areaClass =
  'w-full resize-y rounded-xl border border-line bg-surface px-3 py-2 text-sm leading-relaxed outline-none ring-brand focus:ring-2 disabled:opacity-60'
const panelClass = 'rounded-2xl border border-line bg-panel p-4'
const btnPrimary =
  'inline-flex items-center gap-1.5 rounded-xl bg-brand px-3.5 py-2 text-sm font-semibold text-white disabled:opacity-50'
const btnGhost =
  'inline-flex items-center gap-1.5 rounded-xl border border-line bg-surface px-3 py-2 text-sm font-medium text-ink hover:bg-panel disabled:opacity-50'

const filtered = computed(() => {
  const needle = search.value.trim().toLowerCase()
  if (!needle) return items.value
  return items.value.filter(
    (i) =>
      i.user_question.toLowerCase().includes(needle) ||
      i.operator_answer.toLowerCase().includes(needle),
  )
})

const canCreate = computed(
  () =>
    canWrite.value &&
    !creating.value &&
    newQuestion.value.trim().length >= 3 &&
    newAnswer.value.trim().length >= 5,
)

function draftOf(item: ApiAiLearning) {
  return (
    drafts.value[item.id] ?? {
      question: item.user_question,
      answer: item.operator_answer,
    }
  )
}

function isDirty(item: ApiAiLearning) {
  const d = draftOf(item)
  return d.question !== item.user_question || d.answer !== item.operator_answer
}

function formatDate(value: string) {
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString('ru-RU')
}

function applyItems(rows: ApiAiLearning[]) {
  items.value = rows
  drafts.value = Object.fromEntries(
    rows.map((r) => [
      r.id,
      { question: r.user_question, answer: r.operator_answer },
    ]),
  )
}

async function loadAnswers() {
  if (departmentId.value == null) return
  loading.value = true
  error.value = ''
  try {
    const res = await listAiAnswers(departmentId.value)
    applyItems(res.items)
  } catch (e) {
    error.value = e instanceof ApiError ? e.detail : 'Не удалось загрузить базу ответов'
  } finally {
    loading.value = false
  }
}

async function loadDepartments() {
  departments.value = (await listDepartmentsRequest()).map(mapDepartment)
  if (departmentId.value == null && departments.value.length) {
    const saved = Number(window.localStorage.getItem(AI_DEPARTMENT_KEY) || '')
    const restored = departments.value.find((d) => d.id === saved)
    departmentId.value = restored?.id ?? departments.value[0].id
  }
}

onMounted(async () => {
  try {
    await loadDepartments()
    await loadAnswers()
  } catch (e) {
    error.value = e instanceof ApiError ? e.detail : 'Ошибка загрузки'
  }
})

watch(departmentId, (value) => {
  if (value == null) return
  window.localStorage.setItem(AI_DEPARTMENT_KEY, String(value))
  ok.value = ''
  void loadAnswers()
})

async function create() {
  if (!canCreate.value || departmentId.value == null) return
  creating.value = true
  error.value = ''
  ok.value = ''
  try {
    const row = await createAiAnswer(departmentId.value, {
      question: newQuestion.value.trim(),
      answer: newAnswer.value.trim(),
    })
    items.value = [row, ...items.value]
    drafts.value[row.id] = {
      question: row.user_question,
      answer: row.operator_answer,
    }
    newQuestion.value = ''
    newAnswer.value = ''
    ok.value = 'Ответ добавлен — ИИ уже может им пользоваться'
  } catch (e) {
    error.value = e instanceof ApiError ? e.detail : 'Не удалось добавить ответ'
  } finally {
    creating.value = false
  }
}

async function saveRow(item: ApiAiLearning) {
  if (!canWrite.value) return
  const d = draftOf(item)
  if (d.question.trim().length < 3 || d.answer.trim().length < 5) {
    error.value = 'Вопрос должен быть не короче 3 символов, ответ — 5'
    return
  }
  busyId.value = item.id
  error.value = ''
  ok.value = ''
  try {
    const updated = await updateAiAnswer(item.id, {
      question: d.question.trim(),
      answer: d.answer.trim(),
    })
    items.value = items.value.map((x) => (x.id === item.id ? updated : x))
    drafts.value[item.id] = {
      question: updated.user_question,
      answer: updated.operator_answer,
    }
    ok.value = 'Изменения сохранены'
  } catch (e) {
    error.value = e instanceof ApiError ? e.detail : 'Не удалось сохранить ответ'
  } finally {
    busyId.value = null
  }
}

async function removeRow(item: ApiAiLearning) {
  if (!canWrite.value) return
  if (!window.confirm('Удалить этот ответ из базы?')) return
  busyId.value = item.id
  error.value = ''
  ok.value = ''
  try {
    await deleteAiAnswer(item.id)
    items.value = items.value.filter((x) => x.id !== item.id)
    delete drafts.value[item.id]
    ok.value = 'Ответ удалён'
  } catch (e) {
    error.value = e instanceof ApiError ? e.detail : 'Не удалось удалить ответ'
  } finally {
    busyId.value = null
  }
}
</script>

<template>
  <div class="h-full overflow-auto p-4 md:p-6">
    <div class="mx-auto max-w-6xl space-y-4 pb-16">
      <div class="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 class="text-lg font-semibold tracking-tight">База ответов</h2>
          <p class="mt-1 max-w-2xl text-sm text-muted">
            Пишите вопрос так, как его задаёт водитель, — ИИ найдёт подходящий ответ и ответит
            своими словами. Здесь только ваши проверенные ответы, без статей базы знаний.
          </p>
        </div>
        <span
          class="rounded-full bg-brand/10 px-3 py-1 text-xs font-semibold text-brand"
          :title="`Отдел: ${selectedDepartmentName || '—'}`"
        >
          {{ items.length }} {{ items.length === 1 ? 'ответ' : 'ответов' }}
        </span>
      </div>

      <p v-if="error" class="text-sm text-danger">{{ error }}</p>
      <p v-if="ok" class="text-sm text-ok">{{ ok }}</p>

      <section :class="panelClass">
        <div class="grid gap-3 sm:grid-cols-[minmax(0,220px)_minmax(0,1fr)]">
          <label class="block">
            <span class="mb-1 block text-xs font-semibold text-muted">Отдел</span>
            <select
              v-model.number="departmentId"
              :class="inputClass"
              :disabled="loading || !departments.length"
            >
              <option v-for="d in departments" :key="d.id" :value="d.id">{{ d.name }}</option>
            </select>
          </label>
          <label class="block">
            <span class="mb-1 block text-xs font-semibold text-muted">Поиск по вопросам и ответам</span>
            <div class="relative">
              <Search class="pointer-events-none absolute left-3 top-2.5 size-4 text-muted" />
              <input
                v-model="search"
                :class="[inputClass, 'pl-9']"
                placeholder="Например: вывод денег, ОСАГО, заказы…"
              />
            </div>
          </label>
        </div>
      </section>

      <section :class="[panelClass, 'space-y-3']">
        <div class="flex items-center gap-2">
          <Plus class="size-4 text-brand" />
          <h3 class="text-sm font-semibold">Новый ответ</h3>
        </div>
        <div class="grid gap-3 sm:grid-cols-2">
          <label class="block">
            <span class="mb-1 block text-xs font-semibold text-muted">Вопрос водителя</span>
            <textarea
              v-model="newQuestion"
              rows="3"
              :class="areaClass"
              :disabled="!canWrite || creating"
              placeholder="Например: как вывести деньги?"
            />
          </label>
          <label class="block">
            <span class="mb-1 block text-xs font-semibold text-muted">Ответ</span>
            <textarea
              v-model="newAnswer"
              rows="3"
              :class="areaClass"
              :disabled="!canWrite || creating"
              placeholder="Например: в Яндекс Про откройте «Деньги» → «Баланс» и выведите на карту."
            />
          </label>
        </div>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <p class="text-[11px] text-muted">
            Добавляйте разные формулировки одного вопроса — так ИИ точнее узнаёт его.
          </p>
          <button type="button" :class="btnPrimary" :disabled="!canCreate" @click="create">
            <LoaderCircle v-if="creating" class="size-4 animate-spin" />
            <Plus v-else class="size-4" />
            Добавить ответ
          </button>
        </div>
      </section>

      <div
        v-if="items.length"
        class="hidden gap-3 px-1 text-xs font-semibold text-muted sm:grid sm:grid-cols-2"
      >
        <div>Вопрос водителя</div>
        <div>Ответ</div>
      </div>

      <p v-if="loading" class="text-sm text-muted">Загрузка…</p>

      <p
        v-else-if="!items.length"
        :class="[panelClass, 'text-sm text-muted']"
      >
        Пока нет ответов в этом отделе. Добавьте первый — и ИИ начнёт отвечать водителям по нему.
      </p>

      <p v-else-if="!filtered.length" :class="[panelClass, 'text-sm text-muted']">
        Ничего не найдено по запросу «{{ search.trim() }}».
      </p>

      <div
        v-for="item in filtered"
        :key="item.id"
        :class="[panelClass, 'space-y-3']"
      >
        <div class="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted">
          <span>№{{ item.id }} · добавлен {{ formatDate(item.created_at) }}</span>
          <div class="flex items-center gap-2">
            <button
              v-if="isDirty(item)"
              type="button"
              :class="btnPrimary"
              :disabled="!canWrite || busyId === item.id"
              @click="saveRow(item)"
            >
              <LoaderCircle v-if="busyId === item.id" class="size-4 animate-spin" />
              <Save v-else class="size-4" />
              Сохранить
            </button>
            <button
              type="button"
              :class="btnGhost"
              :disabled="!canWrite || busyId === item.id"
              @click="removeRow(item)"
            >
              <Trash2 class="size-4" />
              Удалить
            </button>
          </div>
        </div>
        <div class="grid gap-3 sm:grid-cols-2">
          <label class="block">
            <span class="mb-1 block text-xs font-semibold text-muted">Вопрос водителя</span>
            <textarea
              v-model="draftOf(item).question"
              rows="4"
              :class="areaClass"
              :disabled="!canWrite || busyId === item.id"
            />
          </label>
          <label class="block">
            <span class="mb-1 block text-xs font-semibold text-muted">Ответ</span>
            <textarea
              v-model="draftOf(item).answer"
              rows="4"
              :class="areaClass"
              :disabled="!canWrite || busyId === item.id"
            />
          </label>
        </div>
      </div>
    </div>
  </div>
</template>
