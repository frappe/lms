import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { withSetup } from './helpers/withSetup'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest, Respond } from './helpers/frappe'

const { toast, push } = vi.hoisted(() => ({
	toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn() },
	push: vi.fn(),
}))

vi.mock('frappe-ui', () => ({ toast, dialog: { confirm: vi.fn() } }))
vi.mock('vue-router', () => ({
	useRouter: () => ({ push }),
	useRoute: () => ({ params: {} }),
}))
vi.mock('@framework/ui/telemetry/index', () => ({
	useTelemetry: () => ({ capture: vi.fn() }),
}))
vi.mock('@/utils', () => ({ updateMetaInfo: vi.fn(), cleanError: String }))
vi.mock('@/utils/exportCourse', () => ({ exportCourseAsZip: vi.fn() }))

import { useCourseActions } from '@/composables/useCourseActions'
import { useCourseDraft } from '@/composables/useCourseDraft'
import { useCoursePickerItems } from '@/composables/useCoursePickerItems'

let requests: MockRequest[]
const serve = (respond: Respond) => ({ requests } = installFrappe(respond))
const body = (req: MockRequest) => JSON.parse(req.data)

beforeEach(() => {
	vi.clearAllMocks()
	serve(() => message({}))
})

describe('course actions', () => {
	const course = { data: { name: 'c1', published: 0 }, reload: vi.fn() }
	const open = () =>
		withSetup(() => useCourseActions(course as never), { $user: {} })

	it('publishes through a POST to set_value and reloads the course', async () => {
		const actions = open()
		actions.togglePublish()
		expect(actions.publish.loading).toBe(true)
		await flushPromises()
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe('frappe.client.set_value')
		expect(body(requests[0])).toEqual({
			doctype: 'LMS Course',
			name: 'c1',
			fieldname: 'published',
			value: 1,
		})
		expect(course.reload).toHaveBeenCalled()
		expect(actions.publish.loading).toBe(false)
	})

	it('shows the server message when publishing fails', async () => {
		serve(() => ({
			status: 417,
			data: {
				_server_messages: JSON.stringify([
					JSON.stringify({ message: 'No chapters' }),
				]),
			},
		}))
		open().togglePublish()
		await flushPromises()
		expect(toast.error).toHaveBeenCalledWith('No chapters')
		expect(course.reload).not.toHaveBeenCalled()
	})
})

describe('a course draft', () => {
	it('inserts the course, then its chapters and lessons, all by POST', async () => {
		serve((req) =>
			message(
				methodOf(req).endsWith('upsert_chapter')
					? { name: 'ch1' }
					: { name: 'c9' }
			)
		)
		const onCreated = vi.fn()
		const draft = withSetup(() => useCourseDraft('ada', onCreated))
		Object.assign(draft.resource.doc!, {
			title: 'Python',
			short_introduction: 'Learn',
			description: '<p>All</p>',
			category: 'Code',
		})
		draft.draftChapters.value = [{ title: 'Basics', lessons: ['Hello'] }]
		await draft.submit()
		await flushPromises()
		expect(requests.map((req) => [req.method, methodOf(req)])).toEqual([
			['POST', 'frappe.client.insert'],
			['POST', 'lms.lms.lessons.editing.upsert_chapter'],
			['POST', 'lms.lms.lessons.editing.create_lesson'],
		])
		expect(body(requests[2])).toEqual({ chapter: 'ch1', title: 'Hello' })
		expect(onCreated).toHaveBeenCalledWith('c9')
	})
})

describe('the course picker', () => {
	it('lists published courses on the first load only, by POST', async () => {
		serve(() =>
			message([
				{ name: 'c1', title: 'Python' },
				{ name: 'c2', title: 'Go' },
			])
		)
		const picker = withSetup(() =>
			useCoursePickerItems(
				() => ['c1'],
				() => null
			)
		)
		await flushPromises()
		expect(requests).toHaveLength(0)
		picker.load()
		picker.load()
		await flushPromises()
		expect(requests).toHaveLength(1)
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe('lms.lms.catalog.courses.get_courses')
		expect(picker.items.value.map((item) => item.value)).toEqual(['c2'])
		expect(picker.byName.value.c1.title).toBe('Python')
	})
})

describe('the examples', () => {
	it('are asked once, by GET, for every page that marks them', async () => {
		serve(() => message({ course: 'c1', batch: null, has_own_course: false }))
		const { useExamples } = await import('@/composables/useExamples')
		const first = withSetup(() => useExamples(() => true))
		const second = withSetup(() => useExamples(() => true))
		await flushPromises()
		expect(requests).toHaveLength(1)
		expect(requests[0].method).toBe('GET')
		expect(methodOf(requests[0])).toContain('lms.lms.ai.api.example_content')
		expect(first.isExampleCourse('c1')).toBe(true)
		expect(second.course.value).toBe('c1')
	})
})
