import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'

import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'
import { FrappeVue } from '@/data'
import type { FrappeConfig } from '@/data'

const { replace } = vi.hoisted(() => ({ replace: vi.fn() }))

vi.mock('vue-router', () => ({ useRouter: () => ({ replace }) }))
vi.mock('frappe-ui', async () => {
	const passthrough = { template: '<div><slot /></div>' }
	return {
		toast: { error: vi.fn() },
		usePageMeta: vi.fn(),
		LoadingIndicator: passthrough,
		Button: passthrough,
	}
})
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ brand: {} }) }))
vi.mock('@/stores/sidebar', () => ({ useSidebar: () => ({}) }))
vi.mock('@/components/Layouts/pages/PageHeader.vue', () => ({
	default: { template: '<div />' },
}))

import SCORMChapter from '@/pages/SCORMChapter.vue'

const PLAYBACK_URL =
	'lms.lms.doctype.course_chapter.course_chapter.get_scorm_playback'
const OUTLINE_URL =
	'lms.lms.doctype.course_chapter.course_chapter.get_course_outline'
const SAVE_URL = 'lms.lms.lessons.completion.save_scorm_progress'
const LAUNCH_FILE = '/scorm-play/0123/COURSE-1/CH-SCORM/index.html'

let wrapper: VueWrapper
let vm: any
let requests: MockRequest[]
let frappe: FrappeConfig
let playback: Record<string, unknown> | null
let outline: unknown[]

const called = (method: string) =>
	requests.filter((req) => methodOf(req) === method)
// Every save names the visit; the rest is what the package set.
const saves = () =>
	called(SAVE_URL).map((req) => {
		const { session, ...save } = JSON.parse(req.data)
		expect(session).toEqual(expect.any(String))
		return save
	})

async function open(overrides: Record<string, unknown> = {}) {
	playback = {
		title: 'SCORM Chapter',
		lesson: 'L-SCORM',
		locked: 0,
		can_access: 1,
		launch_file: LAUNCH_FILE,
		...overrides,
	}
	wrapper = mount(SCORMChapter, {
		attachTo: document.body,
		props: { courseName: 'COURSE-1', chapterName: 'CH-SCORM' },
		global: { plugins: [[FrappeVue, frappe]] },
	})
	vm = wrapper.vm
	await flushPromises()
}

const postFromPackage = (
	data: Record<string, unknown>,
	{ origin = 'null', source = vm.frame?.contentWindow as unknown } = {}
) =>
	window.dispatchEvent(
		new MessageEvent('message', {
			data: { source: 'lms-scorm', ...data },
			origin,
			source: source as Window,
		})
	)

beforeEach(() => {
	replace.mockReset()
	outline = []
	;({ requests, frappe } = installFrappe((req) => {
		if (methodOf(req) === PLAYBACK_URL)
			return playback ? message(playback) : { status: 404, data: {} }
		return message(methodOf(req) === OUTLINE_URL ? outline : null)
	}))
})
afterEach(() => vi.useRealTimers())

describe('the SCORM player', () => {
	const STATES = [
		'isLocked',
		'isNotEntitled',
		'hasNoLesson',
		'isProcessing',
		'isFailed',
		'hasNoPackage',
	]

	it.each([
		['plays a package', {}, []],
		['is locked', { locked: 1, launch_file: null }, ['isLocked']],
		['asks to enrol', { can_access: 0, launch_file: null }, ['isNotEntitled']],
		// delete_lesson leaves the chapter; an instructor was asked to enrol in their own course.
		[
			'has no lesson',
			{ lesson: null, can_access: 0, launch_file: null },
			['hasNoLesson'],
		],
		[
			'is processing',
			{ status: 'Processing', launch_file: null },
			['isProcessing'],
		],
		['failed', { status: 'Failed', launch_file: null }, ['isFailed']],
		['has no package', { launch_file: null }, ['hasNoPackage']],
		[
			'refuses a URL the allowlist rejects',
			{ launch_file: 'javascript:alert(1)' },
			['hasNoPackage'],
		],
	])('%s', async (_, overrides, states) => {
		await open(overrides)
		expect(called(PLAYBACK_URL).map((req) => req.method)).toEqual(['GET'])
		expect(STATES.filter((state) => vm[state])).toEqual(states)
	})

	it.each([
		[0, 0],
		[1, 1],
	])('with locked %s fetches the outline %s times', async (locked, times) => {
		await open({ locked, launch_file: null })
		expect(called(OUTLINE_URL)).toHaveLength(times)
	})

	it('asks again while processing, less often each time, then stops', async () => {
		vi.useFakeTimers()
		await open({ status: 'Processing', launch_file: null })
		const delays: number[] = []
		for (let poll = 0; poll < 10 && !vm.hasStoppedPolling; poll++) {
			const before = called(PLAYBACK_URL).length
			const started = Date.now()
			while (
				called(PLAYBACK_URL).length === before &&
				Date.now() - started < 60000
			)
				await vi.advanceTimersByTimeAsync(1000)
			if (called(PLAYBACK_URL).length > before)
				delays.push(Date.now() - started)
		}
		expect(delays).toEqual([
			3000, 6000, 12000, 24000, 30000, 30000, 30000, 30000,
		])
		expect(vm.hasStoppedPolling).toBe(true)
	})

	it('leaves for the course when the chapter does not resolve', async () => {
		await open()
		playback = null
		await vm.playback.mutate()
		await flushPromises()
		expect(replace).toHaveBeenCalledWith({
			name: 'CourseDetail',
			params: { courseName: 'COURSE-1' },
		})
	})
})

describe('the SCORM bridge', () => {
	it('saves a status change at once, against the lesson the server named', async () => {
		await open()
		postFromPackage({ key: 'cmi.core.lesson_status', value: 'passed' })
		await flushPromises()
		expect(called(SAVE_URL).map((req) => req.method)).toEqual(['POST'])
		expect(saves()).toEqual([
			{ lesson: 'L-SCORM', values: { 'cmi.core.lesson_status': 'passed' } },
		])
	})

	it('batches other values for a second', async () => {
		await open()
		vi.useFakeTimers()
		postFromPackage({ key: 'cmi.suspend_data', value: 'slide-3' })
		postFromPackage({ key: 'cmi.core.lesson_location', value: '3' })
		await vi.advanceTimersByTimeAsync(900)
		expect(saves()).toEqual([])
		await vi.advanceTimersByTimeAsync(100)
		expect(saves()).toEqual([
			{
				lesson: 'L-SCORM',
				values: {
					'cmi.suspend_data': 'slide-3',
					'cmi.core.lesson_location': '3',
				},
			},
		])
	})

	it.each([
		[
			'another origin',
			{ key: 'cmi.core.lesson_status', value: 'passed' },
			{ origin: 'http://evil.example' },
		],
		[
			'another window',
			{ key: 'cmi.core.lesson_status', value: 'passed' },
			{ source: window },
		],
		['a key outside cmi', { key: 'adl.nav', value: 'x' }, {}],
		[
			'a value that is not a string',
			{ key: 'cmi.core.lesson_status', value: 1 },
			{},
		],
	])('ignores a message from %s', async (_, data, from) => {
		await open()
		postFromPackage(data, from)
		wrapper.unmount()
		await flushPromises()
		expect(saves()).toEqual([])
	})

	it('flushes pending values on unmount', async () => {
		await open()
		postFromPackage({ key: 'cmi.suspend_data', value: 'slide-3' })
		wrapper.unmount()
		await flushPromises()
		expect(saves()).toHaveLength(1)
	})
})

describe('the package ending', () => {
	it.each([
		[
			'continue',
			{
				name: 'Lesson',
				params: { courseName: 'COURSE-1', chapterNumber: '3', lessonNumber: '1' },
			},
		],
		['suspendAll', { name: 'CourseDetail', params: { courseName: 'COURSE-1' } }],
	])('acts on %s once the package terminates, after saving', async (request, route) => {
		outline = [
			{ lessons: [{ name: 'L-SCORM', number: '2-1' }] },
			{ lessons: [{ name: 'L-NEXT', number: '3-1' }] },
		]
		let savesBeforeLeaving = -1
		replace.mockImplementation(() => (savesBeforeLeaving = saves().length))
		await open()
		postFromPackage({ key: 'cmi.suspend_data', value: 'end' })
		postFromPackage({ event: 'nav', value: request })
		await flushPromises()
		expect(replace).not.toHaveBeenCalled()
		postFromPackage({ event: 'finish' })
		await flushPromises()
		expect(replace).toHaveBeenCalledWith(route)
		expect(savesBeforeLeaving).toBe(1)
	})

	it('leaves for the course when the package finishes without a request, as SCORM 1.2 does', async () => {
		await open()
		postFromPackage({ event: 'finish' })
		await flushPromises()
		expect(replace).toHaveBeenCalledWith({
			name: 'CourseDetail',
			params: { courseName: 'COURSE-1' },
		})
	})

	it('stays for a request it does not handle', async () => {
		await open()
		postFromPackage({ event: 'nav', value: 'previous' })
		postFromPackage({ event: 'finish' })
		await flushPromises()
		expect(replace).not.toHaveBeenCalled()
	})
})
