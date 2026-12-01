<template>
  <section class="page visit-desk">
    <header class="page-head">
      <div>
        <h2>到访办理台</h2>
        <p class="page-desc">
          按片区查看预约、签到人数和待处理许可；接待员依据社区确认的开放片区签放入区许可，结果同步社区接应清单。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="desk-refresh" type="button" @click="reloadBoard">
          刷新
        </button>
        <button class="btn primary" data-testid="desk-release-round" type="button" :disabled="busy" @click="runReleaseRound()">
          办理本轮签放
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" data-testid="desk-error">{{ errorMessage }}</p>
    <p v-if="noticeMessage" class="notice-text" data-testid="desk-notice">{{ noticeMessage }}</p>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">当日签到人数</span>
        <strong class="stat-value" data-testid="total-checkins">{{ board?.totals?.签到人数 ?? 0 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待处理许可</span>
        <strong class="stat-value" data-testid="total-pending">{{ board?.totals?.待处理许可 ?? 0 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待接应</span>
        <strong class="stat-value" data-testid="total-receipts">{{ board?.totals?.待接应 ?? 0 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">名额去向核对</span>
        <strong class="stat-value" :class="{ 'ok-text': reconcile?.balanced, 'error-text': reconcile && !reconcile.balanced }" data-testid="reconcile-state">
          {{ reconcile ? (reconcile.balanced ? '对得上' : '未对上') : '—' }}
        </strong>
      </article>
    </div>

    <p v-if="loading" class="loading">加载中…</p>

    <template v-else-if="board">
      <section
        v-for="district in board.districts"
        :key="district.key"
        class="district-block"
        :data-testid="`district-${district.key}`"
      >
        <div class="district-head">
          <h3>
            {{ district.片区 }}
            <span class="tag" :class="district.开放 ? 'tag-open' : 'tag-closed'" :data-testid="`district-status-${district.key}`">
              {{ district.状态 }}
            </span>
          </h3>
          <div class="district-meta">
            <span data-testid="`quota-${district.key}`">
              名额 {{ district.quota.已用名额 }}/{{ district.quota.容量 }}，剩余
              <strong>{{ district.quota.剩余名额 }}</strong>
            </span>
            <span>签到 {{ district.签到人数 }} 人</span>
            <span>待处理许可 {{ district.待处理许可 }} 份</span>
            <span class="page-actions">
              <button class="link" type="button" :data-testid="`add-capacity-${district.key}`" @click="addCapacity(district.key)">
                放出两个名额
              </button>
              <button
                v-if="district.开放"
                class="link"
                type="button"
                :data-testid="`close-${district.key}`"
                @click="closeDistrict(district.key)"
              >
                按社区共管关闭片区
              </button>
            </span>
          </div>
        </div>

        <table class="data-table">
          <thead>
            <tr>
              <th>预约编号</th>
              <th>团队</th>
              <th>时段</th>
              <th>预约人数</th>
              <th>签到</th>
              <th>未到访</th>
              <th>已离场</th>
              <th>待转区/待入区</th>
              <th>待处理许可</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in district.reservations" :key="item.id" :data-testid="`reservation-${item.编号}`">
              <td>{{ item.编号 }}</td>
              <td>{{ item.团队名称 }}</td>
              <td>{{ item.时段 }}</td>
              <td>{{ item.预约人数 }}</td>
              <td><strong>{{ item.签到人数 }}</strong></td>
              <td>{{ item.未到访人数 }}</td>
              <td>{{ item.已离场人数 }}</td>
              <td>{{ item.待转区人数 }} / {{ item.待入区人数 }}</td>
              <td>{{ item.待处理许可 }}</td>
              <td class="row-actions">
                <button class="link" type="button" :data-testid="`open-${item.编号}`" @click="openReservation(item.编号)">
                  打开预约
                </button>
              </td>
            </tr>
            <tr v-if="!district.reservations.length">
              <td colspan="10" class="empty-state">该片区暂无预约</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section v-if="reconcile" class="district-block" data-testid="reconcile-block">
        <div class="district-head">
          <h3>名额与实际去向核对</h3>
          <span class="district-meta">
            {{ reconcile.balanced ? '两处名额与实际去向对得上' : '存在未对上的记录' }}
          </span>
        </div>
        <table class="data-table">
          <thead>
            <tr>
              <th>片区</th>
              <th>状态</th>
              <th>已用名额</th>
              <th>实际在区</th>
              <th>有效许可</th>
              <th>结果</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in reconcileRows" :key="String(row.district)" :data-testid="`reconcile-${row.district}`">
              <td>{{ row.片区 }}</td>
              <td>{{ row.状态 }}</td>
              <td>{{ row.quota?.已用名额 }}</td>
              <td>{{ row.已入区人数 }}</td>
              <td>{{ row.有效许可数 }}</td>
              <td :class="row.balanced ? 'ok-text' : 'error-text'">
                {{ row.balanced ? '对得上' : `差 ${row.quota?.已用名额 - row.已入区人数}` }}
              </td>
            </tr>
          </tbody>
        </table>
      </section>

      <section class="district-block">
        <div class="district-head">
          <h3>社区接应清单</h3>
          <span class="district-meta">值守员按许可到东岸出口或西岸入口接人</span>
        </div>
        <table class="data-table">
          <thead>
            <tr>
              <th>接应单</th>
              <th>位置</th>
              <th>预约</th>
              <th>访客</th>
              <th>类型</th>
              <th>签放结果</th>
              <th>许可编号</th>
              <th>接应状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="receipt in receipts" :key="receipt.id" :data-testid="`receipt-${receipt.编号}`">
              <td>{{ receipt.编号 }}</td>
              <td>{{ receipt.位置 }}</td>
              <td>{{ receipt.预约编号 }}</td>
              <td>{{ receipt.访客.join('、') }}</td>
              <td>{{ receipt.类型 }}</td>
              <td>{{ receipt.签放结果 }}</td>
              <td>{{ receipt.许可编号 || '—' }}</td>
              <td>{{ receipt.接应状态 }}</td>
              <td>
                <button
                  v-if="receipt.接应状态 === '待接应'"
                  class="link"
                  type="button"
                  :data-testid="`ack-${receipt.编号}`"
                  @click="acknowledge(receipt.id)"
                >
                  确认接应
                </button>
                <span v-else>{{ receipt.接应人 }}</span>
              </td>
            </tr>
            <tr v-if="!receipts.length">
              <td colspan="9" class="empty-state">暂无接应单</td>
            </tr>
          </tbody>
        </table>
      </section>
    </template>

    <div v-if="detail" class="modal-backdrop" data-testid="reservation-modal">
      <div class="modal modal-wide">
        <header class="modal-head">
          <h3>
            预约 {{ detail.预约.编号 }} · {{ detail.预约.团队名称 }}
            <span class="tag" :class="detail.district['状态'] === '开放' ? 'tag-open' : 'tag-closed'">
              {{ detail.district['名称'] }} {{ detail.district['状态'] }}
            </span>
          </h3>
          <button class="link" type="button" data-testid="close-detail" @click="closeDetail">关闭</button>
        </header>

        <p class="detail-summary">
          签到 <strong data-testid="detail-checkins">{{ detail.签到人数 }}</strong> 人 ·
          未到访 {{ detail.预约.未到访人数 }} 人 ·
          已离场 {{ detail.预约.已离场人数 }} 人 ·
          待转区 {{ detail.预约.待转区人数 }} 人 ·
          待入区 {{ detail.预约.待入区人数 }} 人 ·
          待处理许可 <strong data-testid="detail-pending">{{ detail.待处理许可 }}</strong> 份
        </p>

        <p class="detail-summary">
          所在片区名额 {{ detail.quota.已用名额 }}/{{ detail.quota.容量 }}，剩余 {{ detail.quota.剩余名额 }}
        </p>

        <h4>签到记录（回包中断后重开仍可核对）</h4>
        <table class="data-table">
          <thead>
            <tr><th>姓名</th><th>角色</th><th>签到时间</th><th>当前状态</th></tr>
          </thead>
          <tbody>
            <tr v-for="record in detail.签到记录" :key="record.访客id">
              <td>{{ record.姓名 }}</td>
              <td>{{ record.角色 }}</td>
              <td>{{ record.签到时间 || '—' }}</td>
              <td>{{ record.状态 }}</td>
            </tr>
            <tr v-if="!detail.签到记录.length">
              <td colspan="4" class="empty-state">该预约尚无签到记录</td>
            </tr>
          </tbody>
        </table>

        <h4>访客与最终去向</h4>
        <table class="data-table">
          <thead>
            <tr>
              <th>姓名</th>
              <th>角色</th>
              <th>陪同人</th>
              <th>状态</th>
              <th>位置</th>
              <th>最终去向</th>
              <th>占名额</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="visitor in detail.访客" :key="visitor.id" :data-testid="`visitor-${visitor.id}`">
              <td>{{ visitor.姓名 }}</td>
              <td>{{ visitor.角色 }}</td>
              <td>{{ visitor.陪同人 || '—' }}</td>
              <td>{{ visitor.状态 }}</td>
              <td>{{ visitor.位置 || '—' }}</td>
              <td>{{ visitor.最终去向 }}</td>
              <td>{{ visitor.占名额 ? '是' : '否' }}</td>
              <td class="row-actions">
                <button
                  v-if="['未到访', '已签到'].includes(visitor.状态)"
                  class="link"
                  type="button"
                  :data-testid="`checkin-${visitor.id}`"
                  @click="checkInOne(visitor.id)"
                >
                  签到
                </button>
                <button
                  v-if="visitor.状态 === '已入区'"
                  class="link"
                  type="button"
                  :data-testid="`leave-${visitor.id}`"
                  @click="leaveOne(visitor.id)"
                >
                  登记离场
                </button>
              </td>
            </tr>
          </tbody>
        </table>

        <h4>待处理许可</h4>
        <table class="data-table">
          <thead>
            <tr>
              <th>申请编号</th>
              <th>类型</th>
              <th>目标片区</th>
              <th>访客</th>
              <th>状态</th>
              <th>已占位</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="application in detail.申请" :key="application.id" :data-testid="`application-${application.编号}`">
              <td>{{ application.编号 }}</td>
              <td>{{ application.类型 }}</td>
              <td>{{ application.目标片区 }}</td>
              <td>{{ application.访客.join('、') }}</td>
              <td>{{ application.状态 }}</td>
              <td>{{ application.占位 ? '是' : '否' }}</td>
              <td class="row-actions">
                <button
                  v-if="['已受理', '待名额'].includes(application.状态)"
                  class="link"
                  type="button"
                  :data-testid="`release-${application.编号}`"
                  @click="release(application.id)"
                >
                  签放入区许可
                </button>
                <button
                  v-if="application.状态 === '待名额'"
                  class="link"
                  type="button"
                  :data-testid="`continue-${application.编号}`"
                  @click="continuePending"
                >
                  名额放出后继续办理
                </button>
              </td>
            </tr>
            <tr v-if="!detail.申请.length">
              <td colspan="7" class="empty-state">没有待处理许可</td>
            </tr>
          </tbody>
        </table>

        <h4>办理转区（儿童须与陪同人一起）</h4>
        <div class="transfer-bar">
          <label v-for="target in transferTargets" :key="target.key" class="filter-item">
            <input v-model="transferTarget" type="radio" :value="target.key" />
            <span>{{ target.片区 }}</span>
          </label>
          <label class="filter-item">
            <span>转区访客</span>
            <select v-model="transferVisitors" multiple :data-testid="`transfer-visitors`">
              <option
                v-for="visitor in transferable"
                :key="visitor.id"
                :value="visitor.id"
              >
                {{ visitor.姓名 }}（{{ visitor.角色 }}）
              </option>
            </select>
          </label>
          <button class="btn" type="button" :data-testid="`transfer-submit`" @click="submitTransfer">
            受理转区联
          </button>
        </div>

        <footer class="page-foot">
          <span>回包中断后可重新打开本预约，签到记录和未办完的许可都会保留。</span>
        </footer>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  acknowledgeReceipt,
  adjustCapacity,
  checkin,
  closeDistrict as closeDistrictApi,
  leaveVisitor,
  loadDeskBoard,
  loadReceipts,
  loadReconcile,
  loadReservation,
  releaseApplication,
  releaseRound,
  retryPending,
  transferReservation,
  type DeskBoard,
  type DeskDetail,
  type DeskDistrict,
  type DeskReceipt,
  type ReconcileResult,
} from '@/api/visit-desk'

const board = ref<DeskBoard | null>(null)
const receipts = ref<DeskReceipt[]>([])
const reconcile = ref<ReconcileResult | null>(null)
const detail = ref<DeskDetail | null>(null)
const loading = ref(true)
const busy = ref(false)
const errorMessage = ref('')
const noticeMessage = ref('')
const transferTarget = ref('west')
const transferVisitors = ref<number[]>([])

const transferTargets = computed(() =>
  (board.value?.districts ?? []).filter((item) => item.开放 && item.key !== detail.value?.预约.片区),
)
const reconcileRows = computed(() => reconcile.value?.districts ?? [])
const transferable = computed(() =>
  (detail.value?.访客 ?? []).filter((visitor) =>
    ['已签到', '待转区', '待入区'].includes(visitor.状态),
  ),
)

function flash(message: string) {
  noticeMessage.value = message
  errorMessage.value = ''
}

function fail(error: unknown) {
  errorMessage.value = error instanceof Error ? error.message : '操作失败'
  noticeMessage.value = ''
}

async function reloadBoard() {
  loading.value = true
  errorMessage.value = ''
  try {
    board.value = await loadDeskBoard()
    receipts.value = (await loadReceipts()).items
    reconcile.value = await loadReconcile()
  } catch (error) {
    fail(error)
  } finally {
    loading.value = false
  }
}

async function openReservation(key: string) {
  errorMessage.value = ''
  try {
    detail.value = await loadReservation(key)
    transferVisitors.value = transferable.value.map((visitor) => visitor.id)
    const openTarget = transferTargets.value[0]
    if (openTarget) transferTarget.value = openTarget.key
    await reloadBoard()
  } catch (error) {
    fail(error)
  }
}

async function refreshDetail() {
  if (!detail.value) return
  const key = detail.value.预约.编号
  detail.value = await loadReservation(key)
  await reloadBoard()
}

function closeDetail() {
  detail.value = null
}

async function checkInOne(visitorId: number) {
  if (!detail.value) return
  busy.value = true
  try {
    const result = await checkin(detail.value.预约.编号, [visitorId])
    if (!result.ok) throw new Error(result.message)
    flash(result.message)
    await refreshDetail()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function leaveOne(visitorId: number) {
  busy.value = true
  try {
    const result = await leaveVisitor(visitorId)
    if (!result.ok) throw new Error(result.message)
    flash(result.message)
    await refreshDetail()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function release(applicationId: number) {
  busy.value = true
  try {
    const result = await releaseApplication(applicationId)
    if (!result.ok) throw new Error(result.message)
    flash(result.message)
    await refreshDetail()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function runReleaseRound() {
  busy.value = true
  try {
    const result = await releaseRound()
    flash(result.message)
    await reloadBoard()
    if (detail.value) detail.value = await loadReservation(detail.value.预约.编号)
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function submitTransfer() {
  if (!detail.value) return
  busy.value = true
  try {
    const result = await transferReservation(
      detail.value.预约.编号,
      transferTarget.value,
      transferVisitors.value,
    )
    if (!result.ok) throw new Error(result.message)
    flash(result.message)
    await refreshDetail()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function addCapacity(district: string) {
  busy.value = true
  try {
    const result = await adjustCapacity(district, 2, '新名额放出')
    flash(result.message)
    await reloadBoard()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function closeDistrict(district: string) {
  busy.value = true
  try {
    const result = await closeDistrictApi(district, null, '社区共管完成执行')
    flash(result.message)
    await reloadBoard()
    if (detail.value) detail.value = await loadReservation(detail.value.预约.编号)
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function acknowledge(receiptId: number) {
  busy.value = true
  try {
    const result = await acknowledgeReceipt(receiptId)
    flash(result.message)
    await reloadBoard()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

// 新名额放出后，从原候办申请继续办理。
async function continuePending() {
  busy.value = true
  try {
    const result = await retryPending()
    flash(result.message)
    await reloadBoard()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

defineExpose({ continuePending, runReleaseRound, reloadBoard })

onMounted(reloadBoard)
</script>

<style scoped>
.district-block {
  margin-bottom: 20px;
}
.district-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.district-head h3 {
  margin: 0;
  font-size: 15px;
}
.district-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  color: var(--muted);
  font-size: 12px;
}
.tag {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 500;
}
.tag-open {
  background: #e7f6ec;
  color: #177245;
}
.tag-closed {
  background: #fdecea;
  color: #b42318;
}
.notice-text {
  color: #177245;
  font-size: 13px;
}
.ok-text {
  color: #177245;
}
.modal-wide {
  width: min(1080px, 100%);
}
.modal-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}
.modal-head h3 {
  margin: 0 0 8px;
}
.detail-summary {
  font-size: 13px;
  color: var(--muted);
  margin: 6px 0;
}
.modal h4 {
  margin: 18px 0 8px;
  font-size: 14px;
}
.transfer-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 12px;
}
.transfer-bar select {
  min-width: 220px;
  min-height: 96px;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 4px;
}
</style>
