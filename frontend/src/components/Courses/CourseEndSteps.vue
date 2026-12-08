<template>
	<section
		v-if="summary && (steps.length || canReview)"
		class="mt-2 border-t border-outline-gray-1 pt-2"
		data-testid="course-end-steps"
		:aria-label="__('Finish up')"
	>
		<div
			class="flex items-center gap-2 px-3 py-2 text-base-medium leading-5 text-ink-gray-9"
		>
			<span
				class="lucide-flag size-4 shrink-0 text-ink-gray-7"
				aria-hidden="true"
			/>
			<span class="flex-1">{{ __('Finish up') }}</span>
			<span v-if="steps.length" class="text-sm text-ink-gray-6">{{
				__('{0} of {1}').format(stepsDone, steps.length)
			}}</span>
		</div>

		<template v-for="step in steps" :key="step.key">
			<div
				class="flex w-full items-center gap-3 rounded-4 py-2 pe-3 ps-9 text-sm leading-5"
				:class="[
					step.state === 'locked' ? 'text-ink-gray-6' : 'text-ink-gray-8',
					step.state === 'due' ? 'bg-surface-gray-2 text-ink-gray-9' : '',
				]"
				:data-testid="`end-step-${step.key}`"
			>
				<span
					class="size-4 shrink-0 text-ink-gray-7"
					:class="step.icon"
					aria-hidden="true"
				/>
				<span class="flex-1 truncate">{{ step.label }}</span>
				<template v-if="step.state === 'locked'">
					<span class="text-xs text-ink-gray-6">{{ __('Required') }}</span>
					<span
						class="lucide-lock-keyhole size-4 shrink-0 text-ink-gray-4"
						aria-hidden="true"
					/>
					<span class="sr-only">{{ __('Locked') }}</span>
				</template>
				<template v-else-if="step.state === 'due'">
					<span
						class="size-2 shrink-0 rounded-full bg-surface-amber-7"
						aria-hidden="true"
					/>
					<span class="sr-only">{{ __('Needs you') }}</span>
				</template>
				<template v-else-if="step.state === 'short'">
					<span class="text-xs font-medium text-ink-amber-7">{{
						__('You have {0}%').format(summary.score)
					}}</span>
				</template>
				<template v-else-if="step.state === 'waiting'">
					<span class="text-xs text-ink-gray-6">{{ __('Waiting') }}</span>
					<span
						class="lucide-clock size-4 shrink-0 text-ink-gray-6"
						aria-hidden="true"
					/>
				</template>
				<template v-else>
					<span
						class="lucide-circle-check size-4 shrink-0 text-ink-green-8"
						aria-hidden="true"
					/>
					<span class="sr-only">{{ __('Done') }}</span>
				</template>
			</div>
			<div
				v-if="step.key === 'acknowledgement' && step.state === 'due'"
				class="mb-3 me-1 ms-9 mt-2.5 flex flex-col gap-3 rounded-6 border border-outline-gray-2 bg-surface-base p-3.5"
			>
				<p class="text-p-sm text-ink-gray-8">
					{{
						summary.acknowledgement_text ||
						__(
							'I understand what this course teaches and will follow it at work.'
						)
					}}
				</p>
				<Button
					class="self-start"
					variant="solid"
					:loading="acknowledging"
					:label="__('I understand')"
					@click="confirm"
				/>
			</div>
			<p
				v-if="step.key === 'score' && step.state === 'short'"
				class="mb-1 ps-16 text-xs text-ink-gray-6"
			>
				{{ __('Try the parts with the lowest score again') }}
			</p>
			<p
				v-if="step.key === 'sign_off' && step.state === 'waiting'"
				class="mb-1 ps-16 text-xs text-ink-gray-6"
			>
				{{ __('Your trainer checks this with you') }}
			</p>
		</template>
		<p v-if="lockedNote" class="mb-1 ps-16 text-xs text-ink-gray-6">
			{{ lockedNote }}
		</p>

		<template v-if="canReview">
			<button
				type="button"
				class="flex w-full items-center gap-3 rounded-4 py-2 pe-3 ps-9 text-start text-sm leading-5 text-ink-gray-8 hover:bg-surface-gray-2"
				:class="{ 'bg-surface-gray-2 text-ink-gray-9': rateOpen }"
				:aria-expanded="rateOpen"
				data-testid="end-step-rate"
				@click="rateOpen = !rateOpen"
			>
				<span
					class="lucide-star size-4 shrink-0 text-ink-gray-7"
					aria-hidden="true"
				/>
				<span class="flex-1 truncate">{{ __('Rate this course') }}</span>
				<span v-if="ownReview" class="text-xs text-ink-gray-6">{{
					__('You rated it {0} of 5').format(ownStars)
				}}</span>
				<span v-else class="text-xs text-ink-gray-6">{{ __('Optional') }}</span>
				<span
					class="lucide-chevron-right size-4 shrink-0 text-ink-gray-6 transition-transform rtl:rotate-180"
					:class="{ 'rotate-90 rtl:rotate-90': rateOpen }"
					aria-hidden="true"
				/>
			</button>
			<div
				v-if="rateOpen"
				class="mb-3 me-1 ms-9 mt-2.5 flex flex-col gap-3 rounded-6 border border-outline-gray-2 bg-surface-base p-3.5"
			>
				<Rating v-model="draft.rating" :label="__('Your rating')" />
				<FormControl
					v-model="draft.review"
					type="textarea"
					:rows="3"
					:label="__('What would make it better?')"
					:placeholder="__('Optional')"
					class="[&_textarea]:resize-none"
				/>
				<Button
					class="self-start"
					:variant="acknowledgementDue ? 'subtle' : 'solid'"
					:loading="saving"
					:disabled="!draft.rating"
					:label="__('Send')"
					@click="sendReview"
				/>
			</div>
		</template>
	</section>
</template>

<script setup lang="ts">
import {
	computed,
	inject,
	onBeforeUnmount,
	onMounted,
	reactive,
	ref,
	watch,
} from 'vue'
import type { Socket } from 'socket.io-client'
import { Button, FormControl, Rating, call, toast } from 'frappe-ui'
import { useCourseEndSteps } from '@/composables/useCourseEndSteps'
import { hasDoctypePermission } from '@/utils/doctypePermissions'
import { onLessonProgressMarked } from '@/utils/markLessonProgress'
import type { SessionUser } from '@/types'

/** A course's end steps under its lessons: confirming it, the sign-off and the rating. */
const props = defineProps<{ courseName: string; progress: number }>()

const user = inject<SessionUser>('$user')!
const {
	summary,
	load,
	acknowledge,
	lessonsDone,
	needsAcknowledgement,
	needsSignOff,
	acknowledgementDue,
} = useCourseEndSteps(() => props.courseName)

// A lesson completing changes what is open, so the steps follow the progress.
watch(
	() => [props.courseName, props.progress],
	() => load(),
	{ immediate: true }
)

// A quiz taken again or a role-play graded changes the score, not the progress.
const socket = inject<Socket | null>('$socket', null)
const onResult = (result: { course: string }) => {
	if (result.course === props.courseName) load()
}
let stopListeningForMarkedLessons: (() => void) | undefined
onMounted(() => {
	stopListeningForMarkedLessons = onLessonProgressMarked(onResult)
	socket?.on('lms_lesson_graded', onResult)
})
onBeforeUnmount(() => {
	stopListeningForMarkedLessons?.()
	socket?.off('lms_lesson_graded', onResult)
})

type StepState = 'locked' | 'due' | 'waiting' | 'short' | 'done'
interface Step {
	key: 'score' | 'acknowledgement' | 'sign_off'
	label: string
	icon: string
	state: StepState
}

const steps = computed<Step[]>(() => {
	const rows: Step[] = []
	if (!summary.value) return rows
	// A pass mark the learner has not reached says so, with their score, once the lessons are done.
	if (summary.value.passing_score)
		rows.push({
			key: 'score',
			label: __('Score {0}% or more').format(summary.value.passing_score),
			icon: 'lucide-target',
			state: summary.value.requirements.score
				? 'done'
				: lessonsDone.value
				? 'short'
				: 'locked',
		})
	if (summary.value.require_acknowledgement)
		rows.push({
			key: 'acknowledgement',
			label: __('Confirm you understand'),
			icon: 'lucide-shield-check',
			state: !needsAcknowledgement.value
				? 'done'
				: lessonsDone.value
				? 'due'
				: 'locked',
		})
	if (summary.value.require_sign_off)
		rows.push({
			key: 'sign_off',
			label: __('Sign-off in person'),
			icon: 'lucide-user-check',
			state: !needsSignOff.value
				? 'done'
				: lessonsDone.value && !needsAcknowledgement.value
				? 'waiting'
				: 'locked',
		})
	return rows
})
const stepsDone = computed(
	() => steps.value.filter((step) => step.state === 'done').length
)
const lockedNote = computed(() => {
	const locked = steps.value.filter((step) => step.state === 'locked').length
	if (!locked || lessonsDone.value) return ''
	return locked > 1
		? __('These open when every lesson is done')
		: __('Opens when every lesson is done')
})

const acknowledging = ref(false)
const confirm = async () => {
	acknowledging.value = true
	try {
		await acknowledge()
	} catch (err) {
		toast.error(
			(err as { messages?: string[] }).messages?.[0] ||
				__('Could not save that.')
		)
	} finally {
		acknowledging.value = false
	}
}

// A rating is open any time; the course page lists it with the others.
const canReview = computed(() =>
	hasDoctypePermission(user, 'LMS Course Review', 'create')
)
interface OwnReview {
	name: string
	rating: number
	review: string | null
}
const ownReview = ref<OwnReview | null>(null)
const ownStars = computed(() => Math.round((ownReview.value?.rating || 0) * 5))
const rateOpen = ref(false)
const reviewChecked = ref(false)
const draft = reactive({ rating: 0, review: '' })
const saving = ref(false)

const loadReview = async () => {
	if (!canReview.value || !user.data?.name) return
	const rows = await (
		call('frappe.client.get_list', {
			doctype: 'LMS Course Review',
			filters: { course: props.courseName, owner: user.data.name },
			fields: ['name', 'rating', 'review'],
			limit_page_length: 1,
		}) as Promise<OwnReview[]>
	).catch(() => [] as OwnReview[])
	ownReview.value = rows[0] || null
	reviewChecked.value = true
	draft.rating = ownStars.value
	draft.review = ownReview.value?.review || ''
}
watch(() => props.courseName, loadReview, { immediate: true })

// Once every lesson is done and nothing else waits on them, the rating asks once.
watch(
	() =>
		reviewChecked.value &&
		lessonsDone.value &&
		!acknowledgementDue.value &&
		!ownReview.value,
	(ask) => {
		if (ask && canReview.value) rateOpen.value = true
	}
)

// The doctype keeps the rating as a 0 to 1 fraction, as the review dialog does.
const sendReview = async () => {
	saving.value = true
	const fields = { rating: draft.rating / 5, review: draft.review }
	try {
		if (ownReview.value)
			await call('frappe.client.set_value', {
				doctype: 'LMS Course Review',
				name: ownReview.value.name,
				fieldname: fields,
			})
		else
			await call('frappe.client.insert', {
				doc: {
					doctype: 'LMS Course Review',
					course: props.courseName,
					...fields,
				},
			})
		await loadReview()
		rateOpen.value = false
		toast.success(__('Thanks for rating this course'))
	} catch (err) {
		toast.error(
			(err as { messages?: string[] }).messages?.[0] ||
				__('Could not save that.')
		)
	} finally {
		saving.value = false
	}
}
</script>
