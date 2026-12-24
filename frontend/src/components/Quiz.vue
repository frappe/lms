<template>
	<AssessmentCard
		v-if="quiz.loading && !quiz.data"
		aria-busy="true"
		data-testid="quiz-skeleton"
	>
		<AssessmentCardHeader icon="lucide-circle-help" :title="__('Quiz')" />
		<div class="space-y-4 p-3.5">
			<Skeleton class="h-5 w-1/3 rounded-4" />
			<div class="grid grid-cols-2 gap-2 @lg:grid-cols-4">
				<Skeleton v-for="i in 4" :key="i" class="h-14 rounded-6" />
			</div>
			<div class="flex justify-end">
				<Skeleton class="h-8 w-24 rounded-4" />
			</div>
		</div>
	</AssessmentCard>
	<div
		v-else-if="quiz.data"
		ref="quizContainer"
		data-testid="quiz-fullscreen-container"
		class="quiz-container space-y-4 bg-surface-base"
		:class="{
			'fullscreen-quiz min-h-screen overflow-y-auto w-full p-4 md:py-8':
				isFullscreenActive,
		}"
	>
		<div
			:inert="isFullscreenLocked"
			:aria-hidden="isFullscreenLocked || undefined"
			data-testid="quiz-content-wrapper"
			class="space-y-4"
		>
			<AssessmentCard>
				<AssessmentCardHeader
					v-if="activeQuestion > 0 || quizSubmission.data"
					icon="lucide-circle-help"
					:title="__('Quiz')"
					:subtitle="
						activeQuestion > 0 && !quizSubmission.data
							? quizSubtitle
							: undefined
					"
				>
					<Badge
						v-if="proctoringRunning"
						data-testid="violation-count"
						size="sm"
						:theme="violationCount > 0 ? 'red' : 'green'"
					>
						<template #prefix>
							<span class="lucide-camera size-3" aria-hidden="true" />
						</template>
						{{
							__('{0} / {1} violations').format(
								violationCount,
								quiz.data.max_violations
							)
						}}
					</Badge>
					<!-- After a submit the result says it beside Try again. -->
					<span
						v-if="
							!preview &&
							attemptsReady &&
							attemptsLeft !== null &&
							!quizSubmission.data &&
							!scheduleBlocked
						"
						class="hidden text-xs text-ink-gray-6 sm:inline"
					>
						{{ attemptsLeftLabel(attemptsLeft) }}
					</span>
					<QuizTimer
						v-if="
							activeQuestion > 0 && !quizSubmission.data && quiz.data.duration
						"
						:seconds="timer"
						:duration-minutes="quiz.data.duration"
					/>
				</AssessmentCardHeader>

				<!-- The monitor runs detection and floats its camera over the page, so it
			     needs no room here; zero height, not display:none, so its first
			     video still plays while it starts. The count sits in the header. -->
				<div v-if="proctoringRunning" class="h-0 overflow-hidden">
					<ProctoringMonitor
						:active="proctoringActive"
						@violation="handleViolation"
						@warning="handleWarning"
						@camera-ready="() => {}"
						@camera-denied="() => {}"
					/>
				</div>

				<QuizStartCard
					v-if="activeQuestion == 0"
					v-model:camera-ready="cameraReady"
					:quiz="quiz.data"
					:question-count="questions.length"
					:preview="preview"
					:in-video="inVideo"
					:attempts-left="attemptsLeft"
					:attempts-ready="attemptsReady"
					:attempts-unknown="attemptsUnknown"
					:attempts-exhausted="attemptsExhausted"
					:attempts-loading="attempts.loading"
					:schedule-blocked="scheduleBlocked"
					:now="now"
					:is-fullscreen-enforced="isFullscreenEnforced"
					:fullscreen-entry-failed="fullscreenEntryFailed"
					:quiz-loading="quiz.loading"
					:is-starting="attemptLoading"
					@start="startQuiz"
					@retry-attempts="attempts.reload()"
					@violation="handleViolation"
					@warning="handleWarning"
				/>

				<div v-else-if="!quizSubmission.data">
					<QuizQuestionView
						v-if="currentRow && details"
						:key="activeQuestion"
						v-model="possibleAnswer"
						:details="details"
						:marks="currentRow.marks"
						:number="activeQuestion"
						:total="questions.length"
						:shows-answers="!!quiz.data.show_answers"
						:verdicts="verdicts"
						:selected-options="selectedOptions"
						:answered-earlier="answeredEarlier.includes(currentQuestion)"
						:is-marked-for-review="reviewQuestions.includes(activeQuestion)"
						:is-checking="isChecking"
						:is-submitting="isSubmitting"
						:preview="preview"
						@mark="markAnswer"
						@review="(checked) => markForReview(checked, activeQuestion)"
						@previous="goTo(activeQuestion - 1)"
						@check="check()"
						@next="
							quiz.data.show_answers ? nextQuestion() : goTo(activeQuestion + 1)
						"
						@submit="handleSubmitClick()"
					/>
				</div>

				<div v-else>
					<QuizResult
						ref="resultView"
						:result="quizSubmission.data"
						:passing-percentage="quiz.data.passing_percentage"
						:is-proctored="!!quiz.data.enable_proctoring"
						:max-violations="quiz.data.max_violations"
						:submission-reason="submissionReason"
						:attempts-remain="attemptsRemain"
						:attempts-left="attemptsLeft"
						:in-video="inVideo"
						@retry="resetQuiz()"
						@resume-video="props.backToVideo()"
					/>
					<div
						v-if="quiz.data.enable_proctoring && summaryLog.length"
						class="border-t border-outline-gray-1 p-3.5"
					>
						<QuizActivityLog :entries="summaryLog" />
					</div>
					<div
						v-if="isEmbeddedInLesson && lessonNav.offered"
						class="flex items-center border-t border-outline-gray-1 px-4 py-3 sm:px-6"
						data-testid="quiz-lesson-nav"
					>
						<LessonNavButtons
							:hasPrev="lessonNav.hasPrev"
							:hasNext="lessonNav.hasNext"
							:nextLocked="lessonNav.nextLocked"
							:courseName="lessonNav.courseName"
							:courseQuery="lessonNav.courseQuery"
							routeless
							@switch="lessonNav.go"
							@course="lessonNav.toCourse"
						/>
					</div>
				</div>
			</AssessmentCard>

			<div
				v-if="
					activeQuestion > 0 &&
					!quizSubmission.data &&
					quiz.data.enable_proctoring &&
					summaryLog.length
				"
				class="rounded-6 border border-outline-gray-2 p-3.5"
			>
				<QuizActivityLog :entries="summaryLog" />
			</div>

			<QuizQuestionNav
				v-if="activeQuestion > 0 && !quizSubmission.data"
				:total="questions.length"
				:active="activeQuestion"
				:attempted="attemptedQuestions"
				:reviewed="reviewQuestions"
				:shows-answers="!!quiz.data.show_answers"
				@go-to="goTo"
			/>

			<div
				v-if="
					quiz.data.show_submission_history &&
					attempts?.data &&
					attempts.data.length > 0
				"
				class="mt-10"
			>
				<QuizAttempts
					:attempts="attempts.data"
					:pass-mark="quiz.data.passing_percentage"
					:graded-later="!!quiz.data.is_open_ended"
				/>
			</div>
		</div>

		<QuizFullscreenModal
			:target="fullscreenTeleportTarget"
			:locked="isFullscreenLocked"
			:is-proctored="!!quiz.data.enable_proctoring"
			@return="goFullScreen"
			@leave="showFullscreenLeaveConfirmation = true"
		/>
	</div>
	<EmptyStateLayout
		v-else-if="quiz.error"
		data-testid="quiz-unavailable"
		name="quiz"
		:icon="noQuizAccess ? 'lucide-lock' : 'lucide-circle-alert'"
		width="lg"
		:title="quizErrorTitle"
		:description="
			noQuizAccess
				? __(
						'Only students in a course or batch that uses this quiz can take it. Ask your instructor to add you.'
				  )
				: __('Check your connection and try again.')
		"
	>
		<Button v-if="!noQuizAccess" :loading="quiz.loading" @click="quiz.reload()">
			{{ __('Try again') }}
		</Button>
	</EmptyStateLayout>
	<QuizDialogs
		v-model:submit-open="showSubmissionConfirmation"
		v-model:fullscreen-leave-open="showFullscreenLeaveConfirmation"
		v-model:leave-open="showLeaveConfirmation"
		:question-count="questions.length"
		:attempted-count="attemptedQuestions.length"
		@submit="submitQuiz()"
		@submit-and-leave="confirmFullscreenExitLeave"
		@answer-leave="answerLeave"
	/>
</template>
<script setup lang="ts">
import { Badge, Button, Skeleton, toast } from 'frappe-ui'
import { quizAnswerStorageKey } from '@/utils/quizStorage'
import {
	computed,
	inject,
	nextTick,
	onUnmounted,
	provide,
	ref,
	watch,
} from 'vue'
import { useFrappePostCall, useFrappeMutation } from '@/data'
import { useQuizFullscreen } from '@/composables/useQuizFullscreen'
import { useQuizLeaveGuard } from '@/composables/useQuizLeaveGuard'
import { sendSubmitBeacon } from '@/utils/quizBeacon'
import { useQuizContent } from '@/composables/useQuizContent'
import { useQuizSubmission } from '@/composables/useQuizSubmission'
import type { SubmissionReason } from '@/composables/useQuizSubmission'
import { useQuizHistory } from '@/composables/useQuizHistory'
import { useQuizProctoring } from '@/composables/useQuizProctoring'
import { useQuizAttempt } from '@/composables/useQuizAttempt'
import { useAssessmentSchedule } from '@/composables/useAssessmentSchedule'
import { markLessonProgress } from '@/utils/markLessonProgress'
import { resourceErrorMessage } from '@/utils/resource'
import QuizActivityLog from '@/components/Quiz/QuizActivityLog.vue'
import QuizAttempts from '@/components/QuizAttempts.vue'
import QuizDialogs from '@/components/Quiz/QuizDialogs.vue'
import QuizFullscreenModal from '@/components/Quiz/QuizFullscreenModal.vue'
import QuizQuestionNav from '@/components/Quiz/QuizQuestionNav.vue'
import QuizStartCard from '@/components/Quiz/QuizStartCard.vue'
import QuizQuestionView from '@/components/Quiz/QuizQuestionView.vue'
import QuizResult from '@/components/Quiz/QuizResult.vue'
import QuizTimer from '@/components/Quiz/QuizTimer.vue'
import ProctoringMonitor from '@/components/ProctoringMonitor.vue'
import EmptyStateLayout from '@/components/Layouts/EmptyStateLayout.vue'
import AssessmentCard from '@/components/Assessment/AssessmentCard.vue'
import AssessmentCardHeader from '@/components/Assessment/AssessmentCardHeader.vue'
import LessonNavButtons from '@/components/LessonNavButtons.vue'
import { lessonNav } from '@/utils/lessonNav'
import { attemptsLeftLabel, formatQuizSubtitle } from '@/utils/quizSummary'
import type { ExpiredQuizAttempt, QuizAttemptStart, SessionUser } from '@/types'

const props = withDefaults(
	defineProps<{
		quizName: string
		// Author preview: rendered as shipped, but writes nothing. A submission
		// here would be real, notify, and spend one of the author's attempts.
		preview?: boolean
		inVideo?: boolean
		backToVideo?: () => void
		isEmbeddedInLesson?: boolean
	}>(),
	{
		preview: false,
		inVideo: false,
		backToVideo: () => {},
		isEmbeddedInLesson: false,
	}
)

const user = inject<SessionUser>('$user')!
const {
	quiz,
	questions,
	questionsByName,
	noQuizAccess,
	errorTitle: quizErrorTitle,
	populateQuestions,
} = useQuizContent(() => props.quizName)
const {
	activeQuestion,
	attemptedQuestions,
	reviewQuestions,
	answeredEarlier,
	selectedOptions,
	possibleAnswer,
	verdicts,
	timer,
	currentQuestion,
	details,
	draft,
	getAnswers,
	check,
	isChecking,
	saveDraft,
	loadDraft,
	advance,
	markAnswer,
	recordAnswer,
	goTo,
	markForReview,
	begin,
	resume,
	reset: resetAttempt,
	secondsIntoAttempt,
	startTimer,
	stopTimer,
} = useQuizAttempt({
	storageKey: computed(() =>
		quizAnswerStorageKey(user.data?.name, quiz.data?.name)
	),
	questions,
	questionsByName,
	quizName: () => quiz.data?.name,
	showsAnswers: () => !!quiz.data?.show_answers,
	onExpire: () => {
		// A submit already on its way ends the attempt: let it go rather than
		// cancel it. If it fails, the learner resubmits, as after any failure;
		// an automatic retry could record a second submission (see onError).
		if (!inFlight()) submitQuiz('timer_expired')
	},
})
const currentRow = computed(() => questions.value[activeQuestion.value - 1])
const {
	attempts,
	attemptsLeft,
	attemptsReady,
	attemptsUnknown,
	attemptsExhausted,
	attemptsRemain,
} = useQuizHistory(
	() => quiz.data,
	() => props.preview
)
const showSubmissionConfirmation = ref(false)
// A proctored attempt in progress: the monitor is watching and the count shows.
const proctoringRunning = computed(
	() =>
		activeQuestion.value > 0 &&
		!quizSubmission.data &&
		!!quiz.data?.enable_proctoring
)
const {
	quizSubmission,
	isSubmitting,
	inFlight,
	beginSubmitting,
	endSubmitting,
	send,
} = useQuizSubmission({
	quizName: () => props.quizName,
	isPreview: () => props.preview,
	payload: (reason) => ({
		quiz: quiz.data?.name,
		results: draft.json(),
		violation_count: violationCount.value,
		submission_reason: reason,
		violation_events: serialiseViolationLog(),
	}),
	onSaved: (isSameQuiz) => {
		proctoringActive.value = false
		void exitFullscreenSafe()
		if (!isSameQuiz) return
		draft.clear()
		markLessonProgress()
		attempts.reload()
		stopTimer()
	},
	onFailed: () => restoreLockIfNeeded(),
})

const {
	isActive: proctoringActive,
	cameraReady,
	violationCount,
	violationLog,
	summaryLog,
	handleViolation,
	handleWarning,
	serialiseViolationLog,
	reset: resetProctoring,
} = useQuizProctoring({
	isRecording: () =>
		!submissionReason.value && !quizSubmission.loading && !quizSubmission.data,
	maxViolations: () => quiz.data?.max_violations ?? 0,
	secondsIntoAttempt: () => secondsIntoAttempt(),
	submission: () => quizSubmission.data?.submission,
	onLimit: () => submitQuiz('max_violations'),
})
const submissionReason = ref<SubmissionReason | ''>('')
let submitTimeout: ReturnType<typeof setTimeout> | undefined

const quizContainer = ref<HTMLElement | null>(null)
const showFullscreenLeaveConfirmation = ref(false)

const isFullscreenEnforced = computed(
	() =>
		!props.preview &&
		!props.inVideo &&
		!props.isEmbeddedInLesson &&
		!!quiz.data?.enforce_fullscreen
)

const isQuizInProgress = computed<boolean>(
	() =>
		activeQuestion.value > 0 &&
		!quizSubmission.data &&
		!isSubmitting.value &&
		!inFlight()
)

const {
	isFullscreenActive,
	fullscreenTeleportTarget,
	showFullscreenWarning,
	fullscreenEntryFailed,
	enterFullscreenForQuiz,
	exitFullscreenSafe,
	clearGraceTimer,
	restoreLockIfNeeded,
	resetFullscreenState,
} = useQuizFullscreen({
	quizContainer,
	isEnforced: isFullscreenEnforced,
	isQuizInProgress,
	isProctoringActive: computed(
		() => !!quiz.data?.enable_proctoring && proctoringActive.value
	),
	onViolation: (eventType) => handleViolation(eventType),
})

const isFullscreenLocked = computed(
	() =>
		isFullscreenEnforced.value &&
		activeQuestion.value > 0 &&
		!quizSubmission.data &&
		!isSubmitting.value &&
		!showSubmissionConfirmation.value &&
		!showLeaveConfirmation.value &&
		!showFullscreenLeaveConfirmation.value &&
		showFullscreenWarning.value
)

// Overlays portal into the full-screen container, or the top layer hides them.
provide(
	Symbol.for('frappe-ui:portal-target'),
	computed(() => (isFullscreenActive.value ? quizContainer.value : undefined))
)

const goFullScreen = async (): Promise<void> => {
	const entered = await enterFullscreenForQuiz()
	if (!entered) {
		toast.error(
			__(
				'Could not enter full-screen mode. Please allow full-screen mode and try again.'
			)
		)
	}
}

const confirmFullscreenExitLeave = (): void => {
	showFullscreenLeaveConfirmation.value = false
	showFullscreenWarning.value = false
	clearGraceTimer()
	recordAnswer()
	if (quiz.data?.enable_proctoring) {
		submissionReason.value = 'left_page'
		submitQuiz('left_page')
	} else {
		submitQuiz('manual')
	}
}

const { isConfirming: showLeaveConfirmation, answerLeave } = useQuizLeaveGuard({
	isGuarded: () => !props.preview && proctoringRunning.value,
	inFlight,
	submitAndLeave: () => {
		recordAnswer()
		submissionReason.value = 'left_page'
		beginSubmitting()
		const saving = inFlight()!
		send('left_page')
		return saving.then((saved) => {
			// The learner stays on a live attempt, and handleViolation ignores every
			// event while a submission reason is set, so proctoring would stop counting.
			if (!saved && submissionReason.value === 'left_page')
				submissionReason.value = ''
			return saved
		})
	},
	onPageHide: () => sendBeacon('browser_closed'),
	onBeforeUnload: (event) => {
		if (activeQuestion.value > 0 && !quizSubmission.data) {
			recordAnswer()
			event.preventDefault()
			event.returnValue = ''
		}
	},
})

onUnmounted(() => {
	clearGraceTimer()
	cancelDeferredSubmit()
})

// A request already in flight is this attempt's, so no beacon. A submit still in its
// 500ms wait would die with the page: the beacon takes it over, with its reason.
const sendBeacon = (reason: SubmissionReason): void => {
	if (props.preview) return
	if (submitTimeout) {
		clearTimeout(submitTimeout)
		submitTimeout = undefined
		reason = submissionReason.value || reason
	}
	if (
		activeQuestion.value > 0 &&
		!quizSubmission.loading &&
		!quizSubmission.data &&
		quiz.data
	)
		sendSubmitBeacon({
			quiz: quiz.data.name,
			results: draft.json(),
			violationCount: violationCount.value,
			reason,
			violationEvents: violationLog.value.length
				? serialiseViolationLog(false)
				: undefined,
		})
}

const setupTimer = () => {
	// resetQuiz() reaches here from the quizName watcher, which fires before the
	// new quiz has loaded — and on the very first navigation quiz.data is still
	// null. Throwing here would abort the watcher before it can reload.
	if (quiz.data?.duration) {
		timer.value = quiz.data.duration * 60
	}
}

const quizSubtitle = computed(() =>
	formatQuizSubtitle(
		questions.value.map(
			(row) => questionsByName.value[row.question]?.type ?? row.type
		),
		quiz.data?.passing_percentage
	)
)

const { now, scheduleBlockReason, scheduleBlocked } = useAssessmentSchedule(
	() => quiz.data,
	{
		opensOn: (date) => __('This quiz opens on {0}.').format(date),
		ended: () => __('The schedule for this quiz has ended.'),
	}
)

watch(scheduleBlockReason, (reason, previous) => {
	// Questions are withheld while blocked; once the window opens, refetch so
	// Start can load real prompts without a full page reload.
	if (previous && !reason && !Object.keys(questionsByName.value).length) {
		quiz.reload()
	}
})

watch(() => quiz.data, setupTimer, { immediate: true })

watch(
	() => quiz.data,
	() => {
		if (quiz.data) {
			populateQuestions()
		}
		if (quiz.data) attempts.reload()
		if (quiz.data?.max_attempts) resetQuiz({ refetch: false })
	}
)

watch(activeQuestion, (value) => {
	if (value <= 0 || !details.value) return
	if (
		!quiz.data?.show_answers ||
		answeredEarlier.value.includes(currentQuestion.value)
	)
		loadDraft()
})

// submitQuiz() defers the send() by 500ms so the last answer is in the draft
// first. Left pending, it fires against an unmounted or already-switched component and
// marks progress on the wrong lesson. A cancelled submit is no longer in flight, so the
// next one (the timer's own, on expiry) may go out; otherwise the attempt would be lost.
const cancelDeferredSubmit = (): void => {
	if (!submitTimeout) return
	clearTimeout(submitTimeout)
	submitTimeout = undefined
	endSubmitting(false)
}

const resultView = ref<InstanceType<typeof QuizResult> | null>(null)

watch(
	() => props.quizName,
	(newName) => {
		if (newName) {
			// The lesson-level quiz is not keyed at its mount site, so moving
			// between two lessons that both carry a quiz reuses this instance
			// instead of remounting it. Reloading alone leaves the previous
			// quiz's answers, flagged questions and submission on screen.
			stopTimer()
			cancelDeferredSubmit()
			resetQuiz({ refetch: false })
			// Only on a genuine quiz switch, never from resetQuiz() itself — that is
			// also the "Try Again" handler, and nulling attempts there leaves the
			// start card with neither a Start button nor the exceeded-attempts
			// message, both of which read attempts.data?.length.
			attempts.reset()
			// A submission already in flight is NOT aborted: the POST has reached the
			// server and the attempt is spent either way, so cancelling the client
			// would only hide the result. It is ignored instead, by submittedQuiz.
			quiz.reload()
		}
	}
)

// The server draws the attempt's questions and keeps its clock; resuming an
// open attempt returns the same draw and the time it has left.
const { call: startAttempt, loading: attemptLoading } = useFrappePostCall<{
	message: QuizAttemptStart | ExpiredQuizAttempt
}>('lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt.start_quiz_attempt')

const startAttemptMutation = useFrappeMutation({ run: startAttempt })

const startQuiz = async (): Promise<void> => {
	if (scheduleBlocked.value) return
	if (!quiz.data || !questions.value.length || quiz.loading) return
	if (isFullscreenEnforced.value && !isFullscreenActive.value) {
		const entered = await enterFullscreenForQuiz()
		if (!entered) {
			return
		}
	}
	// Neither in an author preview. Nothing may be submitted there, so a countdown
	// would reach zero with no way to end the attempt and the camera would stay on
	// with it, and a violation cap would do the same.
	if (props.preview) return begin()
	const name = quiz.data.name
	startAttemptMutation.run(
		{ quiz: name },
		{
			onSuccess({ message: data }) {
				if (data && 'expired_result' in data) {
					quizSubmission.data = data.expired_result
					draft.clear()
					activeQuestion.value = 1
					attempts.reload()
					void exitFullscreenSafe()
					return
				}
				questionsByName.value = {
					...questionsByName.value,
					...data.questions_by_name,
				}
				const rows = new Map(
					(quiz.data?.questions ?? []).map((row) => [row.question, row])
				)
				questions.value = data.questions
					.filter((name) => questionsByName.value[name])
					.map((name) => rows.get(name) ?? { question: name })
				if (data.seconds_left !== null) timer.value = data.seconds_left
				if (data.resumed) resume(data.questions, data.checked)
				else begin()
				if (quiz.data?.duration) {
					cancelDeferredSubmit()
					startTimer()
				}
				if (quiz.data?.enable_proctoring) proctoringActive.value = true
			},
			onError(error) {
				toast.error(
					resourceErrorMessage(error, __('Could not start the quiz.'))
				)
			},
		}
	)
}

// The summary replaces the question: focus it after a submit here, not on a loaded result.
watch(
	() => quizSubmission.data,
	async (submission) => {
		if (submission) void exitFullscreenSafe()
		if (!submission || !submissionReason.value) return
		await nextTick()
		resultView.value?.focus()
	}
)

const nextQuestion = (): void => {
	if (!quiz.data?.show_answers) return
	if (details.value?.type == 'Open Ended') saveDraft()
	advance()
}

const submitQuiz = (reason: SubmissionReason = 'manual'): void => {
	// One submit at a time: the timer can expire, or Submit be pressed, while a
	// submit (a leave, say) is still on its way, and a second would be recorded too.
	if (inFlight()) return
	showFullscreenWarning.value = false
	clearGraceTimer()
	void exitFullscreenSafe()
	beginSubmitting()
	submissionReason.value = reason
	if (!quiz.data?.show_answers) {
		if (details.value?.type == 'Open Ended' || getAnswers().length) {
			saveDraft()
		}
		submitTimeout = setTimeout(() => {
			submitTimeout = undefined
			send(reason)
		}, 500)
		return
	}
	send(reason)
}

// A retake (refetch) asks for a personal pick's next questions. Callers that
// already have the quiz's fresh data pass refetch false: reloading from the
// quiz.data watcher would fire it again, forever.
const resetQuiz = ({ refetch = true }: { refetch?: boolean } = {}) => {
	resetAttempt()
	quizSubmission.data = null
	resetProctoring()
	endSubmitting(false)
	submissionReason.value = ''
	showFullscreenLeaveConfirmation.value = false
	resetFullscreenState()
	void exitFullscreenSafe()
	// An AI course's check picks this learner's questions per attempt: the pick shown last time
	// has its answers revealed, so a retake asks the server for the next one.
	if (refetch && quiz.data?.personal_pick) {
		return quiz.reload()
	}
	populateQuestions()
	setupTimer()
}

const handleSubmitClick = (): void => {
	if (quiz.data?.show_answers) return submitQuiz()
	recordAnswer()
	showSubmissionConfirmation.value = true
}
</script>
