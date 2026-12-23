<script setup lang="ts">
import './layout.css'

withDefaults(
  defineProps<{
    label: string
    value: string | number
    detail?: string
    trend?: string
    trendDirection?: 'up' | 'down' | 'neutral'
  }>(),
  { detail: '', trend: '', trendDirection: 'neutral' },
)
</script>

<template>
  <article class="cm-stat-card" data-cm-component="CmStatCard">
    <div class="cm-stat-card__top">
      <h2 class="cm-stat-card__label">{{ label }}</h2>
      <div v-if="$slots.icon" class="cm-stat-card__icon" aria-hidden="true">
        <slot name="icon" />
      </div>
    </div>
    <p class="cm-stat-card__value">{{ value }}</p>
    <div v-if="detail || trend || $slots.footer" class="cm-stat-card__footer">
      <span v-if="detail" class="cm-stat-card__detail">{{ detail }}</span>
      <span
        v-if="trend"
        class="cm-stat-card__trend"
        :data-direction="trendDirection"
        :aria-label="`Trend ${trendDirection}: ${trend}`"
      >
        <span aria-hidden="true">{{
          trendDirection === 'up' ? '↑' : trendDirection === 'down' ? '↓' : '•'
        }}</span>
        {{ trend }}
      </span>
      <slot name="footer" />
    </div>
  </article>
</template>
