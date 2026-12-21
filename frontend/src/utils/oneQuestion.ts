/**
 * One question per turn, the same plain-text rules as lms/lms/ai/one_question.py, so the page
 * shows and speaks a turn's question the moment it is written instead of waiting for the server
 * to check the finished turn. The server still checks it, for its record of what the learner
 * saw; tests in both places use the same examples so the two never disagree.
 */

// A second ask joined to the first inside one question: "..., and what is the reference?", or
// "..., and after that how many days?"
const JOINED_ASK =
	/,\s*and\s+(?:(?:then|also|next|finally|after that)\s*,?\s+)?(what|which|who|whom|whose|where|when|why|how|do|does|did|can|could|would|will|is|are|was|were|have|has|should)\b/i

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

// A question about a deadline or a length of time, and a length of time said. In a lesson the
// server cuts such a question when the turn has just told its answer, so the page holds it back
// while it streams instead of showing and saying it first. The page does not compare the words
// as the server does, so it holds a few questions the server then lets through, a moment late.
const ASKS_WHEN =
	/\b(?:how long|how soon|by when|by what (?:date|day|time)|what (?:date|day)|within how|how many (?:working |business |calendar )?(?:minutes|hours|days|weeks|months|years))\b(?![-\w])/i
const DURATION =
	/\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|a|an)\s+(?:working\s+|business\s+|calendar\s+)?(?:minute|hour|day|week|month|year)s?\b/i
const CONFIRMS =
	/\b(?:is right|is correct|that['’]s right|you got|nailed|exactly|spot on)\b/i
// A sentence that only sets up the question's scenario: "Say a colleague files it on Monday."
const SETUP = /^(?:say|if|imagine|suppose|picture|let['’]s say)\b/i

// Longer than this, a sentence is teaching something, whatever it starts with.
const NARRATION_WORDS = 8

// The tutor telling the learner what is left on its own checklist ("That was the last idea.",
// "One more idea to go."): only its checklist words, since "Only two days are left" teaches.
const PROGRESS =
	/\b(?:the|one)\s+last\s+idea\s*[.!]?$|\bideas?\s+(?:is|are)\s+(?:still\s+)?left\b|\b(?:one|two|three|just one|only one)\s+(?:more\s+)?ideas?\s+(?:left|to go)\b/i
const PROGRESS_WORDS = 14

// A sentence ends at a full stop, question or exclamation mark, and any closing quote or bracket,
// followed by a space, or at a line break. The dot inside frappe.io, 2.5 or e.g. ends nothing.
const SENTENCE_END = /(?<=[.!?]["')\]”’]?)\s+|\s*\n\s*/
// Where the sentence holding a question starts: after a full stop or exclamation mark, and any
// closing quote or bracket, followed by a space, or after a line break.
const SENTENCE_START = /[.!]["')\]”’]*(?=\s)|\n/g

const sentencesOf = (text: string): string[] =>
	(text || '')
		.trim()
		.split(SENTENCE_END)
		.filter((sentence) => sentence)

const wordCount = (sentence: string): number => sentence.split(/\s+/).length

/** A short statement, never a question, that only says what the tutor is about to tick, what is
 * left on its checklist, or only hands an exercise over. */
const narrates = (sentence: string): boolean =>
	!sentence.endsWith('?') &&
	(((NARRATION.test(sentence) || HANDOVER.test(sentence)) &&
		wordCount(sentence) <= NARRATION_WORDS) ||
		(PROGRESS.test(sentence) && wordCount(sentence) <= PROGRESS_WORDS))

/** The reply without sentences that only announce a tool call, such as "I'll tick that off.". */
export function withoutNarration(text: string): string {
	// Split keeping what stood between the sentences, so a dropped line leaves the line breaks
	// of the rest, such as a list after it, as they were.
	const parts = (text || '')
		.trim()
		.split(new RegExp(`(${SENTENCE_END.source})`))
	if (!parts.some((part, i) => i % 2 === 0 && part && narrates(part))) return text
	let shown = ''
	let gap = ''
	parts.forEach((part, i) => {
		if (i % 2) gap = gap.includes('\n') ? gap : part
		else if (part && !narrates(part)) {
			shown += (shown ? gap : '') + part
			gap = ''
		}
	})
	return shown
}

/** The reply up to the end of its first question, with any second ask joined to it cut off. */
export function oneAsk(text: string): string {
	text = text || ''
	const end = text.indexOf('?')
	if (end < 0) return text
	let start = 0
	for (const mark of text.slice(0, end).matchAll(SENTENCE_START))
		start = mark.index + mark[0].length
	let question = text.slice(start, end + 1)
	const joined = JOINED_ASK.exec(question)
	if (!joined && !text.slice(end + 1).includes('?')) return text
	if (joined) question = question.slice(0, joined.index).replace(/[ ,;]+$/, '') + '?'
	return (text.slice(0, start) + question).trim()
}

/** Whether a reply leaves the learner something to answer: a question, or an invitation in
 * its last sentence. */
export function asks(text: string): boolean {
	const sentences = sentencesOf(text)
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
	turnAsked: boolean,
	turnTold = '',
	teaching = false
): { text: string; complete: boolean } {
	const text = withoutNarration(streamed)
	if (turnAsked) return { text: '', complete: false }
	const end = (text || '').indexOf('?')
	if (end < 0) return { text: text || '', complete: false }
	const shown = oneAsk(text.slice(0, end + 1))
	if (teaching && mayGiveAway(shown, turnTold)) {
		return { text: withoutQuestion(shown), complete: false }
	}
	return { text: shown, complete: true }
}

// The reply's question asks a length of time that the turn has said.
function mayGiveAway(shown: string, turnTold: string): boolean {
	const sentences = sentencesOf(shown)
	if (!ASKS_WHEN.test(sentences.at(-1) || '')) return false
	return [...sentencesOf(turnTold), ...sentences.slice(0, -1)].some(
		(sentence) => DURATION.test(sentence) && !CONFIRMS.test(sentence)
	)
}

// The reply up to its question, without the sentences just before it that only set it up.
function withoutQuestion(shown: string): string {
	const question = sentencesOf(shown).at(-1) || ''
	const head = shown.slice(0, shown.lastIndexOf(question))
	const paragraph = head.lastIndexOf('\n') + 1
	const sentences = sentencesOf(head.slice(paragraph))
	while (sentences.length && SETUP.test(sentences.at(-1) || '')) sentences.pop()
	return (head.slice(0, paragraph) + sentences.join(' ')).trim()
}
