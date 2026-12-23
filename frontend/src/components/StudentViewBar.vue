<template>
	<div
		ref="bar"
		class="@container sticky top-0 z-10 flex shrink-0 items-center justify-between gap-2 border-b border-outline-gray-2 bg-surface-base px-5 py-2"
		role="region"
		:aria-label="__('Student view')"
	>
		<div class="flex min-w-0 items-center gap-2 text-p-sm text-ink-gray-7">
			<span class="lucide-eye size-4 shrink-0" />
			<span class="whitespace-nowrap text-p-sm-medium text-ink-gray-9">
				{{ __('Student view') }}
			</span>
			<!-- Only where the bar has room for it: never on a phone, nor beside Flow. -->
			<span class="hidden truncate @4xl:inline">
				· {{ __('Nothing you do here is saved to a real learner') }}
			</span>
		</div>
		<div class="flex shrink-0 items-center gap-2">
			<Button
				v-if="mode === 'enrolled'"
				variant="ghost"
				:loading="resetting"
				:aria-label="__('Reset progress')"
				:icon="isMobile ? 'lucide-rotate-ccw' : undefined"
				:icon-left="isMobile ? undefined : 'lucide-rotate-ccw'"
				@click="showReset = true"
			>
				{{ __('Reset progress') }}
			</Button>
			<TabButtons v-model="mode" :options="modes" />
			<Button
				variant="outline"
				:aria-label="__('Exit student view')"
				:icon="isMobile ? 'lucide-x' : undefined"
				:icon-left="isMobile ? undefined : 'lucide-x'"
				@click="emit('exit')"
			>
				{{ __('Exit') }}
			</Button>
		</div>
	</div>
	<Dialog
		v-model:open="showReset"
		:title="__('Reset your progress?')"
		:message="resetMessage"
		:actions="[
			{
				label: __('Reset progress'),
				variant: 'solid',
				theme: 'red',
				onClick: resetProgress,
			},
		]"
	/>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Button, Dialog, TabButtons, toast } from 'frappe-ui'
import { useFrappePostCall, useFrappeMutation } from '@/data'
import { useScreenSize } from '@/utils/composables'
import { useStickyStackHeight } from '@/composables/useStickyStackHeight'
import { resourceErrorMessage } from '@/utils/resource'
import type { StudentViewMode } from '@/composables/useStudentView'

/**
 * Student view controls. Enrolled gives the instructor a real enrollment of
 * their own, so lessons, quizzes and progress behave as for a learner.
 */
const props = defineProps<{
	doctype: 'LMS Course' | 'LMS Batch'
	name: string
}>()
const emit = defineEmits<{ exit: []; change: [] }>()
const mode = defineModel<StudentViewMode>({ required: true })

const showReset = ref(false)
const { isMobile } = useScreenSize()

// It wraps to two rows on phones, so its height is measured.
const bar = ref<HTMLElement | null>(null)
useStickyStackHeight(bar, '--student-view-bar-h')

const MODES = [
	{
		label: __('Not enrolled'),
		value: 'not-enrolled',
		iconLeft: 'lucide-user-round',
	},
	{
		label: __('Enrolled'),
		value: 'enrolled',
		iconLeft: 'lucide-user-round-check',
	},
]

// Icons alone on a phone, so the bar keeps to one row; each keeps its label as its name.
const modes = computed(() =>
	isMobile.value
		? MODES.map(({ iconLeft, ...mode }) => ({ ...mode, icon: iconLeft }))
		: MODES
)

const resetMessage = computed(() =>
	props.doctype === 'LMS Batch'
		? __(
				'This deletes your completed lessons, quiz and assignment submissions in every course of this batch. Learners are not affected. This cannot be undone.'
		  )
		: __(
				'This deletes your completed lessons, quiz and assignment submissions in this course. Learners are not affected. This cannot be undone.'
		  )
)

const params = () => ({ doctype: props.doctype, name: props.name })
const { call: enroll } = useFrappePostCall<{ message: boolean }>(
	'lms.lms.student_view.enroll_self'
)
const { call: reset, loading: resetting } = useFrappePostCall(
	'lms.lms.student_view.reset_own_progress'
)

function failed(error: unknown): void {
	toast.error(resourceErrorMessage(error))
}

const enrollSelf = useFrappeMutation({
	run: () => enroll(params()),
	onError(error) {
		mode.value = 'not-enrolled'
		failed(error)
	},
})
const progressReset = useFrappeMutation({
	run: () => reset(params()),
	onSuccess() {
		toast.success(__('Your progress was reset'))
		emit('change')
	},
	onError: failed,
})

// Waits for the name: a page arriving in enrolled mode may not have loaded
// its course yet, and enrolling into nothing fails back to not enrolled.
watch(
	[mode, () => props.name],
	([value, name], before) => {
		if (value !== 'enrolled' || !name) return
		// Arriving on Enrolled is not a switch to it, also when the name comes after the page.
		const was = before?.[0]
		const switched = was !== undefined && was !== value
		enrollSelf.run(undefined, {
			// Someone already enrolled who arrives on Enrolled got the page as a learner on
			// its first load. Loading it again made a lesson with Lumi open twice, and Start
			// then waited for both. A switch to Enrolled always tells the page.
			onSuccess: ({ message: enrolled }) => {
				if (enrolled || switched) emit('change')
			},
		})
	},
	{ immediate: true }
)

function resetProgress(): void {
	showReset.value = false
	progressReset.run()
}
</script>
