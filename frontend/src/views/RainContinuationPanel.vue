<template>
  <section class="continuation" data-testid="continuation-panel" :data-module="moduleKey">
    <header class="continuation-head">
      <div>
        <h3>雨天彩排接续单</h3>
        <p class="page-desc">
          同一次雨天切换只生成一张接续单；重复上报并入原单，不重复派发内厅到位任务。
        </p>
      </div>
      <div class="page-actions">
        <label class="inline-check">
          <input v-model="activeOnly" type="checkbox" data-testid="continuation-active-only" @change="reload" />
          只看接续中
        </label>
        <button class="btn" type="button" data-testid="continuation-refresh" @click="reload">刷新接续单</button>
        <button
          v-if="moduleKey === 'emergency'"
          class="btn primary"
          type="button"
          data-testid="continuation-open-start"
          @click="showStart = !showStart"
        >
          {{ showStart ? '收起启动面板' : '启动备用场地' }}
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert" data-testid="continuation-error">{{ errorMessage }}</p>
    <p v-if="notice" class="notice-text" role="status" data-testid="continuation-notice">{{ notice }}</p>

    <form v-if="showStart && moduleKey === 'emergency'" class="continuation-start" data-testid="continuation-start-form" @submit.prevent="submitStart">
      <label>
        <span>关联应急方案</span>
        <select v-model="startForm.emergency_id" data-testid="continuation-start-emergency" @change="applyEmergency">
          <option value="">不关联</option>
          <option v-for="row in emergencyRows" :key="row.id" :value="String(row.id)">
            #{{ row.id }} {{ row['风险场景'] }}
          </option>
        </select>
      </label>
      <label><span>预案名称</span><input v-model="startForm.plan" data-testid="continuation-start-plan" /></label>
      <label><span>预案联系人</span><input v-model="startForm.contact" data-testid="continuation-start-contact" /></label>
      <label><span>彩排日期</span><input v-model="startForm.rehearsal_date" type="date" data-testid="continuation-start-date" /></label>
      <label><span>原场地</span><input v-model="startForm.original_venue" required data-testid="continuation-start-original" /></label>
      <label><span>备用内厅</span><input v-model="startForm.indoor_venue" required data-testid="continuation-start-indoor" /></label>
      <label><span>原领场人</span><input v-model="startForm.outdoor_lead" required data-testid="continuation-start-outdoor-lead" /></label>
      <label><span>内厅领场</span><input v-model="startForm.indoor_lead" required data-testid="continuation-start-indoor-lead" /></label>
      <label><span>现场导演</span><input v-model="startForm.director" required data-testid="continuation-start-director" /></label>
      <label><span>原场地收尾人</span><input v-model="startForm.outdoor_closer" data-testid="continuation-start-closer" /></label>
      <label><span>已到位人员</span><input v-model="startForm.present_people" placeholder="用、分隔" data-testid="continuation-start-present" /></label>
      <label class="wide">
        <span>环节顺序（每行一段，按原彩排顺序）</span>
        <textarea v-model="startForm.segments" rows="4" data-testid="continuation-start-segments" />
      </label>
      <label><span>已走完环节（序号或名称，用、分隔）</span><input v-model="startForm.completed_segments" data-testid="continuation-start-completed" /></label>
      <label><span>切换瞬间正在进行的环节</span><input v-model="startForm.current_segment" data-testid="continuation-start-current" /></label>
      <label class="inline-check">
        <input v-model="startForm.current_completed" type="checkbox" data-testid="continuation-start-current-completed" />
        该段刚走完（室外领场已点击本段走完）
      </label>
      <div class="wide page-actions">
        <button class="btn primary" type="submit" data-testid="continuation-start-submit" :disabled="busy">
          {{ busy ? '处理中…' : '启动备用场地并生成接续单' }}
        </button>
      </div>
    </form>

    <form v-if="moduleKey === 'runway'" class="continuation-start compact" data-testid="continuation-progress-form" @submit.prevent="submitProgress">
      <label><span>室外领场（原领场人）</span><input v-model="progressForm.outdoor_lead" data-testid="continuation-progress-lead" required /></label>
      <label><span>刚走完的环节</span><input v-model="progressForm.segment" data-testid="continuation-progress-segment" required /></label>
      <label><span>原场地</span><input v-model="progressForm.original_venue" data-testid="continuation-progress-venue" /></label>
      <label><span>彩排日期</span><input v-model="progressForm.rehearsal_date" type="date" data-testid="continuation-progress-date" /></label>
      <label><span>已到位人员</span><input v-model="progressForm.present_people" placeholder="用、分隔" data-testid="continuation-progress-present" /></label>
      <div class="page-actions">
        <button class="btn" type="submit" data-testid="continuation-progress-submit" :disabled="busy">
          本段走完（切换前留原地记录）
        </button>
      </div>
    </form>

    <div v-if="!sheets.length" class="empty-panel">当前没有雨天接续单。</div>

    <div v-else class="continuation-body">
      <aside class="continuation-list">
        <button
          v-for="item in sheets"
          :key="item.id"
          class="continuation-tab"
          :class="{ active: item.id === selectedId }"
          type="button"
          :data-testid="`continuation-sheet-${item.id}`"
          @click="selectSheet(item.id)"
        >
          <strong>接续单 #{{ item.id }}</strong>
          <span>{{ item.original_venue }} → {{ item.indoor_venue }}</span>
          <span>{{ item.status }} · 已到位 {{ item.present_people.length }} 人 · 上报 {{ item.report_count }} 次</span>
        </button>
      </aside>

      <div v-if="selected" class="continuation-detail" data-testid="continuation-detail">
        <div class="continuation-meta">
          <div><span>状态</span><strong>{{ selected.status }}</strong></div>
          <div><span>原场地</span><strong>{{ selected.original_venue }}</strong></div>
          <div><span>备用内厅</span><strong>{{ selected.indoor_venue }}</strong></div>
          <div><span>原领场 / 内厅领场</span><strong>{{ selected.outdoor_lead }} / {{ selected.indoor_lead }}</strong></div>
          <div><span>现场导演</span><strong>{{ selected.director }}</strong></div>
          <div><span>原场地收尾人</span><strong>{{ selected.outdoor_closer }}</strong></div>
          <div><span>已到位人员</span><strong>{{ selected.present_people.join('、') || '—' }}</strong></div>
          <div><span>已派发任务</span><strong>{{ selected.dispatched_count }} 段（上报 {{ selected.report_count }} 次，未重复派发）</strong></div>
        </div>

        <p class="continuation-next" data-testid="continuation-next">
          下一段：<strong>{{ selected.next_segment ? selected.next_segment.name : '无（剩余环节已处理完）' }}</strong>
          <template v-if="selected.next_segment">
            · 内厅领场 {{ selected.next_segment.indoor_owner || '未指派' }} · {{ selected.next_segment.state }}
          </template>
          <br />
          原场地收尾：{{ selected.original_signoff.signed ? '已签完' : `待 ${selected.outdoor_closer} 签 ${selected.original_signoff.unsigned_count} 段` }}
        </p>

        <div class="continuation-checkup" data-testid="continuation-checkup">
          <div :class="{ ok: selected.next_segment?.indoor_owner, warn: !selected.next_segment?.indoor_owner }">
            内厅下一步：{{ selected.next_segment ? `「${selected.next_segment.name}」可由 ${selected.next_segment.indoor_owner || '（待指派）'} 接续完成` : '没有待接续环节' }}
          </div>
          <div :class="{ ok: selected.original_signoff.signed, warn: !selected.original_signoff.signed }">
            原场地收尾：{{ selected.original_signoff.signed ? `${selected.outdoor_closer} 已签完` : `${selected.outdoor_closer} 还有 ${selected.original_signoff.unsigned_count} 段（${selected.original_signoff.unsigned_segments.join('、')}）可签` }}
          </div>
        </div>

        <div class="continuation-operator">
          <label>
            <span>当前操作人</span>
            <input v-model="operator" data-testid="continuation-operator" placeholder="按角色填写姓名" />
          </label>
          <label>
            <span>指定/更换内厅领场</span>
            <input v-model="ownerDraft" data-testid="continuation-owner" placeholder="新领场人" />
          </label>
          <button
            v-if="selected.active"
            class="btn"
            type="button"
            data-testid="continuation-report-again"
            :disabled="busy"
            @click="act('重复上报')"
          >
            再次上报预案（验证不重复派发）
          </button>
          <button
            v-if="selected.active && moduleKey === 'emergency'"
            class="btn primary"
            type="button"
            data-testid="continuation-close-todo"
            :disabled="busy || !selected.can_close"
            :title="selected.can_close ? '' : selected.close_blockers.join('；')"
            @click="act('关闭待办')"
          >
            关闭本轮切换待办
          </button>
        </div>

        <div class="table-scroll">
          <table class="data-table continuation-table">
            <thead>
              <tr>
                <th>顺序</th><th>环节</th><th>状态</th><th>内厅领场</th>
                <th>完成场地</th><th>完成人 / 时间</th><th>已到位人员</th><th>原场地收尾</th><th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="seg in selected.segments"
                :key="seg.seq"
                :data-testid="`continuation-segment-${seg.seq}`"
                :data-state="seg.state"
              >
                <td>{{ seg.seq }}</td>
                <td>
                  {{ seg.name }}
                  <small v-if="seg.reconciled" class="reconciled" data-testid="continuation-reconciled">冲突复核：{{ seg.reconcile_note }}</small>
                </td>
                <td>{{ seg.state }}</td>
                <td>{{ seg.indoor_owner || '未指派' }}</td>
                <td>{{ seg.completed_venue || '—' }}</td>
                <td>{{ seg.completed_by || '—' }}<small v-if="seg.completed_at"> {{ seg.completed_at }}</small></td>
                <td>{{ seg.present_people.join('、') || '—' }}</td>
                <td>{{ seg.original_site_signed ? `已签（${seg.signed_by}）` : '未签' }}</td>
                <td class="row-actions">
                  <template v-if="selected.active">
                    <button
                      v-if="['待接续', '从头来'].includes(seg.state)"
                      class="link"
                      type="button"
                      :data-testid="`continuation-original-${seg.seq}`"
                      :disabled="busy"
                      @click="act('本段走完', seg)"
                    >本段走完</button>
                    <button
                      v-if="['待接续', '从头来'].includes(seg.state)"
                      class="link"
                      type="button"
                      :data-testid="`continuation-restart-${seg.seq}`"
                      :disabled="busy"
                      @click="act('从头来', seg)"
                    >从头来</button>
                    <button
                      v-if="seg.state === '待接续'"
                      class="link"
                      type="button"
                      :data-testid="`continuation-skip-${seg.seq}`"
                      :disabled="busy"
                      @click="act('跳过', seg)"
                    >跳过</button>
                    <button
                      v-if="['待接续', '从头来'].includes(seg.state)"
                      class="link"
                      type="button"
                      :data-testid="`continuation-indoor-${seg.seq}`"
                      :disabled="busy"
                      @click="act('接续完成', seg)"
                    >接续完成</button>
                    <button
                      v-if="!['已完成', '接续完成', '已跳过'].includes(seg.state)"
                      class="link"
                      type="button"
                      :data-testid="`continuation-assign-${seg.seq}`"
                      :disabled="busy || !ownerDraft"
                      @click="act('指派内厅领场', seg)"
                    >指派领场</button>
                    <button
                      v-if="seg.state === '已完成' && !seg.original_site_signed"
                      class="link"
                      type="button"
                      :data-testid="`continuation-sign-${seg.seq}`"
                      :disabled="busy"
                      @click="act('签字', seg)"
                    >收尾签字</button>
                  </template>
                  <span v-else class="muted">已关闭</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="moduleKey === 'emergency' && selected.active" class="continuation-foot">
          <span v-if="selected.can_close" class="muted">所有环节已处理、原场地收尾已签字，可关闭本轮待办。</span>
          <span v-else class="muted">关闭前需完成：{{ selected.close_blockers.join('；') }}</span>
        </div>

        <details class="continuation-log">
          <summary>上报与操作记录（{{ selected.reports.length }} 次上报）</summary>
          <ul>
            <li v-for="(item, index) in selected.reports" :key="`r-${index}`">
              {{ item.at }} · {{ item.by }} · {{ item.note || '预案上报' }}
              <span v-if="item.duplicate" class="muted">（重复上报，已并入本单）</span>
            </li>
          </ul>
        </details>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  listContinuations,
  markOriginalDone,
  runContinuationAction,
  startContinuation,
} from '@/api/backend-service'
import type { ContinuationSegment, ContinuationSheet, EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string; rows: EntryRow[] }>()
const emit = defineEmits<{ changed: [] }>()

const sheets = ref<ContinuationSheet[]>([])
const selectedId = ref<number | null>(null)
const activeOnly = ref(false)
const showStart = ref(false)
const busy = ref(false)
const errorMessage = ref('')
const notice = ref('')
const operator = ref('')
const ownerDraft = ref('')

function today() {
  return new Date().toISOString().slice(0, 10)
}

const startForm = ref({
  emergency_id: '',
  plan: '避雨预案',
  contact: '',
  rehearsal_date: today(),
  original_venue: '室外草坪',
  indoor_venue: '室内宴会厅',
  outdoor_lead: '',
  indoor_lead: '',
  director: '',
  outdoor_closer: '',
  present_people: '',
  segments: '开场\n新人入场\n仪式环节\n合影\n退场',
  completed_segments: '',
  current_segment: '',
  current_completed: false,
})

const progressForm = ref({
  outdoor_lead: '',
  segment: '',
  original_venue: '室外草坪',
  rehearsal_date: today(),
  present_people: '',
})

const emergencyRows = computed(() =>
  props.moduleKey === 'emergency' ? props.rows : [],
)

const selected = computed(() => sheets.value.find((item) => item.id === selectedId.value) ?? null)

function applyEmergency() {
  const row = emergencyRows.value.find((item) => String(item.id) === startForm.value.emergency_id)
  if (!row) return
  startForm.value.plan = String(row['风险场景'] || '避雨预案')
  startForm.value.contact = String(row['联系人'] || '')
}

function selectSheet(id: number) {
  selectedId.value = id
  const sheet = sheets.value.find((item) => item.id === id)
  if (sheet && !operator.value) operator.value = sheet.director
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listContinuations({ active: activeOnly.value || undefined })
    sheets.value = payload.items
    if (!selectedId.value || !sheets.value.some((item) => item.id === selectedId.value)) {
      selectedId.value = sheets.value[0]?.id ?? null
    }
    if (selectedId.value && !operator.value) {
      operator.value = sheets.value.find((item) => item.id === selectedId.value)?.director ?? ''
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '彩排接续单读取失败'
  }
}

async function submitStart() {
  busy.value = true
  errorMessage.value = ''
  notice.value = ''
  try {
    if (!startForm.value.emergency_id) {
      throw new Error('雨天切换需要关联应急预案')
    }
    const values: Record<string, unknown> = {
      ...startForm.value,
      emergency_id: Number(startForm.value.emergency_id),
      segments: startForm.value.segments,
      completed_segments: startForm.value.completed_segments,
    }
    const result = await startContinuation(values)
    if (!result.ok) throw new Error(result.message)
    notice.value = result.message
    if (result.entry) selectedId.value = result.entry.id
    showStart.value = false
    await reload()
    emit('changed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '启动备用场地失败'
  } finally {
    busy.value = false
  }
}

async function submitProgress() {
  busy.value = true
  errorMessage.value = ''
  notice.value = ''
  try {
    const result = await markOriginalDone({ ...progressForm.value })
    if (!result.ok) throw new Error(result.message)
    notice.value = result.message
    progressForm.value.segment = ''
    await reload()
    emit('changed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '本段走完记录失败'
  } finally {
    busy.value = false
  }
}

async function act(action: string, seg?: ContinuationSegment) {
  if (!selected.value) return
  busy.value = true
  errorMessage.value = ''
  notice.value = ''
  try {
    const result = await runContinuationAction(selected.value.id, action, {
      operator: operator.value.trim(),
      seq: seg?.seq ?? null,
      owner: action === '指派内厅领场' ? ownerDraft.value.trim() : undefined,
    })
    if (!result.ok) throw new Error(result.message)
    notice.value = result.message
    if (action === '指派内厅领场') ownerDraft.value = ''
    await reload()
    emit('changed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '接续操作失败'
  } finally {
    busy.value = false
  }
}

onMounted(reload)
</script>
