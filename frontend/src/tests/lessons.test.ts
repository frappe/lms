import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'

import { installFrappe, message } from './helpers/frappe'
import type { MockRequest, MockResponse } from './helpers/frappe'

const { settings } = vi.hoisted(() => ({
	settings: { data: { prevent_skipping_videos: 1 } as Record<string, unknown> },
}))
vi.mock('@/stores/settings', () => ({ useSettings: () => ({ settings }) }))

import {
	isVideoComplete,
	resolveDwellSeconds,
	shouldStartDwellTimer,
} from '@/utils/lessonProgress'
import {
	hasEditorContent,
	hasInstructorContent,
	shouldSkipLessonSave,
} from '@/utils/lessonForm'
import { resolveTarget } from '@/utils/courseOutline'
import {
	holdLessonCompletion,
	markLessonProgress,
	onLessonProgressMarked,
	releaseLessonCompletion,
} from '@/utils/markLessonProgress'
import { lessonApi } from '@/utils/lessonApi'
import { allowSkipUpTo, guardPlayerSkips } from '@/utils/videoSkipGuard'
import { getYouTubeId } from '@/utils/video'
import {
	enableBunnyPlayers,
	isBunnyStreamSource,
} from '@/utils/bunnyStreamPlayer'

describe('lesson completion rules', () => {
	it.each([
		[30, undefined, 30],
		['45.5', undefined, 45.5],
		[null, undefined, 30],
		[undefined, 60, 60],
		[0, undefined, null],
		['abc', undefined, null],
	])('dwells %j seconds (fallback %j) as %j', (value, fallback, seconds) => {
		expect(resolveDwellSeconds(value, fallback)).toBe(seconds)
	})

	it.each([
		[99.5, 100, true],
		[299.04, 300, true],
		[98, 100, false],
		[0, 0, false],
		[50, NaN, false],
	])('a video at %s of %s is complete: %s', (time, duration, complete) => {
		expect(isVideoComplete(time, duration)).toBe(complete)
	})

	it('waits for an enforced video instead of the dwell timer', () => {
		expect(shouldStartDwellTimer({ hasVideo: false, enforceVideo: 1 })).toBe(
			true
		)
		expect(shouldStartDwellTimer({ hasVideo: true, enforceVideo: 0 })).toBe(
			true
		)
		expect(shouldStartDwellTimer({ hasVideo: true, enforceVideo: 1 })).toBe(
			false
		)
	})
})

describe('saving a lesson', () => {
	// A remounted editor serialises to one empty paragraph, which wiped real lessons.
	it.each([
		[null, false],
		[{ blocks: [] }, false],
		[{ blocks: [{ type: 'paragraph', data: { text: '   ' } }] }, false],
		[{ blocks: [{ type: 'paragraph', data: { text: 'Real' } }] }, true],
		[{ blocks: [{ type: 'embed', data: { embed: '/v' } }] }, true],
	])('treats %j as content: %s', (payload, content) => {
		expect(hasEditorContent(payload)).toBe(content)
	})

	it('reads stored instructor content, legacy notes and bad JSON', () => {
		const stored = (blocks: unknown[]) => JSON.stringify({ blocks })
		expect(hasInstructorContent(null, '  notes ')).toBe(true)
		expect(
			hasInstructorContent(
				stored([{ type: 'paragraph', data: { text: ' ' } }]),
				null
			)
		).toBe(false)
		expect(
			hasInstructorContent(
				stored([{ type: 'upload', data: { file_url: '/x.png' } }]),
				null
			)
		).toBe(true)
		expect(hasInstructorContent('{not json', null)).toBe(false)
	})

	it('skips only a lesson with neither title nor body', () => {
		expect(shouldSkipLessonSave('My Lesson', false)).toBe(false)
		expect(shouldSkipLessonSave('  ', true)).toBe(false)
		expect(shouldSkipLessonSave(null, false)).toBe(true)
	})
})

describe('the course outline', () => {
	const outline = [
		{
			name: 'CH-1',
			title: 'Chapter 1',
			idx: 1,
			lessons: [
				{ name: 'LESSON-A', title: 'Intro', number: '1-1' },
				{ name: 'LESSON-B', title: 'Deep dive', number: '1-2' },
			],
		},
	]
	const afterDelete = [
		{
			...outline[0],
			lessons: [{ name: 'LESSON-B', title: 'Deep dive', number: '1-1' }],
		},
	]

	it('follows a lesson by its docname when its number shifts', () => {
		const target = { kind: 'lesson', name: 'LESSON-B' } as const
		expect(resolveTarget(target, outline, null)?.number).toBe('1-2')
		expect(resolveTarget(target, afterDelete, null)?.number).toBe('1-1')
		expect(
			resolveTarget({ kind: 'lesson', name: 'LESSON-A' }, afterDelete, null)
		).toBeNull()
	})

	it('opens the stored lesson by default, else the first one', () => {
		expect(resolveTarget({ kind: 'default' }, outline, '1-2')?.name).toBe(
			'LESSON-B'
		)
		expect(resolveTarget({ kind: 'default' }, outline, '9-9')?.name).toBe(
			'LESSON-A'
		)
	})

	it('keeps a draft while its chapter exists', () => {
		const draft = { kind: 'draft', chapter: 'CH-1', token: 'draft-1' } as const
		expect(resolveTarget(draft, outline, null)).toMatchObject({
			number: '1-new',
			formKey: 'draft-1',
		})
		expect(resolveTarget(draft, [], null)).toBeNull()
	})
})

describe('markLessonProgress', () => {
	let requests: MockRequest[]
	let answers: MockResponse[]
	beforeEach(() => {
		answers = []
		;({ requests } = installFrappe(() => answers.shift() ?? message(true)))
		window.history.pushState({}, '', '/lms/courses/intro/learn/1-2')
	})
	afterEach(() => releaseLessonCompletion())

	// #2426: a quiz submit completed an enforced-video lesson before the video ended.
	it('holds while the video is unwatched, on that lesson only', async () => {
		holdLessonCompletion()
		markLessonProgress()
		await flushPromises()
		expect(requests).toHaveLength(0)
		window.history.pushState({}, '', '/lms/courses/intro/learn/1-3')
		markLessonProgress()
		await flushPromises()
		expect(requests.map((req) => [req.method, req.url])).toEqual([
			['POST', '/api/method/lms.lms.lessons.completion.mark_lesson_progress'],
		])
	})

	it('tells listeners what the server decided, and survives a refusal', async () => {
		const heard: boolean[] = []
		const stop = onLessonProgressMarked((lesson) =>
			heard.push(lesson.completed)
		)
		const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})
		answers.push(message(false), {
			status: 403,
			data: { exc_type: 'PermissionError' },
		})
		markLessonProgress()
		await flushPromises()
		markLessonProgress()
		await flushPromises()
		stop()
		expect(heard).toEqual([false])
		expect(consoleError).toHaveBeenCalled()
	})
})

describe('lessonApi', () => {
	it('posts to the AI lesson methods and answers with the message', async () => {
		const { requests } = installFrappe(() => message('session-1'))
		await expect(lessonApi.startTeaching('L-1')).resolves.toBe('session-1')
		await lessonApi.submitScenario('L-1', 2)
		expect(
			requests.map((req) => [req.method, req.url, JSON.parse(req.data)])
		).toEqual([
			[
				'POST',
				'/api/method/lms.lms.ai.api.start_lesson_teaching',
				{ lesson: 'L-1' },
			],
			[
				'POST',
				'/api/method/lms.lms.ai.api.submit_scenario',
				{ lesson: 'L-1', choice: 2 },
			],
		])
	})
})

describe('prevent_skipping_videos', () => {
	// YouTube fires `seeking` before the time changes; html5 after.
	class FakePlayer {
		time = 0
		handlers: Record<string, (() => void)[]> = {}
		constructor(private deferSeek = false) {}
		get currentTime() {
			return this.time
		}
		set currentTime(seconds: number) {
			if (this.deferSeek) this.emit('seeking')
			this.time = seconds
			if (!this.deferSeek) this.emit('seeking')
		}
		on(event: string, handler: () => void) {
			;(this.handlers[event] ??= []).push(handler)
		}
		emit(event: string) {
			this.handlers[event]?.forEach((handler) => handler())
		}
		play(seconds: number) {
			this.emit('play')
			for (let t = this.time + 0.25; t <= seconds; t += 0.25) {
				vi.advanceTimersByTime(250)
				this.time = t
				this.emit('timeupdate')
			}
		}
		seek(seconds: number) {
			this.currentTime = seconds
			this.emit('timeupdate')
			this.emit('seeked')
		}
	}

	beforeEach(() => {
		vi.useFakeTimers()
		settings.data = { prevent_skipping_videos: 1 }
	})
	afterEach(() => vi.useRealTimers())

	// #1609: a skip after `seeking`, or with none at all, was never snapped back.
	it.each([false, true])(
		'snaps a skip back to the furthest watched point (deferred seek %s)',
		(deferSeek) => {
			const player = new FakePlayer(deferSeek)
			guardPlayerSkips(player)
			player.play(20)
			player.seek(60)
			expect(player.currentTime).toBe(20)
			player.seek(5)
			player.seek(20)
			expect(player.currentTime).toBe(20)
		}
	)

	it('gives a paused player no allowance to jump ahead', () => {
		const player = new FakePlayer()
		guardPlayerSkips(player)
		player.play(10)
		player.emit('pause')
		vi.advanceTimersByTime(60_000)
		player.time = 70
		player.emit('timeupdate')
		expect(player.currentTime).toBe(10)
	})

	it('lets a resume reach a seeded position, and anywhere when off', () => {
		const player = new FakePlayer()
		guardPlayerSkips(player)
		allowSkipUpTo(player, 120)
		player.seek(120)
		expect(player.currentTime).toBe(120)

		settings.data = { prevent_skipping_videos: 0 }
		const free = new FakePlayer()
		guardPlayerSkips(free)
		free.seek(90)
		expect(free.currentTime).toBe(90)
	})
})

describe('video links', () => {
	it.each([
		['https://www.youtube.com/watch?v=dQw4w9WgXcQ', 'dQw4w9WgXcQ'],
		['https://www.youtube.com/shorts/dQw4w9WgXcQ', 'dQw4w9WgXcQ'],
		['https://youtu.be/dQw4w9WgXcQ?si=AbCdEf123', 'dQw4w9WgXcQ'],
		['dQw4w9WgXcQ', 'dQw4w9WgXcQ'],
		['/files/intro.mp4', null],
	])('reads the YouTube id of %s as %s', (url, id) => {
		expect(getYouTubeId(url)).toBe(id)
	})
})

describe('a Bunny Stream player', () => {
	const SRC = 'https://player.mediadelivery.net/embed/123/abc-def'
	const ORIGIN = 'https://player.mediadelivery.net'
	const frame = (src = SRC) => {
		const iframe = document.createElement('iframe')
		iframe.src = src
		document.body.appendChild(iframe)
		return iframe
	}
	const fromPlayer = (
		iframe: HTMLIFrameElement,
		event: string,
		value?: unknown,
		origin = ORIGIN
	) =>
		window.dispatchEvent(
			new MessageEvent('message', {
				data: JSON.stringify({ context: 'player.js', event, value }),
				origin,
				source: iframe.contentWindow,
			})
		)
	const setup = () => {
		const iframe = frame()
		const post = vi.spyOn(iframe.contentWindow!, 'postMessage')
		const [player] = enableBunnyPlayers()
		return { iframe, post, player }
	}

	beforeEach(() => {
		vi.useFakeTimers()
		settings.data = { prevent_skipping_videos: 1 }
	})
	afterEach(() => vi.useRealTimers())

	it.each([
		[SRC, true],
		['https://player.mediadelivery.net.evil.com/embed/1/2', false],
		['https://www.youtube.com/embed/abc', false],
	])('recognises %s: %s', (src, bunny) => {
		expect(isBunnyStreamSource(src)).toBe(bunny)
	})

	it('hears only its own frame from the player origin', () => {
		const { iframe, player } = setup()
		const ended = vi.fn()
		player.on('ended', ended)
		fromPlayer(iframe, 'ended', undefined, 'https://evil.example')
		fromPlayer(frame('https://player.mediadelivery.net/embed/9/z'), 'ended')
		expect(ended).not.toHaveBeenCalled()
		fromPlayer(iframe, 'ended')
		expect(ended).toHaveBeenCalledOnce()
	})

	it('forwards a playback error but not a failed command', () => {
		const { iframe, player } = setup()
		const error = vi.fn()
		player.on('error', error)
		fromPlayer(iframe, 'error', { code: 5, msg: 'autoplay blocked' })
		fromPlayer(iframe, 'error', { code: 1, msg: 'not supported' })
		expect(error).toHaveBeenCalledExactlyOnceWith({
			detail: { code: 1, message: 'not supported' },
		})
	})
})
