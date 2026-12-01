<template>
  <section class="page">
    <header class="page-head">
      <div>
        <h2>运营概览</h2>
        <p class="page-desc">汇总各业务模块的关键指标，先看总量再看异常。</p>
      </div>
      <div class="page-actions">
        <router-link to="/visit-desk" class="btn primary">到访办理台</router-link>
        <router-link to="/cross" class="btn">跨模块联动看板</router-link>
      </div>
    </header>
    <div class="stat-row">
      <article v-for="card in cards" :key="card.label" class="stat-card">
        <span class="stat-label">{{ card.label }}</span>
        <strong class="stat-value">{{ card.value }}</strong>
      </article>
    </div>
    <table class="data-table">
      <thead>
        <tr><th>业务模块</th><th>今日新增</th><th>待处理</th><th>异常量</th></tr>
      </thead>
      <tbody>
        <tr v-for="row in moduleRows" :key="row.name">
          <td>{{ row.name }}</td>
          <td>{{ row.created }}</td>
          <td>{{ row.pending }}</td>
          <td>{{ row.abnormal }}</td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { fetchJson } from '@/api/client'

type Overview = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

const cards = ref<Overview['cards']>([])
const moduleRows = ref<Overview['modules']>([])

onMounted(async () => {
  try {
    const payload = await fetchJson<Overview>('/api/overview')
    cards.value = payload.cards
    moduleRows.value = payload.modules
  } catch {
    cards.value = [{"label": "业务模块", "value": 0}, {"label": "今日新增", "value": 0}]
    moduleRows.value = [{"name": "巡护路线", "created": 0, "pending": 0, "abnormal": 0}, {"name": "物种观测", "created": 0, "pending": 0, "abnormal": 0}, {"name": "违法线索", "created": 0, "pending": 0, "abnormal": 0}, {"name": "栖息地评估", "created": 0, "pending": 0, "abnormal": 0}, {"name": "红外相机", "created": 0, "pending": 0, "abnormal": 0}, {"name": "样本采集", "created": 0, "pending": 0, "abnormal": 0}, {"name": "突发事件", "created": 0, "pending": 0, "abnormal": 0}, {"name": "社区共管", "created": 0, "pending": 0, "abnormal": 0}, {"name": "装备管理", "created": 0, "pending": 0, "abnormal": 0}, {"name": "培训管理", "created": 0, "pending": 0, "abnormal": 0}, {"name": "气象记录", "created": 0, "pending": 0, "abnormal": 0}, {"name": "防火监测", "created": 0, "pending": 0, "abnormal": 0}, {"name": "访客管理", "created": 0, "pending": 0, "abnormal": 0}, {"name": "科研合作", "created": 0, "pending": 0, "abnormal": 0}, {"name": "种质保存", "created": 0, "pending": 0, "abnormal": 0}, {"name": "资金使用", "created": 0, "pending": 0, "abnormal": 0}, {"name": "年度报告", "created": 0, "pending": 0, "abnormal": 0}, {"name": "志愿者管理", "created": 0, "pending": 0, "abnormal": 0}, {"name": "疫病监测", "created": 0, "pending": 0, "abnormal": 0}, {"name": "植被恢复", "created": 0, "pending": 0, "abnormal": 0}]
  }
})
</script>
