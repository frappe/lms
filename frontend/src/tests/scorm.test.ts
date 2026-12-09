import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'

const { replace, call, created } = vi.hoisted(() => ({
	replace: vi.fn(),
	call: vi.fn(() => Promise.resolve()),
	created: [] as any[],
}))

vi.mock('vue-router', () => ({ useRouter: () => ({ replace }) }))
vi.mock('frappe-ui', async () => {
	const { reactive } = await import('vue')
	const passthrough = { template: '<div><slot /></div>' }
	return {
		createResource: (config: any) => {
			const resource = reactive({
				data: null,
				error: null,
				config,
				reload: vi.fn(),
				fetch: vi.fn(),
			})
			created.push(resource)
			return resource
		},
		call,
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
const SAVE_URL =
	'lms.lms.doctype.course_lesson.course_lesson.save_scorm_progress'
const LAUNCH_FILE = '/scorm-play/0123/COURSE-1/CH-SCORM/index.html'

const playback = () =>
	created.find((resource) => resource.config.url === PLAYBACK_URL)

let wrapper: VueWrapper
let vm: any

async function answer(overrides: Record<string, unknown> = {}) {
	const data = {
		title: 'SCORM Chapter',
		lesson: 'L-SCORM',
		locked: 0,
		can_access: 1,
		launch_file: LAUNCH_FILE,
		...overrides,
	}
	playback().data = data
	playback().config.onSuccess(data)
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

beforeEach(async () => {
	created.length = 0
	replace.mockReset()
	call.mockClear()
	wrapper = mount(SCORMChapter, {
		attachTo: document.body,
		props: { courseName: 'COURSE-1', chapterName: 'CH-SCORM' },
	})
	vm = wrapper.vm
	await flushPromises()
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
		await answer(overrides)
		expect(STATES.filter((state) => vm[state])).toEqual(states)
	})

	it('fetches the outline only for a locked chapter', async () => {
		const outline = created.find((r) =>
			r.config.url.endsWith('get_course_outline')
		)
		await answer()
		expect(outline.fetch).not.toHaveBeenCalled()
		await answer({ locked: 1, launch_file: null })
		expect(outline.fetch).toHaveBeenCalled()
	})

	it('asks again while processing, less often each time, then stops', async () => {
		vi.useFakeTimers()
		const delays: number[] = []
		for (let poll = 0; poll < 10 && !vm.hasStoppedPolling; poll++) {
			const before = playback().reload.mock.calls.length
			await answer({ status: 'Processing', launch_file: null })
			const started = Date.now()
			while (
				playback().reload.mock.calls.length === before &&
				Date.now() - started < 60000
			)
				vi.advanceTimersByTime(1000)
			if (playback().reload.mock.calls.length > before)
				delays.push(Date.now() - started)
		}
		expect(delays).toEqual([
			3000, 6000, 12000, 24000, 30000, 30000, 30000, 30000,
		])
		expect(vm.hasStoppedPolling).toBe(true)
	})

	it('leaves for the course when the chapter does not resolve', async () => {
		playback().config.onError(new Error('not found'))
		expect(replace).toHaveBeenCalledWith({
			name: 'CourseDetail',
			params: { courseName: 'COURSE-1' },
		})
	})
})

describe('the SCORM bridge', () => {
	it('saves a status change at once, against the lesson the server named', async () => {
		await answer()
		postFromPackage({ key: 'cmi.core.lesson_status', value: 'passed' })
		expect(call).toHaveBeenCalledWith(SAVE_URL, {
			lesson: 'L-SCORM',
			values: { 'cmi.core.lesson_status': 'passed' },
		})
	})

	it('batches other values for a second', async () => {
		vi.useFakeTimers()
		await answer()
		postFromPackage({ key: 'cmi.suspend_data', value: 'slide-3' })
		postFromPackage({ key: 'cmi.core.lesson_location', value: '3' })
		expect(call).not.toHaveBeenCalled()
		vi.advanceTimersByTime(1000)
		expect(call).toHaveBeenCalledOnce()
		expect(call).toHaveBeenCalledWith(SAVE_URL, {
			lesson: 'L-SCORM',
			values: {
				'cmi.suspend_data': 'slide-3',
				'cmi.core.lesson_location': '3',
			},
		})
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
		await answer()
		postFromPackage(data, from)
		wrapper.unmount()
		expect(call).not.toHaveBeenCalled()
	})

	it('flushes pending values on unmount', async () => {
		await answer()
		postFromPackage({ key: 'cmi.suspend_data', value: 'slide-3' })
		wrapper.unmount()
		expect(call).toHaveBeenCalledOnce()
	})
})
