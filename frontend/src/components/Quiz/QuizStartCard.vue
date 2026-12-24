<template>
	<div>
		<!-- What the quiz is comes first, then the rules for taking it. -->
		<!-- Before it opens and after it closes the quiz can't be taken, so its
				     numbers and rules stay hidden and the notice says when. -->
		<div
			class="space-y-4 px-5 pb-4 pt-5 @lg:px-6 @lg:pt-6"
			:class="{
				'border-b border-outline-gray-1': !scheduleBlocked || inVideo,
			}"
		>
			<!-- One card: what it is, then what taking it involves. -->
			<div data-quiz-heading class="flex items-center gap-4">
				<span
					class="flex size-11 shrink-0 items-center justify-center rounded-7 bg-surface-gray-2"
					aria-hidden="true"
				>
					<span class="lucide-circle-help size-5 text-ink-gray-7" />
				</span>
				<div class="min-w-0">
					<div class="text-p-sm text-ink-gray-6">{{ __('Quiz') }}</div>
					<div class="text-xl-semibold text-ink-gray-9">
						{{ quiz.title }}
					</div>
				</div>
			</div>
			<QuizStats
				v-if="!scheduleBlocked"
				:questions="questionCount"
				:duration="quiz.duration"
				:passingPercentage="quiz.passing_percentage"
				:attemptsLeft="preview ? null : attemptsLeft"
				:maxAttempts="preview ? quiz.max_attempts : null"
				:attemptsLoading="!attemptsReady"
			/>
			<Alert
				v-if="scheduleNotice"
				data-testid="quiz-schedule-notice"
				:data-state="scheduleNotice.state"
				:theme="scheduleNotice.theme"
				:icon="SCHEDULE_ICONS[scheduleNotice.state]"
				:title="scheduleNotice.title"
				:description="scheduleNotice.description"
			/>
		</div>

		<div
			v-if="
				introTips.length &&
				questionCount &&
				!attemptsExhausted &&
				!scheduleBlocked
			"
			class="space-y-2.5 px-5 pt-4 @lg:px-6"
		>
			<div class="text-base-semibold text-ink-gray-9">
				{{ __('Before you start') }}
			</div>
			<ul class="space-y-1.5">
				<li
					v-for="(tip, index) in introTips"
					:key="index"
					class="flex items-start gap-x-3 text-p-base text-ink-gray-7"
				>
					<span
						:class="tip.icon"
						class="mt-0.5 size-4 shrink-0 text-ink-gray-5"
						aria-hidden="true"
					/>
					<span>{{ tip.text }}</span>
				</li>
			</ul>
		</div>

		<div
			v-if="!scheduleBlocked"
			class="space-y-3 px-5 pb-5 pt-4 @lg:px-6 @lg:pb-6"
		>
			<template v-if="!questionCount">
				<p class="text-p-base text-ink-gray-6">
					{{ __('This quiz has no questions available yet.') }}
				</p>
			</template>
			<template v-else-if="attemptsUnknown">
				<p class="text-p-base text-ink-gray-6">
					{{
						__("Your past attempts didn't load. Try again to start the quiz.")
					}}
				</p>
				<div class="flex items-center gap-2">
					<Button :loading="attemptsLoading" @click="emit('retryAttempts')">
						{{ __('Try again') }}
					</Button>
				</div>
			</template>
			<template v-else-if="attemptsExhausted">
				<FeedbackBanner :correct="false">
					{{
						__(
							"You've used all {0} {1} for this quiz. Reach out to your instructor if you need to try again."
						).format(
							quiz.max_attempts,
							quiz.max_attempts == 1 ? __('attempt') : __('attempts')
						)
					}}
				</FeedbackBanner>
			</template>
			<div
				v-if="
					quiz.enable_proctoring &&
					attemptsReady &&
					!attemptsExhausted &&
					!scheduleBlocked
				"
				class="-mx-3.5 -mt-3.5 grid border-b border-outline-gray-1 @2xl:grid-cols-2 @2xl:divide-x @2xl:divide-outline-gray-1 rtl:divide-x-reverse"
			>
				<!-- One band split by a divider, not two boxed cards: the quiz card
						     is the only box. It is the first thing in this section whenever it
						     shows, hence the negative top margin against the rules above. -->
				<div
					class="flex flex-col gap-3 border-b border-outline-gray-1 p-3.5 md:border-b-0"
				>
					<div class="text-sm-semibold text-ink-gray-8">
						{{ __('Camera Setup') }}
					</div>
					<div class="flex min-h-[18rem] flex-1 flex-col md:min-h-0">
						<ProctoringMonitor
							class="flex min-h-0 flex-1 flex-col"
							:active="false"
							@camera-ready="cameraReady = true"
							@camera-lost="cameraReady = false"
							@camera-denied="() => {}"
							@violation="
								(type: string, frame?: string | null) =>
									emit('violation', type, frame)
							"
							@warning="
								(type: string, frame?: string | null) =>
									emit('warning', type, frame)
							"
						/>
					</div>
				</div>

				<div class="flex flex-col gap-1 p-3.5">
					<div class="text-sm-semibold text-ink-gray-8">
						{{ __('Proctoring Rules') }}
					</div>
					<div class="divide-y divide-outline-gray-1">
						<div
							v-for="rule in proctoringRules"
							:key="rule.icon"
							class="flex items-start gap-3 py-2.5"
						>
							<span
								:class="rule.icon"
								class="mt-0.5 size-4 shrink-0 text-ink-gray-5"
							/>
							<div>
								<div class="text-sm text-ink-gray-8">
									{{ rule.title }}
								</div>
								<div class="mt-0.5 text-p-sm text-ink-gray-6">
									{{ rule.hint }}
								</div>
							</div>
						</div>
						<div class="flex items-start gap-3 py-2.5">
							<span
								class="lucide-alert-triangle mt-0.5 size-4 shrink-0 text-ink-orange-4"
							/>
							<div class="text-p-sm text-ink-orange-5">
								{{
									__(
										'After {0} {1}, the quiz will be automatically submitted.'
									).format(
										quiz.max_violations,
										quiz.max_violations == 1
											? __('violation')
											: __('violations')
									)
								}}
							</div>
						</div>
					</div>
				</div>
			</div>

			<!-- Alert for non-proctored full-screen enforced quizzes -->
			<Alert
				v-if="
					isFullscreenEnforced &&
					!isDeviceFullscreenSupported &&
					attemptsReady &&
					!attemptsExhausted &&
					!scheduleBlocked
				"
				theme="red"
				data-testid="fullscreen-unsupported-alert"
				:title="__('Full-screen mode not supported')"
				:description="
					__(
						'This quiz requires full-screen mode, which is not supported on this device or browser. Please use a supported browser to take this quiz.'
					)
				"
				class="mb-4"
			/>
			<Alert
				v-else-if="
					isFullscreenEnforced &&
					fullscreenEntryFailed &&
					attemptsReady &&
					!attemptsExhausted &&
					!scheduleBlocked
				"
				theme="red"
				data-testid="fullscreen-entry-error-alert"
				:title="__('Could not enter full-screen mode')"
				:description="
					__(
						'Full-screen mode is required to start this quiz. Please allow full-screen mode and try again.'
					)
				"
				class="mb-4"
			/>
			<Alert
				v-else-if="
					!quiz.enable_proctoring &&
					isFullscreenEnforced &&
					attemptsReady &&
					!attemptsExhausted &&
					!scheduleBlocked
				"
				theme="blue"
				:title="__('Full-screen required')"
				:description="
					__(
						'This quiz requires full-screen mode. Starting the quiz will enter full-screen mode.'
					)
				"
				class="mb-4"
			/>

			<!-- Last, after the camera and the rules: the learner reads them and sees the
					     camera turn ready on the way to the button it unlocks. -->
			<div
				v-if="
					questionCount &&
					attemptsReady &&
					!attemptsExhausted &&
					!scheduleBlocked
				"
				class="flex flex-wrap items-center justify-between gap-3"
			>
				<span class="text-sm text-ink-gray-6">
					<template v-if="quiz.enable_proctoring && !cameraReady">
						{{
							__('Position your face in the camera to enable the start button.')
						}}
					</template>
				</span>
				<div class="flex items-center gap-2">
					<!-- A personal retake reloads for its new questions; it starts once they are in. -->
					<Button
						variant="solid"
						:loading="quizLoading || isStarting"
						:disabled="
							quizLoading ||
							(!!quiz.enable_proctoring && !cameraReady) ||
							(isFullscreenEnforced && !isDeviceFullscreenSupported)
						"
						@click="emit('start')"
					>
						{{ __('Start Quiz') }}
					</Button>
				</div>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Alert, Button } from 'frappe-ui'
import { CalendarClock, Lock, Timer } from 'lucide-vue-next'
import FeedbackBanner from '@/components/Assessment/FeedbackBanner.vue'
import QuizStats from '@/components/Assessment/QuizStats.vue'
import ProctoringMonitor from '@/components/ProctoringMonitor.vue'
import { isFullscreenSupported } from '@/utils/proctoring'
import { quizScheduleNotice } from '@/utils/quizSchedule'
import type { QuizDetails } from '@/types'

const props = defineProps<{
	quiz: QuizDetails
	questionCount: number
	preview: boolean
	inVideo: boolean
	attemptsLeft: number | null
	attemptsReady: boolean
	attemptsUnknown: boolean
	attemptsExhausted: boolean
	attemptsLoading: boolean
	scheduleBlocked: boolean
	now: Date
	isFullscreenEnforced: boolean
	fullscreenEntryFailed: boolean
	quizLoading: boolean
	isStarting: boolean
}>()

const cameraReady = defineModel<boolean>('cameraReady', { required: true })

const emit = defineEmits<{
	start: []
	retryAttempts: []
	violation: [eventType: string, frame?: string | null]
	warning: [eventType: string, frame?: string | null]
}>()

const isDeviceFullscreenSupported = isFullscreenSupported()

// Each tip with the icon that says what it is about.
interface Tip {
	icon: string
	text: string
}

const introTips = computed<Tip[]>(() => {
	const proctored = props.quiz.enable_proctoring
	const tips: Tip[] = []
	if (props.inVideo)
		tips.push({
			icon: 'lucide-play',
			text: __('Complete the quiz to continue the video.'),
		})
	if (!proctored) {
		tips.push(
			{
				icon: 'lucide-flag',
				text: __(
					'Use "Mark for Review" to flag questions you want to revisit before submitting.'
				),
			},
			{
				icon: 'lucide-list',
				text: __(
					'Answer all questions before you submit. You can navigate freely between them.'
				),
			}
		)
	}
	tips.push({
		icon: 'lucide-circle-alert',
		text: proctored
			? __(
					'Closing, refreshing or leaving this page will submit your quiz automatically.'
			  )
			: __(
					'Closing or refreshing the page will submit your quiz automatically.'
			  ),
	})
	if (props.quiz.duration) {
		tips.push({
			icon: 'lucide-timer',
			text: __('The timer starts as soon as you begin.'),
		})
	}
	if (!proctored && props.quiz.duration) {
		tips.push({
			icon: 'lucide-alarm-clock',
			text: __(
				'The quiz will be submitted automatically when the timer runs out.'
			),
		})
	}
	if (props.quiz.enable_negative_marking) {
		tips.push({
			icon: 'lucide-minus-circle',
			text: __('Wrong answers deduct {0} {1}.').format(
				props.quiz.marks_to_cut,
				props.quiz.marks_to_cut == 1 ? __('mark') : __('marks')
			),
		})
	}
	return tips
})

const proctoringRules = computed(() => [
	{
		icon: 'lucide-eye-off',
		title: __('Face must be visible'),
		hint: __('Looking away for too long counts as a violation.'),
	},
	{
		icon: 'lucide-users',
		title: __('One person only'),
		hint: __('Multiple faces in the frame will be flagged.'),
	},
	{
		icon: 'lucide-monitor-x',
		title: __('Stay on this tab'),
		hint: __('Switching tabs or minimizing the window is flagged immediately.'),
	},
	{
		icon: 'lucide-camera-off',
		title: __('Keep camera connected'),
		hint: __('Disconnecting your camera counts as a violation.'),
	},
])

const SCHEDULE_ICONS = {
	not_started: CalendarClock,
	open: CalendarClock,
	closing_soon: Timer,
	ended: Lock,
}

// While the quiz is open the notice sits beside Start, so it goes when there
// is nothing to start.
const scheduleNotice = computed(() => {
	if (
		!props.scheduleBlocked &&
		(!props.questionCount || props.attemptsExhausted)
	)
		return null
	return quizScheduleNotice(props.quiz, props.now)
})
</script>
