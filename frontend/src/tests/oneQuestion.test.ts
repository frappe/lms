/**
 * utils/oneQuestion: the page's copy of lms/lms/ai/one_question.py. The examples are the ones
 * test_one_question.py checks, so the page and the server hold a turn to the same question.
 */
import { describe, expect, it } from 'vitest'
import {
	oneAsk,
	shownTurn,
	streamingShown,
	withoutNarration,
	afterTheAsk,
	asks,
} from '@/utils/oneQuestion'

describe('one question per turn', () => {
	it('keeps only the first ask', () => {
		expect(oneAsk('Fine. So which system did you log it in, and what is the reference?')).toBe(
			'Fine. So which system did you log it in?'
		)
		expect(oneAsk('What is the ticket number? And what date was it logged?')).toBe(
			'What is the ticket number?'
		)
		const eitherOr = 'Do you fix it yourself, or does someone else decide?'
		expect(oneAsk(eitherOr)).toBe(eitherOr)
		expect(
			oneAsk('How long does the IC have to finish, and after that how many days for the report?')
		).toBe('How long does the IC have to finish?')
	})

	it('leaves a turn with one question alone', () => {
		expect(shownTurn(['Good catch. Where would you look first?'])).toEqual([
			'Good catch. Where would you look first?',
		])
		expect(shownTurn(['Where would you look first? Take your time.'])).toEqual([
			'Where would you look first? Take your time.',
		])
	})

	it('cuts a joined ask and stops at the first question', () => {
		expect(shownTurn(['Fine. Which system did you log it in, and what is the reference?'])).toEqual([
			'Fine. Which system did you log it in?',
		])
		expect(shownTurn(['Right. Where is it logged? Who signed it off?'])).toEqual([
			'Right. Where is it logged?',
		])
	})

	it('drops a later message in the turn that asks again', () => {
		expect(shownTurn(['Good. Where did you log it?', 'Noted. And who checked your fix?'])).toEqual([
			'Good. Where did you log it?',
			'',
		])
		expect(afterTheAsk('Here it is. Ready?')).toBe('')
	})

	it('keeps a later message that only tells them something', () => {
		const told = 'The policy gives three months from the last incident.'
		expect(shownTurn(['Good. Where did you log it?', told])).toEqual(['Good. Where did you log it?', told])
		expect(shownTurn(['Good instinct.', 'A peer takes their place. Who is that?'])).toEqual([
			'Good instinct.',
			'A peer takes their place. Who is that?',
		])
	})

	// Guards two messages at once: the first asked without a question mark, a tool ran, and
	// the second asked something else.
	it('counts an ask with no question mark as the turn\'s question', () => {
		const first = "Thanks for telling me, that's a useful place to start. I'd like to know how you handled it, or what you would want to do if it happened again."
		const second = "Thanks for being open about that, it's a common moment to feel unsure. What was said in that meeting, in a sentence or two?"
		expect(asks(first)).toBe(true)
		expect(shownTurn([first, second])).toEqual([first, ''])
		expect(asks('Tell me what happened next.')).toBe(true)
		expect(asks('Thanks for telling me, that gives me a clear picture.')).toBe(false)
		expect(asks('I told them to let me know. Then the policy applies.')).toBe(false)

		// A closing courtesy asks for nothing: the turn's real question still shows.
		const courtesy = 'Good, that covers it. Let me know if anything is unclear.'
		const real = 'Which message would you report first?'
		expect(asks(courtesy)).toBe(false)
		expect(shownTurn([courtesy, real])).toEqual([courtesy, real])
		expect(asks('Tell me if you get stuck.')).toBe(false)
		expect(asks('Thanks. Tell me what happened next.')).toBe(true)
	})

	it('lets the first question out while the reply is still streaming', () => {
		expect(streamingShown('Good. Where did you log it', false)).toEqual({
			text: 'Good. Where did you log it',
			complete: false,
		})
		expect(streamingShown('Good. Where did you log it, and who checked it? Take', false)).toEqual({
			text: 'Good. Where did you log it?',
			complete: true,
		})
		// Once the turn has asked, a later reply waits until it is whole: one that asks never shows.
		expect(streamingShown('Noted. And who checked your fix? Here it', true)).toEqual({
			text: '',
			complete: false,
		})
	})

	it('holds back a question about a length of time the turn has just said', () => {
		const told =
			'The IC member must pass it to the IC within 24 hours.\n\nSay it is filed on Monday. By when must they pass it on?'
		expect(streamingShown(told, false, '', true)).toEqual({
			text: 'The IC member must pass it to the IC within 24 hours.',
			complete: false,
		})
		const asked =
			'Both parties get a copy. If the inquiry finishes on 1 June, by what date must the report arrive?'
		expect(streamingShown(asked, false, 'The IC has 5 days to send the report.', true)).toEqual({
			text: 'Both parties get a copy.',
			complete: false,
		})
		// Nothing said yet, a confirmed answer, a judgement question or a role-play: shown at once.
		expect(streamingShown(asked, false, '', true).complete).toBe(true)
		expect(streamingShown(asked, false, 'Nailed it, 3 months is right.', true).complete).toBe(true)
		const habits = 'Passwords expire every 90 days. What day-to-day habits keep yours safe?'
		expect(streamingShown(habits, false, '', true).complete).toBe(true)
		expect(streamingShown(told, false).complete).toBe(true)
	})

	it('drops a line that only hands an exercise over', () => {
		// Lines from a real session (29 Nov 2026): the exercise already says what to do.
		for (const line of [
			"Here's the first one.",
			"I've put the exercise on screen for you.",
			'Over to you on the matching.',
			'The exercise is on your screen now.',
			'Take your time with that one, Ashley.',
		])
			expect(withoutNarration(`Good thinking. ${line}`)).toBe('Good thinking.')
		const teaching =
			"Here's the one thing to remember: people ignore a request that is unclear, not one they dislike."
		expect(withoutNarration(teaching)).toBe(teaching)
		expect(withoutNarration('Your turn to try?')).toBe('Your turn to try?')
	})

	it('drops a sentence that only announces a tool call', () => {
		expect(withoutNarration("Good, you went straight to the deadline. I'll confirm that one.")).toBe(
			'Good, you went straight to the deadline.'
		)
		expect(withoutNarration('Right. I\u2019ll tick that off.')).toBe('Right.')
		expect(withoutNarration('I will mark the assembly point idea done. What next?')).toBe(
			'What next?'
		)
		const mentions = 'So you can confirm you are reading the current one.'
		expect(withoutNarration(mentions)).toBe(mentions)
		expect(shownTurn(["Spot on. I'll confirm that idea now."])).toEqual(['Spot on.'])
		const teaching =
			'Let me mark the steps you got right before we look at the order of the rest.'
		expect(withoutNarration(teaching)).toBe(teaching)
		expect(withoutNarration('Let me confirm, is it Friday?')).toBe('Let me confirm, is it Friday?')
	})

	it('keeps a dot inside a word or number in its sentence', () => {
		expect(
			withoutNarration('Your site lives at frappe.io. I will confirm that one now.')
		).toBe('Your site lives at frappe.io.')
		expect(withoutNarration('Version 2.5 fixed it. Over to you.')).toBe(
			'Version 2.5 fixed it.'
		)
	})

	it('drops a line that says what is left on the checklist, and keeps teaching', () => {
		expect(withoutNarration('Good, you have that one. That was the last idea.')).toBe(
			'Good, you have that one.'
		)
		expect(
			withoutNarration('Nice. Just one more idea to go. When does the clock start?')
		).toBe('Nice. When does the clock start?')
		for (const rule of [
			'Good point. Only two days are left to report it.',
			'Keep the last piece of evidence safe.',
			'There are two things left to check: the date and the signature.',
			'The last idea is that you report within 24 hours, in writing.',
			'Remember the last idea: report within 10 days.',
		])
			expect(withoutNarration(rule)).toBe(rule)
	})

	it('ends a sentence at a line break', () => {
		expect(
			withoutNarration('Exactly, report it to your manager first\nThat was the last idea.')
		).toBe('Exactly, report it to your manager first')
	})

	it('keeps the line breaks after a dropped line', () => {
		expect(
			withoutNarration("I'll tick that off.\nTwo steps:\n1. Tell HR\n2. Keep the evidence")
		).toBe('Two steps:\n1. Tell HR\n2. Keep the evidence')
		expect(withoutNarration("Right. I'll confirm that now. Next, the deadline.")).toBe(
			'Right. Next, the deadline.'
		)
	})

	it('keeps a quoted message whole', () => {
		const quoted =
			'Brannoc messages you: "Great work today, and how about dinner tonight, just us." What do you do?'
		expect(oneAsk(quoted)).toBe(quoted)
		expect(shownTurn([quoted])).toEqual([quoted])
	})
})
