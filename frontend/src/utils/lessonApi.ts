import { useFrappe } from '@/data'

/** What a learner answered in a moment during a lesson with Lumi, counted against its key idea. */
export interface Moment {
	idea: number | null
	correct: boolean
}

const AI = 'lms.lms.ai.api.'

const post = <T = any>(method: string, params: Record<string, unknown>) =>
	useFrappe()
		.call.post<{ message: T }>(`${AI}${method}`, params)
		.then(({ message }) => message)

/** What a lesson with Lumi, a scenario or a role-play asks the server, by the lesson's name. */
export const lessonApi = {
	prepare: (lesson: string, poll = false) =>
		post('prepare_lesson_conversation', { lesson, poll: poll ? 1 : 0 }),
	// `mode` is how the learner chose to answer, for product events only.
	startTeaching: (lesson: string, mode: StartMode): Promise<string> =>
		post<string>('start_lesson_teaching', { lesson, mode }),
	recordMoment: (lesson: string, moment: Moment) =>
		post('record_lesson_moment', { lesson, ...moment }),
	startRoleplay: (lesson: string, mode: StartMode): Promise<string> =>
		post<string>('start_lesson_roleplay', { lesson, mode }),
	finishRoleplay: (lesson: string) =>
		post('finish_lesson_roleplay', { lesson }),
	submitScenario: (lesson: string, choice: number) =>
		post('submit_scenario', { lesson, choice }),
}

/** Speak or type, or unavailable where the browser cannot record. */
export type StartMode = 'speak' | 'type' | 'unavailable'
