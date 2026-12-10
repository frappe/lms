/**
 * One question per turn, the same plain-text rules as lms/lms/ai/one_question.py, so the page
 * shows and speaks a turn's question the moment it is written instead of waiting for the server
 * to check the finished turn. The server still checks it, for its record of what the learner
 * saw; tests in both places use the same examples so the two never disagree.
 */

// A second ask joined to the first inside one question: "..., and what is the reference?"
const JOINED_ASK =
	/,\s*and\s+(what|which|who|whom|whose|where|when|why|how|do|does|did|can|could|would|will|is|are|was|were|have|has|should)\b/i

// The tutor saying what it is about to do with its own tools ("I'll confirm that one.") is noise
// to the learner: the page shows their progress.
const NARRATION =
	/^(?:\w+,\s*(?:and\s+)?)?(?:I['’]?ll|I will|let me|I['’]?m going to|I am going to)\s+(?:now\s+)?(?:confirm|tick|mark)\b/i

// A short line that only hands an exercise over, such as "Over to you." or "Here's the first
// one.": the exercise says what to do, so the line adds nothing and the voice reads it out.
const HANDOVER =
	/^(?:\w+,\s*)?(?:over to you|your turn|here['’]?s (?:the|your|another|one|a)\b|(?:i['’]?ve|i have) put|the exercise is|(?:take|have) a (?:look|go)|take your time with|go ahead and|pick (?:the|whichever|one)|give (?:it|this|that) a go)/i

// An ask with no question mark: "I'd like to know how you handled it." The learner answers it
// as they would a question, so the turn has asked, and a second message must not ask again.
// Only an invitation that opens the last sentence counts. A closing courtesy such as "Let me know
// if anything is unclear." asks for nothing, and counting it hid the turn's real question.
const INVITATION =
	/^(?:\w+,\s*)?(?:I['’]?d (?:like|love) to (?:know|hear)|I would (?:like|love) to (?:know|hear)|tell me (?:what|how|about|why|when|where|who|which)\b|walk me through|I['’]?m curious|I am curious|(?:share|describe) (?:what|how|one|a time)\b)/i

// Longer than this, a sentence is teaching something, whatever it starts with.
const NARRATION_WORDS = 8

/** A short statement, never a question, that only says what the tutor is about to tick or
 * only hands an exercise over. */
const narrates = (sentence: string): boolean =>
	(NARRATION.test(sentence) || HANDOVER.test(sentence)) &&
	!sentence.endsWith('?') &&
	sentence.split(/\s+/).length <= NARRATION_WORDS

/** The reply without sentences that only announce a tool call, such as "I'll tick that off.". */
export function withoutNarration(text: string): string {
	const sentences = (text || '').match(/[^.!?]+[.!?]*/g) || []
	const kept = sentences
		.map((sentence) => sentence.trim())
		.filter((sentence) => !narrates(sentence))
	return kept.length === sentences.length ? text : kept.join(' ').trim()
}

/** The reply up to the end of its first question, with any second ask joined to it cut off. */
export function oneAsk(text: string): string {
	text = text || ''
	const end = text.indexOf('?')
	if (end < 0) return text
	const start =
		Math.max(
			text.lastIndexOf('.', end),
			text.lastIndexOf('!', end),
			text.lastIndexOf('\n', end)
		) + 1
	let question = text.slice(start, end + 1)
	const joined = JOINED_ASK.exec(question)
	if (!joined && !text.slice(end + 1).includes('?')) return text
	if (joined) question = question.slice(0, joined.index).replace(/[ ,;]+$/, '') + '?'
	return (text.slice(0, start) + question).trim()
}

/** Whether a reply leaves the learner something to answer: a question, or an invitation in
 * its last sentence. */
export function asks(text: string): boolean {
	const sentences = (text || '').match(/[^.!?]+[.!?]*/g) || []
	return (
		(text || '').includes('?') ||
		(sentences.length > 0 && INVITATION.test(sentences[sentences.length - 1].trim()))
	)
}

/**
 * A later reply in a turn that already asked. One that asks again is a second go at the same
 * turn, thanks and all, so none of it shows: with only its question cut, the learner got two
 * messages that both opened with a thank you. One that only tells them something stays.
 */
export function afterTheAsk(text: string): string {
	return asks(text) ? '' : text
}

/** What the learner sees of a turn's replies, in order. */
export function shownTurn(replies: string[]): string[] {
	let asked = false
	return replies.map((reply) => {
		const text = withoutNarration(reply)
		const shown = asked ? afterTheAsk(text) : oneAsk(text)
		asked = asked || asks(shown)
		return shown
	})
}

/**
 * What of a reply still streaming in is final. Before the turn has asked, everything up to its
 * first question is (its words after the question wait for the rest of the reply); once the turn
 * has asked, a later reply waits until it is whole, since one that asks again never shows.
 * `complete` says the text ends on a finished question.
 */
export function streamingShown(
	streamed: string,
	turnAsked: boolean
): { text: string; complete: boolean } {
	const text = withoutNarration(streamed)
	if (turnAsked) return { text: '', complete: false }
	const end = (text || '').indexOf('?')
	if (end < 0) return { text: text || '', complete: false }
	return { text: oneAsk(text.slice(0, end + 1)), complete: true }
}
