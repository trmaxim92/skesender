import { defineStore } from 'pinia'
import { ref } from 'vue'
import {
  createRoleRequest,
  createUserRequest,
  deleteRoleRequest,
  deleteUserRequest,
  listPermissionCatalogRequest,
  listRolesRequest,
  listUsersRequest,
  mapApiRole,
  mapApiUser,
  mapPermissionCatalog,
  updateRoleRequest,
  updateUserRequest,
} from '@/api/cabinet'
import { listDepartmentsRequest, mapDepartment } from '@/api/settings'
import { ApiError } from '@/api/client'
import type { AccessRole, Department, PermissionCatalogItem, PermissionCode, User } from '@/types'

export const useEmployeesStore = defineStore('employees', () => {
  const employees = ref<User[]>([])
  const roles = ref<AccessRole[]>([])
  const catalog = ref<PermissionCatalogItem[]>([])
  const departments = ref<Department[]>([])
  const loading = ref(false)
  const error = ref('')

  async function fetchEmployees() {
    loading.value = true
    error.value = ''
    try {
      const list = await listUsersRequest(true)
      employees.value = list.map(mapApiUser)
    } catch (e) {
      error.value = e instanceof ApiError ? e.detail : 'Не удалось загрузить сотрудников'
    } finally {
      loading.value = false
    }
  }

  async function fetchRoles() {
    try {
      const [roleList, permList, deptList] = await Promise.all([
        listRolesRequest(),
        listPermissionCatalogRequest(),
        listDepartmentsRequest(),
      ])
      roles.value = roleList.map(mapApiRole)
      catalog.value = mapPermissionCatalog(permList)
      departments.value = deptList.map(mapDepartment)
    } catch (e) {
      error.value = e instanceof ApiError ? e.detail : 'Не удалось загрузить роли'
    }
  }

  async function addEmployee(payload: {
    name: string
    email: string
    password: string
    accessRoleId: number
  }) {
    try {
      const created = await createUserRequest({
        name: payload.name,
        email: payload.email,
        password: payload.password,
        access_role_id: payload.accessRoleId,
      })
      employees.value.push(mapApiUser(created))
      return true
    } catch (e) {
      error.value = e instanceof ApiError ? e.detail : 'Не удалось добавить'
      return false
    }
  }

  async function updateEmployee(
    id: number,
    payload: {
      accessRoleId?: number
      isActive?: boolean
      name?: string
      email?: string
      password?: string
    },
  ) {
    try {
      const updated = await updateUserRequest(id, {
        name: payload.name,
        email: payload.email,
        password: payload.password,
        access_role_id: payload.accessRoleId,
        is_active: payload.isActive,
      })
      const mapped = mapApiUser(updated)
      const idx = employees.value.findIndex((x) => x.id === id)
      if (idx >= 0) employees.value[idx] = mapped
      else employees.value.push(mapped)
      return true
    } catch (e) {
      error.value = e instanceof ApiError ? e.detail : 'Не удалось обновить'
      await fetchEmployees()
      return false
    }
  }

  async function removeEmployee(id: number) {
    try {
      await deleteUserRequest(id)
      employees.value = employees.value.filter((x) => x.id !== id)
      return true
    } catch (e) {
      error.value = e instanceof ApiError ? e.detail : 'Не удалось удалить'
      return false
    }
  }

  async function saveRole(payload: {
    id?: number
    name: string
    permissions: PermissionCode[]
    allDepartments: boolean
    ownOnly: boolean
    departmentIds?: number[]
  }) {
    try {
      if (payload.id) {
        const updated = await updateRoleRequest(payload.id, {
          name: payload.name,
          permissions: payload.permissions,
          all_departments: payload.allDepartments,
          own_only: payload.ownOnly,
          department_ids: payload.allDepartments ? [] : (payload.departmentIds ?? []),
        })
        const mapped = mapApiRole(updated)
        const idx = roles.value.findIndex((r) => r.id === mapped.id)
        if (idx >= 0) roles.value[idx] = mapped
        else roles.value.push(mapped)
      } else {
        const created = await createRoleRequest({
          name: payload.name,
          permissions: payload.permissions,
          all_departments: payload.allDepartments,
          own_only: payload.ownOnly,
          department_ids: payload.allDepartments ? [] : (payload.departmentIds ?? []),
        })
        roles.value.push(mapApiRole(created))
      }
      return true
    } catch (e) {
      error.value = e instanceof ApiError ? e.detail : 'Не удалось сохранить роль'
      return false
    }
  }

  async function removeRole(id: number) {
    try {
      await deleteRoleRequest(id)
      roles.value = roles.value.filter((r) => r.id !== id)
      return true
    } catch (e) {
      error.value = e instanceof ApiError ? e.detail : 'Не удалось удалить роль'
      return false
    }
  }

  return {
    employees,
    roles,
    catalog,
    departments,
    loading,
    error,
    fetchEmployees,
    fetchRoles,
    addEmployee,
    updateEmployee,
    removeEmployee,
    saveRole,
    removeRole,
  }
})
