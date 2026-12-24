<template>
	<article
		v-prefetch="
			to?.name === 'BatchDetail' ? batchDetailsQuery(batch.name) : null
		"
		class="relative isolate flex h-full flex-col gap-1.5 rounded-6 border border-outline-gray-2 bg-surface-base p-4 transition hover:border-outline-gray-3 hover:shadow-sm"
	>
		<!-- Without a category, the title moves up and the instructors sit beside it. -->
		<div class="flex items-start justify-between gap-2">
			<h3 class="line-clamp-2 text-base-semibold leading-snug text-ink-gray-9">
				<CardLink :to="to">{{ batch.title }}</CardLink>
			</h3>
			<CardInstructors
				v-if="!batch.category && !batch.example"
				class="shrink-0"
				:instructors="batch.instructors"
			/>
		</div>
		<p v-if="batch.description" class="line-clamp-2 text-p-sm text-ink-gray-6">
			{{ batch.description }}
		</p>

		<!-- First visually, after the title in reading and tab order. -->
		<div
			v-if="batch.category || batch.example"
			class="order-first flex min-h-6 items-center justify-between gap-2"
		>
			<span class="flex min-w-0 items-center gap-1.5">
				<Badge
					v-if="batch.example"
					theme="gray"
					size="sm"
					:label="__('Example')"
				/>
				<span
					v-if="batch.category"
					class="truncate text-2xs-medium uppercase tracking-wide text-ink-gray-6"
				>
					{{ batch.category }}
				</span>
			</span>
			<CardInstructors :instructors="batch.instructors" />
		</div>

		<ul class="mt-3 space-y-2 text-p-sm text-ink-gray-7">
			<li class="flex items-start gap-2">
				<span
					class="lucide-calendar h-[1lh] w-4 shrink-0 text-ink-gray-5"
					aria-hidden="true"
				/>
				{{ getFormattedDateRange(batch.start_date, batch.end_date) }}
			</li>
			<li v-if="batch.start_time" class="flex items-start gap-2">
				<span
					class="lucide-clock h-[1lh] w-4 shrink-0 text-ink-gray-5"
					aria-hidden="true"
				/>
				<span dir="auto">
					{{ formatTime(batch.start_time) }} – {{ formatTime(batch.end_time) }}
				</span>
			</li>
			<li v-if="batch.timezone" class="flex items-start gap-2">
				<span
					class="lucide-globe h-[1lh] w-4 shrink-0 text-ink-gray-5"
					aria-hidden="true"
				/>
				{{ timezone }}
			</li>
			<li v-if="closesLabel" class="flex items-start gap-2">
				<span
					class="lucide-calendar-clock h-[1lh] w-4 shrink-0 text-ink-gray-5"
					aria-hidden="true"
				/>
				{{ closesLabel }}
			</li>
			<li v-if="batch.certification" class="flex items-start gap-2">
				<span
					class="lucide-circle-check h-[1lh] w-4 shrink-0 text-ink-gray-5"
					aria-hidden="true"
				/>
				{{ __('Certificate') }}
			</li>
		</ul>

		<Tooltip v-if="batch.progress != null" :disabled="!breakdown.length">
			<div
				class="relative z-10 mt-4 flex flex-col gap-1.5 rounded-4 outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-5"
				:tabindex="breakdown.length ? 0 : undefined"
			>
				<div class="flex items-center justify-between text-p-sm">
					<span class="text-ink-gray-7">{{ __('Progress') }}</span>
					<span class="font-medium tabular-nums text-ink-gray-9">
						{{ percent(batch.progress) }}
					</span>
				</div>
				<ProgressBar
					:progress="batch.progress"
					:label="__('Batch progress')"
					:tooltip="false"
				/>
			</div>
			<template #content>
				<div class="flex flex-col gap-1 py-0.5">
					<div
						v-for="(part, index) in breakdown"
						:key="index"
						class="flex items-center gap-4"
					>
						<span class="max-w-[200px] truncate">{{ part.title }}</span>
						<span class="ms-auto w-9 shrink-0 text-end tabular-nums">
							{{ percent(part.progress) }}
						</span>
					</div>
				</div>
			</template>
		</Tooltip>

		<div
			v-if="status || batch.paid_batch"
			class="mt-auto flex items-center gap-2 pt-4"
		>
			<Badge v-if="status" :theme="status.theme" :label="status.label" />
			<!-- Only a price is worth showing; a batch with none is free. -->
			<span
				v-if="batch.paid_batch"
				class="ms-auto shrink-0 text-sm-semibold text-ink-gray-9"
			>
				{{ batch.price }}
			</span>
		</div>
	</article>
</template>
<script setup>
import { computed } from 'vue'
import { Badge, Tooltip } from 'frappe-ui'
import { formatTime, getFormattedDateRange } from '@/utils'
import { formatTimezone, nextOccurrence } from '@/utils/timezone'
import CardLink from '@/components/CardLink.vue'
import { batchDetailsQuery } from '@/data/queries/batches'
import { vPrefetch } from '@/directives/prefetch'
import CardInstructors from '@/components/CardInstructors.vue'
import ProgressBar from '@/components/ProgressBar.vue'
import { enrollmentClosesLabel } from '@/utils/batchEnrollment'

const props = defineProps({
	batch: {
		type: Object,
		default: null,
	},
	to: {
		type: [Object, String],
		default: null,
	},
})

/** At most this many seats left is worth showing on the card. */
const FEW_SEATS = 5

const closesLabel = computed(() =>
	enrollmentClosesLabel(props.batch.enrollment_closes_on)
)

const breakdown = computed(() => props.batch.progress_breakdown || [])

const percent = (value) => `${Math.round(value)}%`

const timezone = computed(() =>
	formatTimezone(
		props.batch.timezone,
		nextOccurrence(props.batch.start_date, props.batch.end_date)
	)
)

const status = computed(() => {
	const { is_enrolled, seat_count, seats_left } = props.batch
	if (is_enrolled) return { theme: 'green', label: __('Enrolled') }
	if (!seat_count) return null
	if (seats_left <= 0) return { theme: 'red', label: __('Sold out') }
	if (seats_left > FEW_SEATS) return null
	return {
		theme: 'amber',
		label:
			seats_left == 1
				? __('1 seat left')
				: __('{0} seats left').format(seats_left),
	}
})
</script>
