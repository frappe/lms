/** What `lms.lms.doctype.lms_quiz.lms_quiz.get_quiz_with_questions` returns, as the quiz card reads it. */

export type QuizQuestionType = 'Choices' | 'User Input' | 'Open Ended'

/** One LMS Question. `option_N` / `explanation_N` run from 1 to 10. */
export type QuizQuestionDetails = {
	name: string
	question: string
	type: QuizQuestionType
	multiple?: 0 | 1
} & {
	[key: `option_${number}` | `explanation_${number}`]: string | null | undefined
}

/** A row of the quiz's question table. */
export interface QuizQuestionRow {
	name?: string
	question: string
	marks?: number
	// Copied from the question when the quiz is saved.
	type?: QuizQuestionType
}

export interface QuizDetails {
	name: string
	/** An AI course's check: the server picks this learner's questions afresh each attempt. */
	personal_pick?: 0 | 1
	/** Graded by an instructor; sent even when a schedule withholds the questions. */
	is_open_ended?: boolean
	title: string
	duration: number
	questions?: QuizQuestionRow[]
	passing_percentage?: number
	max_attempts?: number
	show_answers?: 0 | 1
	show_submission_history?: 0 | 1
	shuffle_questions?: 0 | 1
	limit_questions_to?: number
	enforce_fullscreen?: 0 | 1
	enable_proctoring?: 0 | 1
	max_violations: number
	enable_negative_marking?: 0 | 1
	marks_to_cut?: number
	enable_scheduling?: 0 | 1
	schedule_start?: string | null
	schedule_start_iso?: string | null
	schedule_end?: string | null
	schedule_end_iso?: string | null
}

export interface QuizWithQuestions {
	quiz?: QuizDetails
	questions_by_name?: Record<string, QuizQuestionDetails>
}

/** What `lms_quiz_attempt.start_quiz_attempt` returns: the questions drawn, in order. */
export interface QuizAttemptStart {
	questions: string[]
	questions_by_name: Record<string, QuizQuestionDetails>
	/** null when the quiz has no time limit. */
	seconds_left: number | null
	checked: string[]
	/** The learner left this attempt open earlier. */
	resumed: boolean
}

/** What `start_quiz_attempt` returns when the open attempt's time was up: it is
 * submitted, and no new attempt starts. */
export interface ExpiredQuizAttempt {
	expired_result: QuizSubmissionResult
}

/** What `lms_quiz_attempt.check_answer` returns. */
export interface AnswerCheck {
	result: AnswerVerdict[] | AnswerVerdict
	explanations: Record<string, string>
}

/** A past attempt, as the history list shows it. A type, not an interface, so it
 * passes as a ResponsiveListView row. */
export type QuizAttempt = {
	name: string
	creation: string
	score: number
	score_out_of: number
	percentage: number
	passing_percentage: number
}

/** What `lms_quiz.submit_quiz` returns. */
export interface QuizSubmissionResult {
	submission?: string
	is_open_ended?: boolean | 0 | 1
	percentage: number
	score: number
	score_out_of: number
	pass: boolean
	correct?: number
	wrong?: number
	unanswered?: number
	/** Each question of the attempt, in order; `correct` is null when not answered. */
	answers?: QuizAnswerResult[]
}

export interface QuizAnswerResult {
	question: string
	correct: boolean | null
}

/** 1 correct, 2 partially correct, 0 wrong; undefined for an untouched option. */
export type AnswerVerdict = 0 | 1 | 2 | undefined

/** A learner's answer to one question, as kept in localStorage until submit. */
export interface SavedAnswer {
	question_name: string
	answer: (string | null | undefined)[]
}

export type ViolationSeverity = 'violation' | 'warning'

/** A proctoring event as the card lists it. */
export interface ViolationEvent {
	eventType: string
	severity: ViolationSeverity
	timestamp: string
	frame: string | null
	/** Seconds into the attempt, for an event this page saw happen. */
	elapsed?: number
}

/** A proctoring event as `get_quiz_violation_logs` stores it. */
export interface StoredViolationRow {
	event_type: string
	severity: ViolationSeverity
	timestamp: string
	frame: string | null
}

/** One row of the quiz form's question table; `name` is invented for a row not yet saved. */
export interface QuizFormRow {
	name: string
	question: string | null
	marks?: number
	type?: QuizQuestionType
	multiple?: number | boolean | null
	question_detail?: string
}

/** The LMS Quiz fields the quiz form edits. */
export interface QuizFormDoc {
	name?: string
	title: string
	questions?: QuizFormRow[]
	max_attempts?: number
	duration?: number | string
	passing_percentage?: number | string
	total_marks?: number
	show_answers?: 0 | 1
	show_submission_history?: 0 | 1
	shuffle_questions?: 0 | 1
	limit_questions_to?: number | string
	enable_negative_marking?: 0 | 1
	marks_to_cut?: number | string
	enforce_fullscreen?: 0 | 1
	enable_proctoring?: 0 | 1
	max_violations?: number
	enable_scheduling?: 0 | 1
	schedule_start?: string | null
	schedule_end?: string | null
	general_access?: string
}
