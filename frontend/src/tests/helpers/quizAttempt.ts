export const ATTEMPT_URL =
	'lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt.start_quiz_attempt'
export const CHECK_ANSWER_URL =
	'lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt.check_answer'

/** What start_quiz_attempt answers for a quiz response: every question, in order. */
export const startedAttempt = (response: {
	quiz?: { questions?: { question: string }[] }
	questions_by_name?: Record<string, unknown>
}) => ({
	questions: (response.quiz?.questions ?? []).map((row) => row.question),
	questions_by_name: response.questions_by_name ?? {},
	seconds_left: null,
	checked: [],
})
