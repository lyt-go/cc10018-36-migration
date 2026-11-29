<template>
  <section class="page" data-module="red_tide_alert">
    <header class="page-head">
      <div>
        <h2>赤潮预警</h2>
        <p class="page-desc">
          事件按预警区划编号归属值班站点；旧发生海域文本保留可查，歧义记录标记待确认并先做归属核对。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="run-migration" type="button" @click="migrate">
          重新执行存量迁移
        </button>
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记赤潮记录
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出赤潮清单
        </button>
      </div>
    </header>

    <!-- 值班上下文：决定可处理的事件范围并用于跨区域校验 -->
    <div class="duty-bar filter-bar">
      <label class="filter-item">
        <span>值班站点</span>
        <select v-model="dutyStation" data-testid="duty-station" @change="reload">
          <option value="">未选择（不带值班范围提交）</option>
          <template v-for="zone in zones" :key="zone.code">
            <option v-for="code in zone.station_codes" :key="code" :value="code">
              {{ code }} · {{ zone.name }}
            </option>
          </template>
        </select>
      </label>
      <button class="btn" data-testid="load-scope" type="button" @click="loadScope">查看值班范围</button>
      <span v-if="scopeInfo" class="duty-info" data-testid="duty-scope-info">{{ scopeInfo }}</span>
    </div>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">赤潮总数</span>
        <strong class="stat-value">{{ total }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">活动事件</span>
        <strong class="stat-value">{{ activeCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">归属待确认</span>
        <strong class="stat-value text-warning">{{ pendingReviewCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已消散</span>
        <strong class="stat-value">{{ dissipatedCount }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label class="filter-item">
        <span>区划编号</span>
        <input v-model="filters['区划编号']" data-testid="filter-区划编号" placeholder="如 WARN-HH-01" />
      </label>
      <label class="filter-item">
        <span>发生海域/旧文本</span>
        <input v-model="keyword" data-testid="filter-keyword" placeholder="支持旧文本或区划编号回查" />
      </label>
      <label class="filter-item">
        <span>归属状态</span>
        <select v-model="attributionFilter" data-testid="filter-attribution">
          <option value="">全部</option>
          <option value="已确认">已确认</option>
          <option value="待确认">待确认</option>
        </select>
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div v-if="infoMessage" class="info-banner" data-testid="info-banner">{{ infoMessage }}</div>
    <div v-if="errorMessage" class="error-banner" data-testid="error-banner">{{ errorMessage }}</div>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="String(row.id)"
          :data-testid="`row-${row.id}`"
          :data-status="String(row.status)"
          :class="{ 'row-pending-review': row['归属状态'] === '待确认' }"
        >
          <td v-for="column in meta.fields" :key="column">
            <template v-if="column === '区划编号'">
              <span v-if="row[column]">{{ row[column] }}</span>
              <em v-else class="text-warning">待核对</em>
            </template>
            <template v-else-if="column === '归属状态'">
              <span :class="row[column] === '待确认' ? 'tag tag-warning' : 'tag tag-ok'">
                {{ row[column] }}
              </span>
            </template>
            <template v-else>
              {{ row[column] ?? '—' }}
            </template>
          </td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <template v-if="row['归属状态'] === '待确认'">
              <button
                class="link"
                type="button"
                :data-testid="`attrib-${row.id}`"
                @click="openAttribution(row)"
              >
                归属核对
              </button>
            </template>
            <button
              v-for="action in availableActions(row)"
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
            暂无赤潮记录，可先登记并指定明确管辖区划
          </td>
        </tr>
      </tbody>
    </table>

    <!-- 登记弹窗：区划编号为必填，海域文本可选且保留旧文本兼容 -->
    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记赤潮记录</h3>
        <label class="create-field">
          <span>区划编号（必填，明确管辖区）</span>
          <select v-model="createValues['区划编号']" data-testid="create-区划编号" required>
            <option value="" disabled>请选择预警区划</option>
            <option v-for="zone in zones" :key="zone.code" :value="zone.code">
              {{ zone.code }} · {{ zone.name }}
            </option>
          </select>
        </label>
        <label class="create-field">
          <span>发生海域（可留旧文本，留空回退区划名称）</span>
          <input v-model="createValues['发生海域']" data-testid="create-发生海域" />
        </label>
        <label v-for="field in textFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="isRequired(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 归属核对弹窗：把待确认事件明确落到一个区划 -->
    <div v-if="attributionTarget" class="modal-backdrop" data-testid="attribution-modal">
      <form class="modal" @submit.prevent="submitAttribution">
        <h3>归属核对 · 赤潮记录 {{ attributionTarget.id }}</h3>
        <p class="page-desc">
          原发生海域文本「{{ attributionTarget['原发生海域'] || attributionTarget['发生海域'] }}」存在歧义，
          候选区划：{{ asStringList(attributionTarget['归属候选']).join('、') || '无' }}。
          请确认实际管辖区，确认后才能办理确认消散。
        </p>
        <label class="create-field">
          <span>实际管辖区划</span>
          <select v-model="attributionZone" data-testid="attribution-zone" required>
            <option value="" disabled>请选择预警区划</option>
            <option
              v-for="zone in candidateZones(attributionTarget)"
              :key="zone.code"
              :value="zone.code"
            >
              {{ zone.code }} · {{ zone.name }}
            </option>
          </select>
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="attributionTarget = null">取消</button>
          <button class="btn primary" data-testid="submit-attribution" type="submit">
            确认归属
          </button>
        </div>
      </form>
    </div>

    <!-- 区划详情抽屉式信息 -->
    <div v-if="zoneInfo" class="modal-backdrop" data-testid="zone-modal" @click.self="zoneInfo = null">
      <div class="modal">
        <h3>{{ zoneInfo.code }} · {{ zoneInfo.name }}</h3>
        <p class="page-desc">所属海域：{{ zoneInfo.sea }}；别名：{{ zoneInfo.aliases.join('、') }}</p>
        <ul class="detail-list">
          <li>关联站点：{{ zoneStationText }}</li>
          <li>本区划事件总数：{{ zoneInfo.event_total }}</li>
          <li>活动事件数：<strong data-testid="zone-active-count">{{ zoneInfo.active_event_count }}</strong></li>
          <li>归属待确认数：{{ zoneInfo.pending_review_count }}</li>
          <li>历史海域文本：{{ zoneInfo.historical_texts.join('、') || '—' }}</li>
        </ul>
        <div class="page-actions">
          <button class="btn primary" type="button" @click="zoneInfo = null">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条赤潮记录</span>
      <button
        v-for="zone in zones"
        :key="zone.code"
        class="link"
        type="button"
        :data-testid="`zone-detail-${zone.code}`"
        @click="openZoneDetail(zone.code)"
      >
        {{ zone.name }}
      </button>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  confirmAttribution,
  createEntry,
  downloadEntries,
  listEntries,
  listWarningZones,
  moduleMeta,
  runAction as applyAction,
  runRedTideMigration,
  stationDutyScope,
  zoneDetail,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

type ZoneStation = { 站点编号: string; 站点名称: string; status: string }
type ZoneDetail = {
  code: string
  name: string
  sea: string
  aliases: string[]
  stations: ZoneStation[]
  event_total: number
  active_event_count: number
  pending_review_count: number
  historical_texts: string[]
  dissipations: Record<string, unknown>[]
}

const meta = moduleMeta('red_tide_alert')
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const infoMessage = ref('')
const filters = ref<Record<string, string>>({})
const keyword = ref('')
const attributionFilter = ref('')
const zones = ref<{ code: string; name: string; sea: string; aliases: string[]; station_codes: string[] }[]>([])
const dutyStation = ref('')
const scopeInfo = ref('')
const zoneInfo = ref<ZoneDetail | null>(null)

const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const attributionTarget = ref<EntryRow | null>(null)
const attributionZone = ref('')

const textFields = meta.fields.filter((f) => !['区划编号', '发生海域', '归属状态'].includes(f))
const isRequired = (field: string) => ['优势藻种', '藻密度'].includes(field)

const activeCount = computed(() => rows.value.filter((r) => ['持续中', '已上报'].includes(String(r.status))).length)
const dissipatedCount = computed(() => rows.value.filter((r) => r.status === '已消散').length)
const pendingReviewCount = computed(() => rows.value.filter((r) => r['归属状态'] === '待确认').length)
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function asStringList(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)) : []
}

function candidateZones(row: EntryRow) {
  const candidates = asStringList(row['归属候选'])
  const pool = candidates.length ? zones.value.filter((z) => candidates.includes(z.code)) : zones.value
  return pool
}

const zoneStationText = computed(() =>
  (zoneInfo.value?.stations ?? [])
    .map((s) => `${s.站点编号} ${s.站点名称}`)
    .join('、'),
)

function availableActions(row: EntryRow) {
  // 归属待确认的事件必须先核对归属；已消散事件封存，均不再提供状态动作。
  if (row['归属状态'] === '待确认' || row.status === '已消散') return []
  return meta.actions
}

function resetFilters() {
  filters.value = {}
  keyword.value = ''
  attributionFilter.value = ''
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, { ...filters.value, ...(keyword.value ? { keyword: keyword.value } : {}) })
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
    infoMessage.value = '赤潮记录已登记并绑定明确管辖区划'
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

function openAttribution(row: EntryRow) {
  attributionTarget.value = row
  attributionZone.value = ''
  errorMessage.value = ''
}

async function submitAttribution() {
  if (!attributionTarget.value || !attributionZone.value) return
  const result = await confirmAttribution(Number(attributionTarget.value.id), attributionZone.value)
  if (!result.ok) {
    errorMessage.value = result.message
    return
  }
  infoMessage.value = result.message
  attributionTarget.value = null
  await reload()
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  infoMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action, dutyStation.value || undefined)
    if (!result.ok) throw new Error(result.message)
    // 确认消散的回执会说明是否为前一次操作的同一份结果
    infoMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function migrate() {
  errorMessage.value = ''
  try {
    const result = (await runRedTideMigration()) as { migrated: number; skipped: number; total: number }
    infoMessage.value = `迁移完成：新迁移 ${result.migrated} 条，已迁移跳过 ${result.skipped} 条，共 ${result.total} 条`
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '迁移失败'
  }
}

async function loadScope() {
  if (!dutyStation.value) {
    scopeInfo.value = '请先选择值班站点'
    return
  }
  try {
    const scope = (await stationDutyScope(dutyStation.value)) as {
      processable_total: number
      pending_review_total: number
      zone: { name: string }
    }
    scopeInfo.value =
      `${dutyStation.value}（${scope.zone.name}）：可处理 ${scope.processable_total} 条，` +
      `待归属核对 ${scope.pending_review_total} 条`
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '值班范围读取失败'
  }
}

async function openZoneDetail(code: string) {
  try {
    zoneInfo.value = (await zoneDetail(code)) as ZoneDetail
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '区划详情读取失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const query: Record<string, string> = { ...filters.value }
    if (keyword.value) query.keyword = keyword.value
    if (attributionFilter.value) query['归属状态'] = attributionFilter.value
    const payload = await listEntries(meta.key, query)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(async () => {
  const catalog = await listWarningZones()
  zones.value = catalog.items
  await reload()
})
</script>

<style scoped>
.tag {
  display: inline-block;
  padding: 0.1rem 0.5rem;
  border-radius: 999px;
  font-size: 0.78rem;
}
.tag-ok {
  background: #e8f5e9;
  color: #2e7d32;
}
.tag-warning {
  background: #fef3e2;
  color: #e67e22;
}
.text-warning {
  color: #e67e22;
}
.row-pending-review {
  background: #fffaf2;
}
.duty-bar {
  align-items: flex-end;
}
.duty-info {
  color: var(--text-secondary, #666);
  font-size: 0.88rem;
}
.info-banner {
  padding: 0.75rem;
  background: #e8f5e9;
  color: #2e7d32;
  border-radius: 6px;
  margin: 0.5rem 0;
}
.error-banner {
  padding: 0.75rem;
  background: #fde8e8;
  color: #c0392b;
  border-radius: 6px;
  margin: 0.5rem 0;
}
.detail-list {
  margin: 0.5rem 0;
  padding-left: 1.2rem;
  display: grid;
  gap: 0.35rem;
}
</style>
