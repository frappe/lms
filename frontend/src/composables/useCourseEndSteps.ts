import type { Socket } from 'socket.io-client'
import { computed, reactive } from 'vue'
import { onLessonProgressMarked } from '@/utils/markLessonProgress'
import { useFrappe } from '@/data'

/** What `my_course_summary` says about the steps that close an AI course. */
export interface CourseEndSummary {
	status: 'Passed' | 'In Progress' | 'Not Started'
	requirements: {
		lessons: boolean
		score: boolean
		acknowledgement: boolean
		sign_off: boolean
	}
	score: number
	passing_score: number | null
	require_acknowledgement: 0 | 1
	require_sign_off: 0 | 1
	acknowledged_on: string | null
	signed_off_by: string | null
	acknowledgement_text: string | null
	/** Each lesson's result, for an older course's Finish lesson. */
	lessons: Record<string, any>[]
}

// One copy per course, so the sidebar, the phone sheet and the lesson page agree.
const summaries = reactive(new Map<string, CourseEndSummary | null>())
const errors = reactive(new Map<string, string>())
const asking = new Map<string, Promise<void>>()

/** The steps after a course's last lesson: confirming it, the sign-off and the rating. */
export function useCourseEndSteps(course: () => string) {
	const { call } = useFrappe()
	const summary = computed(() => summaries.get(course()) ?? null)
	/** Why the summary did not load, in the server's words when it gave any. */
	const error = computed(() => errors.get(course()) ?? '')

	const load = (): Promise<void> => {
		const name = course()
		if (!name) return Promise.resolve()
		const pending =
			asking.get(name) ??
			call
				.post<{ message: CourseEndSummary }>(
					'lms.lms.ai.api.my_course_summary',
					{
						course: name,
					}
				)
				.then(({ message }) => {
					summaries.set(name, message)
					errors.delete(name)
				})
				// Someone who is not enrolled, such as a moderator, has no end steps.
				.catch((err: { messages?: string[] }) => {
					summaries.set(name, null)
					errors.set(
						name,
						err?.messages?.[0] || __('Your results could not load.')
					)
				})
				.finally(() => asking.delete(name))
		asking.set(name, pending)
		return pending
	}

	const acknowledge = async () => {
		await call.post('lms.lms.ai.api.acknowledge_course', { course: course() })
		await load()
	}

	/**
	 * Reload when a quiz is taken again or a role-play is graded: the score changes then, and the
	 * progress does not. Returns how to stop.
	 */
	const followResults = (
		socket: Socket | null | undefined,
		when: () => boolean = () => true
	): (() => void) => {
		const onResult = (result: { course: string }) => {
			if (result.course === course() && when()) load()
		}
		const stopMarked = onLessonProgressMarked(onResult)
		socket?.on('lms_lesson_graded', onResult)
		return () => {
			stopMarked()
			socket?.off('lms_lesson_graded', onResult)
		}
	}

	const lessonsDone = computed(() => !!summary.value?.requirements.lessons)
	const needsAcknowledgement = computed(
		() =>
			!!summary.value?.require_acknowledgement && !summary.value.acknowledged_on
	)
	const needsSignOff = computed(
		() => !!summary.value?.require_sign_off && !summary.value.signed_off_by
	)
	// The step the learner can take now; a sign-off waits on someone else.
	const acknowledgementDue = computed(
		() => lessonsDone.value && needsAcknowledgement.value
	)
	// Every lesson is done and the score is under the course's pass mark.
	const scoreShort = computed(
		() =>
			lessonsDone.value &&
			!!summary.value?.passing_score &&
			!summary.value.requirements.score
	)
	// How many steps wait on the learner; a sign-off waits on someone else.
	const stepsDue = computed(
		() => Number(scoreShort.value) + Number(acknowledgementDue.value)
	)
	const passed = computed(() => summary.value?.status === 'Passed')

	return {
		summary,
		error,
		load,
		acknowledge,
		followResults,
		lessonsDone,
		needsAcknowledgement,
		needsSignOff,
		acknowledgementDue,
		scoreShort,
		stepsDue,
		passed,
	}
}
