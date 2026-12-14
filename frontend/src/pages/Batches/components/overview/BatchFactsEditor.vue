<template>
	<div class="-mx-2 space-y-[3px] text-p-base text-ink-gray-8">
		<DateRangePicker
			v-model="dates"
			variant="ghost"
			format="D MMM YYYY"
			:placeholder="__('Start and end dates')"
			:aria-label="__('Batch dates')"
			class="w-full rounded-4"
			:class="ring('dates')"
		>
			<template #prefix>
				<span class="lucide-calendar size-4 text-ink-gray-5" />
			</template>
		</DateRangePicker>
		<TimeRangeField
			v-model:start="doc.start_time"
			v-model:end="doc.end_time"
			:startLabel="__('Class start time')"
			:endLabel="__('Class end time')"
			class="rounded-4"
			:class="ring('times')"
		/>
		<div>
			<Combobox
				v-model="doc.timezone"
				:options="timezoneOptions"
				:placeholder="__('Timezone')"
				:aria-label="__('Timezone')"
				variant="ghost"
				class="w-full rounded-4"
				:class="ring('timezone')"
			>
				<template #prefix>
					<span class="lucide-globe size-4 text-ink-gray-5" />
				</template>
			</Combobox>
		</div>
		<div class="grid grid-cols-2 gap-2">
			<Select
				:modelValue="doc.medium === 'Offline' ? 'Offline' : 'Online'"
				:options="mediumOptions"
				variant="ghost"
				:aria-label="__('Medium')"
				@update:modelValue="
					(value) => (doc.medium = value as LMSBatch['medium'])
				"
			>
				<template #prefix>
					<span
						class="size-4 text-ink-gray-5"
						:class="
							doc.medium === 'Offline' ? 'lucide-map-pin' : 'lucide-video'
						"
					/>
				</template>
			</Select>
		</div>
		<div v-if="courseCount" class="flex h-7 items-center gap-2.5 px-2">
			<span class="lucide-book-open size-4 shrink-0 text-ink-gray-5" />
			{{ courseLabel }}
		</div>
		<div class="flex items-center gap-1">
			<FormControl
				:modelValue="doc.seat_count || ''"
				type="number"
				min="1"
				variant="ghost"
				placeholder="–"
				:aria-label="__('Seat count')"
				class="w-20"
				@update:modelValue="
					(value: string) => (doc.seat_count = Number(value) || 0)
				"
			>
				<template #prefix>
					<span class="lucide-armchair size-4 text-ink-gray-5" />
				</template>
			</FormControl>
			<span class="text-ink-gray-6">{{ seatsLabel }}</span>
		</div>
		<BatchSwitchFact
			v-model="doc.certification"
			icon="lucide-badge-check"
			:on="__('Certificate')"
			:off="__('No certificate')"
		/>
		<BatchSwitchFact
			v-model="doc.evaluation"
			icon="lucide-user-check"
			:on="__('Evaluation')"
			:off="__('No evaluation')"
		/>
		<router-link
			v-if="doc.evaluation && !hasGrader"
			:to="{ hash: '#settings' }"
			class="flex items-center justify-between gap-2 rounded-3 px-2 py-0.5 text-p-sm text-ink-gray-7 hover:bg-surface-gray-2"
		>
			<span class="flex min-w-0 items-center gap-2">
				<span
					class="lucide-triangle-alert size-4 shrink-0 text-ink-amber-5"
					aria-hidden="true"
				/>
				<span class="truncate">{{
					__('Add a Grader so learners can book')
				}}</span>
			</span>
			<span class="flex shrink-0 items-center gap-0.5 text-ink-gray-6">
				{{ __('People') }}
				<span
					class="lucide-chevron-right size-3.5 rtl:rotate-180"
					aria-hidden="true"
				/>
			</span>
		</router-link>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Combobox, DateRangePicker, FormControl, Select } from 'frappe-ui'
import { missingRing } from '@/components/InlineEdit/fieldClasses'
import TimeRangeField from '@/components/InlineEdit/TimeRangeField.vue'
import BatchSwitchFact from '@/pages/Batches/components/overview/BatchSwitchFact.vue'
import type { BatchForm } from '@/pages/Batches/composables/useBatchForm'
import type { LMSBatch } from '@/types/lms/LMSBatch'
import { membersWith } from '@/utils/people'
import { useFrappeGetCall } from '@/data'

/** The enrol card's facts in BatchFacts' order and pitch, editable in place. */
const props = defineProps<{
	doc: LMSBatch
	form: BatchForm
	courseCount?: number
}>()

const ring = (key: string) => missingRing(props.form.isMissing(key))

// Learners book evaluations with the batch's Graders; without one nobody can.
const hasGrader = computed<boolean>(
	() => membersWith(props.doc.people ?? [], 'Grader').length > 0
)

const dates = computed<[string, string] | []>({
	get: () =>
		props.doc.start_date ? [props.doc.start_date, props.doc.end_date] : [],
	set: (range) => {
		props.doc.start_date = range[0] || ''
		props.doc.end_date = range[1] || ''
	},
})

const mediumOptions = computed(() => [
	{
		label: props.doc.zoom_account ? __('Online on Zoom') : __('Online'),
		value: 'Online',
	},
	{ label: __('In person'), value: 'Offline' },
])

const courseLabel = computed<string>(() =>
	props.courseCount === 1
		? __('1 course')
		: __('{0} courses').format(props.courseCount)
)

const seatsLabel = computed<string>(() =>
	props.doc.seat_count ? __('seats') : __('No seat limit')
)

const timezones = useFrappeGetCall<{ message: { all_timezones: string[] } }>(
	'frappe.geo.country_info.get_country_timezone_info',
	undefined,
	undefined,
	{ persist: true },
	'POST'
)

const timezoneOptions = computed(() =>
	(timezones.data.value?.message.all_timezones || []).map((zone) => ({
		label: zone,
		value: zone,
	}))
)
</script>
