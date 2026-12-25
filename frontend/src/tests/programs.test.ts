import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount, shallowMount } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest, Respond } from './helpers/frappe'
import { FrappeVue } from '@/data'
import { openFormRoute } from '@/composables/useFormRoute'
import type { FrappeConfig } from '@/data'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import Programs from '@/pages/Programs/Programs.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import ProgramForm from '@/pages/Forms/ProgramForm.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import ProgramDetail from '@/pages/Programs/ProgramDetail.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import ProgramEnrollment from '@/pages/Programs/ProgramEnrollment.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import StudentPrograms from '@/pages/Programs/StudentPrograms.vue'

const { toast, push, saveAndReplace, access } = vi.hoisted(() => ({
	access: { data: true as boolean | undefined, error: undefined as unknown },
	toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
	push: vi.fn(),
	saveAndReplace: vi.fn(),
}))
vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<typeof import('frappe-ui')>()),
	toast,
	usePageMeta: vi.fn(),
}))
vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal<typeof import('vue-router')>()),
	useRouter: () => ({ push }),
}))
vi.mock('@/composables/useFormRoute', () => ({
	useFormRoute: () => ({ close: vi.fn(), saveAndReplace }),
	openFormRoute: vi.fn(),
}))
vi.mock('@/data/can', () => ({
	useCan: () => ({ data: ref(access.data), error: ref(access.error) }),
}))
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ brand: {} }) }))

let requests: MockRequest[]
let plugins: [typeof FrappeVue, FrappeConfig][]
/** The SDK, with this mount's swrv reading the same cache. */
const serve = (respond: Respond) => {
	const installed = installFrappe(respond)
	requests = installed.requests
	plugins = [[FrappeVue, installed.frappe]]
}
const pathOf = (req: MockRequest) =>
	decodeURIComponent(req.url.replace(/^.*\/api\//, '').split('?')[0])
const called = () => requests.map((req) => `${req.method} ${pathOf(req)}`)
const sent = (req: MockRequest) =>
	req.method === 'GET' ? Object.fromEntries(req.params) : JSON.parse(req.data)

beforeEach(() => {
	vi.clearAllMocks()
	Object.assign(access, { data: true, error: undefined })
})

describe('Programs', () => {
	const rows = (count: number) =>
		Array.from({ length: count }, (_, i) => ({ name: `P-${i}`, can_edit: i > 0 }))

	it('lists published programs with a count, and loads more by growing the limit', async () => {
		serve((req) =>
			message({ programs: rows(Math.min(30, Number(req.params.limit))), total: 30 })
		)
		const wrapper = mount(Programs, {
			global: {
				plugins,
				provide: { $user: { data: { can_create_program: true, can_manage_all_records: true } } },
				stubs: { ListPage: true, RouterView: true },
				mocks: { $route: { params: {} } },
			},
		})
		await flushPromises()
		expect(called()).toEqual([
			'GET method/lms.lms.doctype.lms_program.lms_program.get_program_list',
		])
		expect(sent(requests[0])).toEqual({ published: '1', limit: '24' })
		const page = () => wrapper.findComponent({ name: 'ListPage' })
		expect(page().props('rows')).toHaveLength(24)
		expect(page().props('totalCount')).toBe(30)
		expect(page().props('hasNextPage')).toBe(true)

		page().vm.$emit('load-more')
		await flushPromises()
		expect(Number(requests.at(-1)!.params.limit)).toBe(48)
		expect(page().props('rows')).toHaveLength(30)
		expect(page().props('hasNextPage')).toBe(false)
	})

	it("opens the form of the author's own program, and enrollment for a colleague's", async () => {
		serve(() => message({ programs: rows(2), total: 2 }))
		const ListPage = defineComponent({
			props: { rows: { type: Array, required: true } },
			setup: (props, { slots }) => () =>
				h('div', props.rows.map((row) => slots.card?.({ row }))),
		})
		const wrapper = mount(Programs, {
			global: {
				plugins,
				provide: { $user: { data: { can_create_program: true } } },
				stubs: { ListPage, RouterView: true },
				mocks: { $route: { params: {} } },
			},
		})
		await flushPromises()
		for (const card of wrapper.findAll('button')) await card.trigger('click')
		expect(vi.mocked(openFormRoute).mock.calls.map(([, to]) => to)).toEqual([
			{ name: 'ProgramEnrollment', params: { programName: 'P-0' } },
			{ name: 'ProgramForm', params: { programName: 'P-1' } },
		])
	})
})

describe('ProgramForm', () => {
	const DOC = {
		name: 'Path',
		title: 'Path',
		published: 1,
		enforce_course_order: 0,
		program_members: [],
	}

	it('loads the program and its courses, and saves through a PUT', async () => {
		serve((req) => {
			if (methodOf(req) === 'frappe.client.get_list')
				return message([{ name: 'row-1', course: 'c1', idx: 1 }])
			if (methodOf(req) === 'frappe.client.get') return message(DOC)
			return { data: { data: DOC } }
		})
		const wrapper = mount(ProgramForm, {
			props: { programName: 'Path' },
			global: {
				plugins,
				provide: { $user: { data: { can_create_program: true, can_manage_all_records: true } } },
				stubs: {
					FormShell: {
						template:
							'<div><slot v-if="!$attrs.loading" /><slot name="actions" /></div>',
					},
					HeaderButton: {
						template: '<button :data-testid="$attrs[\'data-testid\']" />',
					},
					ResponsiveListView: true,
					ListView: true,
					ProgramProgressSummary: true,
					Dialog: true,
					Link: true,
				},
			},
		})
		await flushPromises()
		expect(called().sort()).toEqual([
			'GET resource/LMS Program/Path',
			'POST method/frappe.client.get_list',
		])
		const courses = requests.find((req) => methodOf(req).endsWith('get_list'))!
		expect(sent(courses)).toMatchObject({
			doctype: 'LMS Program Course',
			parent: 'LMS Program',
			filters: { parent: 'Path' },
		})

		await wrapper.find('[data-testid="program-save"]').trigger('click')
		await flushPromises()
		const save = requests.find((req) => req.method === 'PUT')!
		expect(pathOf(save)).toBe('resource/LMS Program/Path')
		expect(sent(save).program_courses).toEqual([
			{ name: 'row-1', course: 'c1', idx: 1 },
		])
		expect(toast.success).toHaveBeenCalledWith('Program updated successfully')
		expect(wrapper.emitted('saved')).toHaveLength(1)
	})

	it('says why it cannot open when the permission check fails', async () => {
		Object.assign(access, { data: undefined, error: { messages: ['Server is busy'] } })
		serve(() => message(null))
		const wrapper = shallowMount(ProgramForm, {
			props: { programName: 'Path' },
			global: {
				plugins,
				provide: { $user: { data: { can_create_program: true } } },
			},
		})
		await flushPromises()
		expect(wrapper.findComponent({ name: 'FormShell' }).props()).toMatchObject({
			loading: false,
			message: 'Server is busy',
		})
	})
})

describe('ProgramDetail', () => {
	it('sends a viewer who is not a member back to Programs', async () => {
		serve(() => message({ name: 'Path', is_member: false, courses: [] }))
		mount(ProgramDetail, {
			props: { programName: 'Path' },
			global: { plugins, stubs: { PageHeader: true } },
		})
		await flushPromises()
		expect(called()).toEqual([
			'GET method/lms.lms.doctype.lms_program.lms_program.get_program_details',
		])
		expect(push).toHaveBeenCalledWith({ name: 'Programs' })
	})
})

describe('ProgramEnrollment', () => {
	it('enrolls through a POST and moves on to the program', async () => {
		serve((req) =>
			message(
				methodOf(req).endsWith('get_program_details')
					? { name: 'Path', courses: [] }
					: null
			)
		)
		const wrapper = mount(ProgramEnrollment, {
			props: { programName: 'Path' },
			global: {
				plugins,
				provide: { $user: { data: { name: 'a@x.com' } } },
				stubs: {
					FormShell: { template: '<div><slot /><slot name="actions" /></div>' },
					HeaderButton: {
						template: '<button />',
					},
				},
			},
		})
		await flushPromises()
		await wrapper
			.find('[data-testid="program-enrollment-confirm"]')
			.trigger('click')
		await flushPromises()
		const enroll = requests.at(-1)!
		expect(enroll.method).toBe('POST')
		expect(methodOf(enroll)).toBe(
			'lms.lms.doctype.lms_program.lms_program.enroll_in_program'
		)
		expect(sent(enroll)).toEqual({ program: 'Path' })
		expect(saveAndReplace).toHaveBeenCalledWith({
			name: 'ProgramDetail',
			params: { programName: 'Path' },
		})
	})
})

describe('StudentPrograms', () => {
	it("shows the learner's programs by tab", async () => {
		serve(() =>
			message({ enrolled: [{ name: 'Path', progress: 50 }], published: [] })
		)
		const wrapper = mount(StudentPrograms, {
			global: { plugins, stubs: { TabButtons: true } },
		})
		await flushPromises()
		expect(called()).toEqual([
			'GET method/lms.lms.doctype.lms_program.lms_program.get_programs',
		])
		expect(wrapper.text()).toContain('Path')
	})
})
