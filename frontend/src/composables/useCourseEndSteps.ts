import { call } from 'frappe-ui'
import { computed, reactive } from 'vue'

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
}

// One copy per course, so the sidebar, the phone sheet and the lesson page agree.
const summaries = reactive(new Map<string, CourseEndSummary | null>())
const asking = new Map<string, Promise<void>>()

/** The steps after a course's last lesson: confirming it, the sign-off and the rating. */
export function useCourseEndSteps(course: () => string) {
	const summary = computed(() => summaries.get(course()) ?? null)

	const load = (): Promise<void> => {
		const name = course()
		if (!name) return Promise.resolve()
		const pending =
			asking.get(name) ??
			(call('lms.lms.ai.api.my_course_summary', { course: name }) as Promise<CourseEndSummary>)
				.then((data) => void summaries.set(name, data))
				// Someone who is not enrolled, such as a moderator, has no end steps.
				.catch(() => void summaries.set(name, null))
				.finally(() => asking.delete(name))
		asking.set(name, pending)
		return pending
	}

	const acknowledge = async () => {
		await call('lms.lms.ai.api.acknowledge_course', { course: course() })
		await load()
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
	const passed = computed(() => summary.value?.status === 'Passed')

	return {
		summary,
		load,
		acknowledge,
		lessonsDone,
		needsAcknowledgement,
		needsSignOff,
		acknowledgementDue,
		passed,
	}
}
