<template>
	<div
		data-slot="dashboard-kpis"
		class="grid shrink-0 grid-cols-2 gap-5 @2xl:grid-cols-4"
		:class="kpiClass"
	>
		<component
			:is="kpi.select ? 'button' : 'div'"
			v-for="kpi in kpis"
			:key="kpi.key"
			data-slot="dashboard-kpi"
			class="flex min-w-0 rounded-4 text-start"
			:class="kpi.select && cardClass(kpi.select.pressed)"
			:type="kpi.select ? 'button' : undefined"
			:aria-pressed="kpi.select ? kpi.select.pressed : undefined"
			:title="kpi.select?.label"
			@click="kpi.select?.onSelect()"
		>
			<NumberCard
				:title="kpi.title"
				:value="kpi.value"
				:color="kpi.color"
				:suffix="kpi.suffix"
				:target="kpi.target"
				:format="kpi.format"
				:loading="loading"
				:delta="kpi.delta || null"
				:delta-suffix="kpi.deltaSuffix"
				:delta-format="kpi.deltaFormat"
				:delta-caption="kpi.delta ? lastMonth : kpi.fallbackCaption"
				:negative-is-better="kpi.negativeIsBetter"
				:sparkline="kpi.sparkline"
			>
				<!-- NumberCard clips the caption; wrapped so it reads on a phone. -->
				<template #caption="{ caption }">
					<span v-if="caption" class="min-w-0 text-ink-gray-6">
						{{ caption }}
					</span>
				</template>
				<template v-if="$slots[`empty-${kpi.key}`]" #empty>
					<slot :name="`empty-${kpi.key}`" :kpi="kpi" />
				</template>
			</NumberCard>
		</component>
	</div>
</template>
<script setup lang="ts">
import { NumberCard } from 'frappe-ui/charts'
import { computed } from 'vue'
import { useDashboardColumns } from '@/composables/dashboard/useDashboardColumns'
import type { DashboardKpi } from '@/types'

defineProps<{
	kpis: DashboardKpi[]
	loading: boolean
}>()

const { kpiClass } = useDashboardColumns()

const lastMonth = computed<string>(() => __('vs last month'))

// A pressed card takes the focus look of a text input.
const FOCUSED = '[&>*]:!border-outline-gray-4 [&>*]:shadow-sm'

const cardClass = (pressed: boolean): string[] => [
	'cursor-pointer touch-manipulation outline-none',
	'focus-visible:[&>*]:!border-outline-gray-4 focus-visible:[&>*]:shadow-sm',
	'[@media(hover:hover)]:hover:[&>*]:!border-outline-gray-3',
	pressed ? FOCUSED : '',
]
</script>
