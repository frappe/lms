// A greeting or "can you repeat that?" is not an answer, so it does not use up a role-play
// reply. Matches counts_as_reply on the server, which enforces the limit.
const REPEAT_REQUEST =
	/\b(repeat|say (that|it) again|pardon|didn'?t (catch|hear)|come again)\b/i
// A short turn that opens with one of these is small talk; any other short answer counts.
const SMALL_TALK = /^\W*(hi|hello|hey|thanks|thank you|ok|okay|hmm+|um+|uh+)\b/i
const SMALL_TALK_WORDS = 4
export const countsAsReply = (text: string): boolean => {
	const said = (text || '').trim()
	if (!said || REPEAT_REQUEST.test(said)) return false
	const words = said.split(/\s+/).filter(Boolean).length
	return !(words <= SMALL_TALK_WORDS && SMALL_TALK.test(said))
}

export const toolLabels = (): Record<string, string> => ({
	search_goal_sources: __('Reading your material…'),
	search_my_goal_sources: __('Checking the material…'),
	save_goal_plan: __('Putting the plan together…'),
	show_moment: __('Setting up something for you to try…'),
	finish_teaching: __('Wrapping up…'),
})

/**
 * Builds the link that opens a cited document of the course at its page. A citation looks like
 * "Policy · p.3"; several joined by commas use the first.
 */
export const sourceLinkFor =
	(course: string, documents: string[]) =>
	(source: string): string | null => {
		const match = source
			.split(',')[0]
			.trim()
			.match(/^(.+?)(?: · p\.(\d+)(?:[-–]\d+)?)?$/)
		if (!match || !documents.includes(match[1])) return null
		const params = new URLSearchParams({ document: match[1], course })
		return `/api/method/lms.lms.ai.api.source_file?${params}${match[2] ? `#page=${match[2]}` : ''}`
	}
