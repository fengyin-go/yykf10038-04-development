<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-if="isLinkedModule"
              class="link"
              type="button"
              :data-testid="`detail-${row.id}`"
              @click="openDetail(row)"
            >
              查看{{ linkedLabel }}
            </button>
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="detailRow" class="modal-backdrop" data-testid="detail-modal">
      <div class="modal detail-modal">
        <header class="detail-head">
          <h3>{{ meta.entity }}详情 · {{ detailRow.id }}</h3>
          <button class="link" type="button" data-testid="close-detail" @click="detailRow = null">关闭</button>
        </header>

        <template v-if="meta.key === 'tourism'">
          <p class="detail-line">
            有效入区许可：<strong data-testid="detail-permit-count">{{ detailRow.有效许可数 ?? 0 }}</strong> 条
          </p>
          <table class="data-table">
            <thead><tr><th>许可编号</th><th>片区</th><th>名额</th><th>状态</th><th>签发时间</th></tr></thead>
            <tbody>
              <tr v-for="permit in asList(detailRow.入区许可)" :key="String(permit.编号)">
                <td>{{ permit.编号 }}</td>
                <td>{{ permit.片区 }}</td>
                <td>{{ permit.名额数 }}</td>
                <td>{{ permit.状态 }}</td>
                <td>{{ permit.签发时间 }}</td>
              </tr>
              <tr v-if="!asList(detailRow.入区许可).length">
                <td colspan="5" class="empty-state">尚未关联入区许可，可到到访办理台办理</td>
              </tr>
            </tbody>
          </table>
          <p class="detail-line">
            关联预约：
            <template v-if="asList(detailRow.预约列表).length">
              <span v-for="reservation in asList(detailRow.预约列表)" :key="String(reservation.编号)" class="pill">
                {{ reservation.编号 }}（{{ reservation.片区名称 }}，签到 {{ reservation.签到人数 }} 人）
              </span>
            </template>
            <span v-else>当日无对应预约</span>
          </p>
          <p class="detail-line">
            签到：{{ detailRow.可签到 ? '可办理' : '所在片区已关闭' }}；
            转至开放片区：{{ detailRow.可转区 ? '可办理' : '暂无可转片区' }}
          </p>
          <p class="detail-line">
            <RouterLink to="/visit-desk" class="link">到访办理台办理签到或转区</RouterLink>
          </p>
        </template>

        <template v-else>
          <p class="detail-line">
            缩区执行：<strong data-testid="detail-execution">{{ detailRow.缩区执行状态 ?? detailRow.执行状态 ?? '未关闭' }}</strong>
          </p>
          <h4>最终去向</h4>
          <table class="data-table">
            <thead><tr><th>姓名</th><th>状态</th><th>位置</th><th>最终去向</th></tr></thead>
            <tbody>
              <tr v-for="row in asList(detailRow.最终去向)" :key="String(row.访客id)">
                <td>{{ row.姓名 }}</td>
                <td>{{ row.状态 }}</td>
                <td>{{ row.位置 || '—' }}</td>
                <td>{{ row.最终去向 }}</td>
              </tr>
              <tr v-if="!asList(detailRow.最终去向).length">
                <td colspan="4" class="empty-state">暂无可核对的最终去向</td>
              </tr>
            </tbody>
          </table>
          <h4>接应清单</h4>
          <table class="data-table">
            <thead><tr><th>接应单</th><th>位置</th><th>访客</th><th>签放结果</th><th>接应状态</th></tr></thead>
            <tbody>
              <tr v-for="row in asList(detailRow.接应清单)" :key="String(row.编号)">
                <td>{{ row.编号 }}</td>
                <td>{{ row.位置 }}</td>
                <td>{{ asList(row.访客).join('、') }}</td>
                <td>{{ row.签放结果 }}</td>
                <td>{{ row.接应状态 }}</td>
              </tr>
              <tr v-if="!asList(detailRow.接应清单).length">
                <td colspan="5" class="empty-state">暂无接应单，值守员无需接应</td>
              </tr>
            </tbody>
          </table>
        </template>
      </div>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  getEntry,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const isLinkedModule = meta.key === 'tourism' || meta.key === 'community'
const linkedLabel = meta.key === 'tourism' ? '入区许可' : '最终去向'
const detailRow = ref<Record<string, any> | null>(null)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

function asList(value: unknown): Record<string, any>[] {
  return Array.isArray(value) ? (value as Record<string, any>[]) : []
}

async function openDetail(row: EntryRow) {
  errorMessage.value = ''
  try {
    detailRow.value = await getEntry(meta.key, Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '详情读取失败'
  }
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
