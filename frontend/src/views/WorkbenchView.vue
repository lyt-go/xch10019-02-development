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

    <p v-if="receiptNotice" class="receipt-banner" data-testid="receipt-notice" role="status">
      {{ receiptNotice }}
    </p>

    <div class="table-scroll"><table class="data-table">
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
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="meta.card"
              class="link"
              type="button"
              :data-testid="`card-${row.id}`"
              @click="openCard(row)"
            >
              {{ meta.card.label }}
            </button>
            <button
              v-if="meta.key === 'tracking_device'"
              class="link"
              type="button"
              :data-testid="`receipt-${row.id}`"
              @click="openDeviceReceipt(row)"
            >
              回收回执
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="actionForm" class="modal-backdrop" data-testid="action-modal">
      <form class="modal" @submit.prevent="submitActionForm">
        <h3>{{ actionForm.action }} · {{ meta.entity }} {{ actionForm.row.id }}</h3>
        <p class="page-desc">交接待办项圈必须属于本档案的救护对象；留空项圈编号则按原口径直接放归。</p>
        <label v-for="field in actionForm.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="actionForm.values[field]" :data-testid="`action-field-${field}`" :required="field === '交接人' && !!actionForm.values['项圈编号']" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="actionForm = null">取消</button>
          <button class="btn primary" data-testid="submit-action" type="submit" :disabled="acting">
            {{ acting ? '提交中…' : '确认' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="cardView" class="modal-backdrop" data-testid="card-modal">
      <div class="modal card-modal">
        <h3>{{ cardView.cardNo || `放归交接卡 · ${cardView.rescueNo}` }}</h3>
        <dl class="card-grid" data-testid="card-detail">
          <div><dt>救护档案编号</dt><dd data-testid="card-rescue-no">{{ cardView.rescueNo }}</dd></div>
          <div><dt>救护对象</dt><dd>{{ cardView.individual }}</dd></div>
          <div><dt>救护日期</dt><dd data-testid="card-rescue-date">{{ cardView.rescueDate || '—' }}</dd></div>
          <div><dt>救护措施</dt><dd data-testid="card-measures">{{ cardView.measures || '—' }}</dd></div>
          <div><dt>交接项圈</dt><dd>{{ cardView.device || '—' }}</dd></div>
          <div><dt>交接状态</dt><dd data-testid="card-status">{{ cardView.status }}</dd></div>
        </dl>
        <section class="receipt-box" data-testid="card-receipt">
          <h4>交接回执</h4>
          <p>{{ cardView.receipt.message }}</p>
          <p>
            <strong>能否带原设备出发：</strong>
            <span data-testid="card-can-take">{{ cardView.receipt.canTakeDevice ? '可以' : '不可以' }}</span>
          </p>
          <p><strong>下一步：</strong>{{ cardView.receipt.nextStep }}</p>
          <p v-if="cardView.receipt.recall">
            <strong>回收回执：</strong>
            {{ cardView.receipt.recall.status }} ·
            <span data-testid="card-recall-expected">{{ cardView.receipt.recall.expectedAt || '—' }}</span>
            <template v-if="cardView.receipt.recall.blockedBy">（{{ cardView.receipt.recall.blockedBy }}）</template>
          </p>
          <p v-if="cardView.receipt.effectiveWear">
            <strong>生效佩戴：</strong>
            救护档案 {{ cardView.receipt.effectiveWear.rescueNo }} · {{ cardView.receipt.effectiveWear.individual }}
          </p>
        </section>
        <div class="page-actions">
          <button class="btn" type="button" @click="cardView = null">关闭</button>
        </div>
      </div>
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
  listEntries,
  loadDeviceReceipt,
  loadHandoverCard,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { DeviceReceipt } from '@/api/backend-service'
import type { EntryRow, HandoverCard } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const receiptNotice = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const acting = ref(false)
const actionForm = ref<{
  action: string
  row: EntryRow
  fields: string[]
  values: Record<string, string>
} | null>(null)
const cardView = ref<HandoverCard | null>(null)

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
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
  const fields = meta.actionForms?.[action] ?? []
  if (fields.length) {
    actionForm.value = {
      action,
      row,
      fields,
      values: Object.fromEntries(fields.map((field) => [field, ''])),
    }
    return
  }
  await performAction(action, row, {})
}

async function submitActionForm() {
  if (!actionForm.value) return
  await performAction(actionForm.value.action, actionForm.value.row, actionForm.value.values)
}

async function performAction(action: string, row: EntryRow, values: Record<string, string>) {
  acting.value = true
  errorMessage.value = ''
  receiptNotice.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action, values)
    const receipt = result.receipt as
      | { message?: string; canTakeDevice?: boolean; recall?: { expectedAt?: string | null } }
      | undefined
    if (!result.ok) throw new Error(result.message)
    actionForm.value = null
    // 回执写进提示条，让救护员从回执得知能否带原设备出发、回收何时办完。
    const extra = receipt?.recall?.expectedAt ? `（回收预计：${receipt.recall.expectedAt}）` : ''
    receiptNotice.value = `${result.message}${extra}`
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  } finally {
    acting.value = false
  }
}

async function openCard(row: EntryRow) {
  errorMessage.value = ''
  try {
    cardView.value = await loadHandoverCard(Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交接卡读取失败'
  }
}

async function openDeviceReceipt(row: EntryRow) {
  errorMessage.value = ''
  try {
    const receipt: DeviceReceipt = await loadDeviceReceipt(Number(row.id))
    receiptNotice.value = `设备 ${receipt.deviceNo} · 救护档案 ${receipt.rescueNo || '—'} · 回收 ${receipt.status}` +
      (receipt.expectedAt ? `，预计 ${receipt.expectedAt}` : '') +
      (receipt.blockedBy ? `（${receipt.blockedBy}）` : '')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '回收回执读取失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
