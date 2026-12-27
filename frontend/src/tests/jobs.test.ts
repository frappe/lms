import { beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import dayjs from 'dayjs'
import { flushPromises, mount } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest, Respond } from './helpers/frappe'
import { FrappeVue } from '@/data'
import type { FrappeConfig } from '@/data'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import Jobs from '@/pages/Jobs.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import JobDetail from '@/pages/JobDetail.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import JobApplications from '@/pages/JobApplications.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import JobForm from '@/pages/Forms/JobForm.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import JobApplicationModal from '@/components/Modals/JobApplicationModal.vue'

const { toast, push } = vi.hoisted(() => ({
	toast: { success: vi.fn(), error: vi.fn() },
	push: vi.fn(),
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
vi.mock('@/stores/session', () => ({
	sessionStore: () => ({ brand: {} }),
}))
vi.mock('@/stores/settings', () => ({
	useSettings: () => ({ settings: { data: {} } }),
}))

let requests: MockRequest[]
let plugins: [typeof FrappeVue, FrappeConfig][]
/** The SDK, with this mount's swrv reading the same cache. */
const serve = (respond: Respond) => {
	const installed = installFrappe(respond)
	requests = installed.requests
	plugins = [[FrappeVue, installed.frappe]]
}
const called = () =>
	requests.map((req) => `${req.method} ${methodOf(req).split('.').pop()}`)
const sent = (req: MockRequest) =>
	req.method === 'GET' ? Object.fromEntries(req.params) : JSON.parse(req.data)

beforeEach(() => {
	vi.clearAllMocks()
	history.replaceState(null, '')
})

describe('Jobs', () => {
	const jobs = (count: number, from = 0) =>
		Array.from({ length: count }, (_, i) => ({ name: `JOB-${from + i}` }))

	it('lists open jobs and their count through POSTs, then loads more', async () => {
		serve((req) => {
			if (methodOf(req).endsWith('count')) return message(30)
			return message(sent(req).start ? jobs(6, 24) : jobs(24))
		})
		const wrapper = mount(Jobs, {
			global: {
				plugins,
				provide: { $user: { data: null } },
				stubs: { ListPage: true, RouterLink: true },
			},
		})
		await flushPromises()
		expect(called().sort()).toEqual([
			'POST get_job_opportunities',
			'POST get_job_opportunities_count',
		])
		const list = () => wrapper.findComponent({ name: 'ListPage' })
		expect(sent(requests[0]).filters).toEqual({ status: 'Open' })
		expect(list().props('rows')).toHaveLength(24)
		expect(list().props('totalCount')).toBe(30)
		expect(list().props('hasNextPage')).toBe(true)

		list().vm.$emit('load-more')
		await flushPromises()
		const more = requests.at(-1)!
		expect(sent(more)).toMatchObject({ start: 24, page_length: 24 })
		expect(list().props('rows')).toHaveLength(30)
		expect(list().props('hasNextPage')).toBe(false)
	})
})

describe('JobDetail', () => {
	it('asks whether a signed-in user applied once the job is known', async () => {
		serve((req) =>
			message(
				methodOf(req).endsWith('has_applied')
					? true
					: { name: 'JOB-1', job_title: 'Dev', description: '' }
			)
		)
		const wrapper = mount(JobDetail, {
			props: { job: 'JOB-1' },
			global: {
				plugins,
				provide: { $user: reactive({ data: { name: 'a@x.com' } }) },
				stubs: { PageHeader: true, JobApplicationModal: true },
			},
		})
		await flushPromises()
		expect(called()).toEqual(['GET get_job_details', 'GET has_applied'])
		expect(sent(requests[1])).toEqual({ job: 'JOB-1' })
		expect(wrapper.text()).toContain('Dev')
	})
})

describe('JobApplicationModal', () => {
	const DialogStub = { props: ['actions'], template: '<div><slot /></div>' }

	it('applies through a POST and refreshes whether the user applied', async () => {
		serve(() => message(null))
		const application = { mutate: vi.fn() }
		const wrapper = mount(JobApplicationModal, {
			props: { job: 'JOB-1', modelValue: true, application },
			global: {
				plugins,
				stubs: {
					Dialog: DialogStub,
					ChunkedFileUploader: {
						emits: ['success'],
						template: `<button data-testid="upload" @click="$emit('success', { file_url: '/r.pdf', file_name: 'r.pdf' })" />`,
					},
				},
			},
		})
		await wrapper.find('[data-testid="upload"]').trigger('click')
		const dialog = wrapper.findComponent(DialogStub)
		const close = vi.fn()
		await dialog.props('actions')[0].onClick({ close })
		await flushPromises()
		expect(called()).toEqual(['POST apply'])
		expect(sent(requests[0])).toEqual({ job: 'JOB-1', resume: '/r.pdf' })
		expect(application.mutate).toHaveBeenCalled()
		expect(close).toHaveBeenCalled()
	})
})

describe('JobForm', () => {
	it('loads the job into the form and saves it through a POST', async () => {
		serve((req) =>
			message(
				methodOf(req).endsWith('get_job_form')
					? { job_title: 'Dev', status: 'Open' }
					: 'JOB-1'
			)
		)
		const wrapper = mount(JobForm, {
			props: { jobName: 'JOB-1' },
			global: {
				plugins,
				provide: { $user: { data: { name: 'a@x.com' } } },
				stubs: {
					PageHeader: { template: '<div><slot name="actions" /></div>' },
					HeaderButton: {
						template: '<button data-testid="save" />',
					},
					ShortcutTooltip: { template: '<div><slot /></div>' },
					Link: true,
					Uploader: true,
					RichTextEditor: true,
				},
			},
		})
		await flushPromises()
		expect(called()).toEqual(['GET get_job_form'])
		await wrapper.find('[data-testid="save"]').trigger('click')
		await flushPromises()
		expect(called()).toEqual(['GET get_job_form', 'POST save_job_opportunity'])
		expect(sent(requests[1])).toMatchObject({
			job: 'JOB-1',
			details: { job_title: 'Dev', status: 'Open' },
		})
		expect(push).toHaveBeenCalledWith({
			name: 'JobDetail',
			params: { job: 'JOB-1' },
		})
	})
})

describe('JobApplications', () => {
	const DialogStub = { props: ['actions'], template: '<div />' }

	it('lists applications through a GET and emails an applicant through a POST', async () => {
		serve((req) => {
			if (methodOf(req).endsWith('get_applications'))
				return message({
					total: 1,
					applications: [{ name: 'APP-1', full_name: 'Ada' }],
				})
			if (methodOf(req).endsWith('get_job_details'))
				return message({ job_title: 'Dev' })
			return message(null)
		})
		const wrapper = mount(JobApplications, {
			props: { job: 'JOB-1' },
			global: {
				plugins,
				provide: { $dayjs: dayjs },
				stubs: { ListPage: true, Dialog: DialogStub, RichTextEditor: true },
			},
		})
		await flushPromises()
		const list = wrapper.findComponent({ name: 'ListPage' })
		expect(list.props('totalCount')).toBe(1)
		expect(list.props('rows')[0].full_name).toBe('Ada')
		const read = requests.find((req) =>
			methodOf(req).endsWith('get_applications')
		)!
		expect(read.method).toBe('GET')
		expect(sent(read)).toEqual({ job: 'JOB-1', search: '', page_length: '24' })

		const vm = wrapper.vm as unknown as {
			getActionOptions: (row: object) => { onClick: () => void }[]
		}
		vm.getActionOptions({ name: 'APP-1', full_name: 'Ada' }).at(-1)!.onClick()
		await flushPromises()
		const close = vi.fn()
		const dialog = wrapper.findComponent(DialogStub)
		;(
			wrapper.vm as unknown as { emailForm: { message: string } }
		).emailForm.message = '<p>Hi</p>'
		await dialog.props('actions')[0].onClick({ close })
		await flushPromises()
		const email = requests.at(-1)!
		expect(email.method).toBe('POST')
		expect(sent(email)).toEqual({
			application: 'APP-1',
			subject: 'Job Application for Dev - Ada',
			message: '<p>Hi</p>',
		})
		expect(close).toHaveBeenCalled()
	})
})
