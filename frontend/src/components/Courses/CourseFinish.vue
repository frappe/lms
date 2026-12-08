<template>
	<div v-if="summary" class="max-w-[632px]">
		<div
			class="flex size-11 items-center justify-center rounded-full bg-surface-gray-2"
		>
			<span
				class="size-5 text-ink-gray-7"
				:class="passed ? 'lucide-party-popper' : 'lucide-flag'"
				aria-hidden="true"
			/>
		</div>
		<h2 class="mt-4 text-xl-semibold text-ink-gray-9">
			{{ passed ? __('You passed') : __('Almost there') }}
		</h2>
		<p class="mt-2 text-p-base text-ink-gray-7">
			{{
				passed
					? __('Well done. You can come back to any lesson at any time.')
					: nextStep
			}}
		</p>

		<div class="mt-8 text-p-sm text-ink-gray-6">{{ __('How it went') }}</div>
		<div class="mt-1 divide-y divide-outline-gray-1">
			<div
				v-for="row in rows"
				:key="row.key"
				class="flex items-center justify-between gap-4 py-3 text-p-base"
			>
				<button
					v-if="row.number && !row.done"
					type="button"
					class="truncate text-start text-ink-gray-9 underline decoration-[var(--outline-gray-3)] underline-offset-4 hover:decoration-[var(--ink-gray-6)]"
					@click="open(row.number)"
				>
					{{ row.label }}
				</button>
				<span v-else class="truncate text-ink-gray-9">{{ row.label }}</span>
				<span class="shrink-0 tabular-nums text-ink-gray-7">{{
					row.value
				}}</span>
			</div>
			<div class="flex items-center justify-between gap-4 py-3 text-p-base">
				<span class="font-medium text-ink-gray-9">{{ __('Your score') }}</span>
				<span class="shrink-0 font-medium tabular-nums text-ink-gray-9"
					>{{ summary.score }}%</span
				>
			</div>
		</div>

		<div
			v-if="summary.require_acknowledgement"
			class="mt-6 rounded-7 bg-surface-gray-1 p-4"
		>
			<p class="text-p-base text-ink-gray-8">
				{{ summary.acknowledgement_text }}
			</p>
			<Button
				v-if="!summary.acknowledged_on"
				class="mt-3"
				:loading="acknowledging"
				:label="__('I understand')"
				@click="acknowledge"
			/>
			<p v-else class="mt-2 text-p-sm text-ink-gray-6">
				{{ __('You confirmed this.') }}
			</p>
		</div>
		<p
			v-if="summary.require_sign_off && !summary.signed_off_by"
			class="mt-4 text-p-sm text-ink-gray-6"
		>
			{{ __('Someone who runs this course will check it with you in person.') }}
		</p>
	</div>
	<div v-else-if="error" class="text-p-base text-ink-gray-7">{{ error }}</div>
	<div v-else class="h-64 animate-pulse rounded-7 bg-surface-gray-1" />
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, inject } from 'vue'
import type { Socket } from 'socket.io-client'
import { Button, call, toast } from 'frappe-ui'
import { useCourseEndSteps } from '@/composables/useCourseEndSteps'

const props = defineProps<{ course: string }>()
const socket = inject<Socket | null>('$socket', null)

const summary = ref<Record<string, any> | null>(null)
const error = ref('')
const acknowledging = ref(false)

const load = async () => {
	try {
		summary.value = await call('lms.lms.ai.api.my_course_summary', {
			course: props.course,
		})
	} catch (err) {
		error.value =
			(err as { messages?: string[] }).messages?.[0] ||
			__('Your results could not load.')
	}
}

const passed = computed(() => summary.value?.status === 'Passed')

// Every lesson but this one: the Finish lesson completes on its own when opened.
const left = computed(
	() => (summary.value?.lessons || []).filter((row: any) => !row.done).length
)
const nextStep = computed(() => {
	if (left.value)
		return left.value === 1
			? __('Finish the 1 part left to complete this course.')
			: __('Finish the {0} parts left to complete this course.').format(
					left.value
			  )
	if (summary.value?.requirements && !summary.value.requirements.score)
		return __(
			'You need {0}% to pass. Try the parts with the lowest score again.'
		).format(summary.value.passing_score)
	return __('One more step below, then you are done.')
})

const valueFor = (row: any): string => {
	if (row.grading) return __('Grading')
	if (!row.done) return row.started ? __('In progress') : __('Not done yet')
	if (row.kind === 'lumi')
		return __('{0} of {1} understood').format(row.confirmed, row.total)
	return row.score !== null && row.score !== undefined
		? `${row.score}%`
		: __('Done')
}

const rows = computed(() =>
	(summary.value?.lessons || []).map((row: any) => ({
		key: row.name,
		number: row.number,
		done: row.done,
		label: row.kind === 'lumi' ? __('Key ideas') : row.title,
		value: valueFor(row),
	}))
)

const open = (number: string) =>
	window.dispatchEvent(new CustomEvent('lms:lesson-open', { detail: number }))

const endSteps = useCourseEndSteps(() => props.course)

const acknowledge = async () => {
	acknowledging.value = true
	try {
		// Through the shared end steps, so the lesson sidebar and its notice update with it.
		await endSteps.acknowledge()
		await load()
	} catch (err) {
		toast.error((err as Error).message)
	} finally {
		acknowledging.value = false
	}
}

// A role-play graded while this is open, or the lesson marked done, brings the totals up to date.
const refresh = () => load()
onMounted(() => {
	load()
	socket?.on('lms_lesson_graded', refresh)
	socket?.on('update_lesson_progress', refresh)
})
onBeforeUnmount(() => {
	socket?.off('lms_lesson_graded', refresh)
	socket?.off('update_lesson_progress', refresh)
})
</script>
