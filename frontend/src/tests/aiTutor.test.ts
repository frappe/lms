import { describe, expect, it } from 'vitest'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockResponse } from './helpers/frappe'

import {
	oneAsk,
	shownTurn,
	streamingShown,
	withoutNarration,
} from '@/utils/oneQuestion'
import { pronounce, speechText, splitSentences } from '@/composables/useSpeech'
import { completesByItsWork } from '@/utils/lessonKind'
import { seededOrder } from '@/utils/shuffle'
import { countsAsReply } from '@/utils/lessonChat'
import { turnPause } from '@/composables/useVoice'
import { useCourseEndSteps } from '@/composables/useCourseEndSteps'

// The page's copy of lms/lms/ai/one_question.py, checked on the same examples.
describe('one question per turn', () => {
	it.each([
		[
			'Fine. So which system did you log it in, and what is the reference?',
			'Fine. So which system did you log it in?',
		],
		[
			'What is the ticket number? And what date was it logged?',
			'What is the ticket number?',
		],
		[
			'Do you fix it yourself, or does someone else decide?',
			'Do you fix it yourself, or does someone else decide?',
		],
	])('asks %j as %j', (turn, asked) => {
		expect(oneAsk(turn)).toBe(asked)
	})

	it('drops a later message in the turn that asks again', () => {
		expect(
			shownTurn([
				'Good. Where did you log it?',
				'Noted. And who checked your fix?',
			])
		).toEqual(['Good. Where did you log it?', ''])
	})

	it('lets the first question out while the reply still streams', () => {
		expect(streamingShown('Good. Where did you log it', false)).toEqual({
			text: 'Good. Where did you log it',
			complete: false,
		})
		expect(
			streamingShown('Good. Where did you log it, and who? Take', false)
		).toEqual({
			text: 'Good. Where did you log it?',
			complete: true,
		})
	})

	it.each([
		["Good thinking. Here's the first one.", 'Good thinking.'],
		[
			"Good, you went straight to the deadline. I'll confirm that one.",
			'Good, you went straight to the deadline.',
		],
		['Let me confirm, is it Friday?', 'Let me confirm, is it Friday?'],
		[
			"Here's the one thing to remember: people ignore an unclear request.",
			"Here's the one thing to remember: people ignore an unclear request.",
		],
	])('drops narration from %j', (turn, shown) => {
		expect(withoutNarration(turn)).toBe(shown)
	})
})

describe('the tutor voice', () => {
	it('reads text for the ear, not the eye', () => {
		expect(
			speechText('The policy covers **everyone** [Policy · p.3], _always_.')
		).toBe('The policy covers everyone, always.')
		expect(pronounce('Frappe makes a frappe — a drink.')).toBe(
			'Frappay makes a frappe, a drink.'
		)
	})

	it.each([
		[
			'Good. That is right. Now the next one.',
			['Good.', 'That is right. Now the next one.'],
		],
		[
			'Here is the habit that matters: a fix that skips the root cause comes back.',
			[
				'Here is the habit that matters:',
				'a fix that skips the root cause comes back.',
			],
		],
		[
			'That is the habit that matters, because a fix that skips the root cause comes back.',
			[
				'That is the habit that matters, because a fix that skips the root cause comes back.',
			],
		],
		['   ', []],
	])('splits %j for captions', (text, sentences) => {
		expect(splitSentences(text)).toEqual(sentences)
	})

	it('waits longer when the learner stops mid-thought', () => {
		expect(turnPause('I usually log it in the tracker and')).toBe(3600)
		expect(turnPause('I log every complaint in the tracker.')).toBe(2400)
	})

	it.each([
		['thanks for making time', false],
		['can you please repeat your question', false],
		['ok', false],
		['yes', true],
		['I log the complaint and fix the root cause myself', true],
	])('counts %j as a role-play reply: %s', (text, counts) => {
		expect(countsAsReply(text)).toBe(counts)
	})
})

describe('an AI course lesson', () => {
	it('completes through its work, not the page timer', () => {
		expect(
			['icon-lumi', 'icon-roleplay', 'icon-finish'].every(completesByItsWork)
		).toBe(true)
		expect(['icon-list', 'icon-youtube', null].some(completesByItsWork)).toBe(
			false
		)
	})

	it('shuffles options the same way for a seed, not keeping the last one last', () => {
		const order = seededOrder(5, 'Where does each one go?')
		expect(seededOrder(5, 'Where does each one go?')).toEqual(order)
		expect([...order].sort()).toEqual([0, 1, 2, 3, 4])
		const lastStaysLast = Array.from({ length: 60 }, (_, i) =>
			seededOrder(3, `q ${i}`)
		).filter((shuffled) => shuffled[2] === 2).length
		expect(lastStaysLast).toBeLessThan(35)
	})
})

describe('the steps after the last lesson', () => {
	const summary = (requirements: object, extra: object = {}) => ({
		status: 'In Progress',
		require_acknowledgement: 1,
		require_sign_off: 1,
		acknowledged_on: null,
		signed_off_by: null,
		requirements: { lessons: true, score: true, ...requirements },
		...extra,
	})

	it.each([
		['lessons are left', summary({ lessons: false }, { passing_score: 80 }), 0],
		['the learner has to confirm', summary({}), 1],
		[
			'the score is short too',
			summary({ score: false }, { passing_score: 80 }),
			2,
		],
		[
			'only a sign-off waits',
			summary({}, { acknowledged_on: '2026-12-08' }),
			0,
		],
	])('count the steps due when %s', async (_, answer, due) => {
		const { requests } = installFrappe(() => message(answer))
		const steps = useCourseEndSteps(() => `course-${due}-${_}`)
		await steps.load()
		expect(steps.stepsDue.value).toBe(due)
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe('lms.lms.ai.api.my_course_summary')
	})

	it('has none for someone not enrolled, and says why', async () => {
		const refused: MockResponse = {
			status: 403,
			data: {
				_server_messages: JSON.stringify([
					JSON.stringify({ message: 'Not enrolled' }),
				]),
			},
		}
		installFrappe(() => refused)
		const steps = useCourseEndSteps(() => 'not-enrolled')
		await steps.load()
		expect([
			steps.summary.value,
			steps.error.value,
			steps.stepsDue.value,
		]).toEqual([null, 'Not enrolled', 0])
	})
})
