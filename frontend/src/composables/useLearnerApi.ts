import { inject, provide } from 'vue'
import type { InjectionKey } from 'vue'
import { call } from 'frappe-ui'

/**
 * What a lesson, scenario or role-play step asks the server. A skill files each step by its
 * assignment and position; a course lesson by the lesson alone, which the step then holds in
 * place of the assignment. The steps call through this, so one set of steps serves both.
 */
export interface LearnerApi {
	prepare: (assignment: string, index: number) => Promise<unknown>
	startTeaching: (assignment: string, index: number) => Promise<string>
	recordMoment: (assignment: string, moment: Moment) => Promise<unknown>
	startRoleplay: (assignment: string, index: number) => Promise<string>
	finishRoleplay: (assignment: string, index: number) => Promise<unknown>
	submitScenario: (
		assignment: string,
		index: number,
		choice: number
	) => Promise<Record<string, any>>
}

export interface Moment {
	idea: number | null
	correct: boolean
	confidence: string | null
}

const AI = 'lms.lms.ai.api.'

export const skillApi: LearnerApi = {
	prepare: (assignment, index) =>
		call(`${AI}prepare_conversation`, { assignment, index }),
	startTeaching: (assignment, index) =>
		call(`${AI}start_teaching`, { assignment, index }),
	recordMoment: (assignment, moment) =>
		call(`${AI}record_moment`, { assignment, ...moment }),
	startRoleplay: (assignment, index) =>
		call(`${AI}start_roleplay`, { assignment, index }),
	finishRoleplay: (assignment, index) =>
		call(`${AI}finish_roleplay`, { assignment, index }),
	submitScenario: (assignment, index, choice) =>
		call(`${AI}submit_activity`, {
			assignment,
			index,
			response: { choice },
		}),
}

/** A course lesson: `assignment` is the lesson's name, and there is one step, so no index. */
export const courseLessonApi: LearnerApi = {
	prepare: (lesson) => call(`${AI}prepare_lesson_conversation`, { lesson }),
	startTeaching: (lesson) => call(`${AI}start_lesson_teaching`, { lesson }),
	recordMoment: (lesson, moment) =>
		call(`${AI}record_lesson_moment`, { lesson, ...moment }),
	startRoleplay: (lesson) => call(`${AI}start_lesson_roleplay`, { lesson }),
	finishRoleplay: (lesson) => call(`${AI}finish_lesson_roleplay`, { lesson }),
	submitScenario: async (lesson, _index, choice) => {
		const result = await call(`${AI}submit_scenario`, { lesson, choice })
		return { ...result, state: result.course }
	},
}

const LEARNER_API: InjectionKey<LearnerApi> = Symbol('learnerApi')

export const provideLearnerApi = (api: LearnerApi) => provide(LEARNER_API, api)
export const useLearnerApi = (): LearnerApi => inject(LEARNER_API, skillApi)
