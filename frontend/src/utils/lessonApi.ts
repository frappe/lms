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
	startTeaching: (lesson: string): Promise<string> =>
		post<string>('start_lesson_teaching', { lesson }),
	recordMoment: (lesson: string, moment: Moment) =>
		post('record_lesson_moment', { lesson, ...moment }),
	startRoleplay: (lesson: string): Promise<string> =>
		post<string>('start_lesson_roleplay', { lesson }),
	finishRoleplay: (lesson: string) =>
		post('finish_lesson_roleplay', { lesson }),
	submitScenario: (lesson: string, choice: number) =>
		post('submit_scenario', { lesson, choice }),
}
