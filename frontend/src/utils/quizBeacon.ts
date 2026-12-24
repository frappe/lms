export interface SubmitBeacon {
	quiz: string
	results: string
	violationCount: number
	reason: string
	/** Without frames: browsers cap beacon payloads at ~64KB. */
	violationEvents?: string
}

/** A beacon, not a resource call: it still goes out when the page is going away. */
export const sendSubmitBeacon = (beacon: SubmitBeacon): void => {
	const params = new URLSearchParams({
		quiz: beacon.quiz,
		results: beacon.results,
		violation_count: String(beacon.violationCount),
		submission_reason: beacon.reason,
	})
	if (window.csrf_token) params.set('csrf_token', window.csrf_token)
	if (beacon.violationEvents)
		params.set('violation_events', beacon.violationEvents)
	navigator.sendBeacon(
		'/api/method/lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz',
		params
	)
}
