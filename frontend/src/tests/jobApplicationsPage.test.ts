import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import dayjs from 'dayjs'

// The poster holds no right on the applications themselves: the page reads
// them, and opens a resume, through Learning's own methods.

const requests = vi.hoisted(() => [] as { url: string; params: any }[])
const openExternal = vi.hoisted(() => vi.fn())

const answers: Record<string, unknown> = {
	'lms.lms.api.get_job_applications': [
		{
			name: 'APP-1',
			creation: '2026-12-01 10:00:00',
			resume: '/private/files/cv.pdf',
			full_name: 'Ann Applicant',
		},
	],
	'lms.lms.api.get_job_applications_count': 1,
	'lms.lms.api.get_job_details': { job_title: 'Teacher' },
}

vi.mock('@/utils/openExternal', () => ({ openExternal }))
vi.mock('../stores/session', () => ({ sessionStore: () => ({ brand: {} }) }))
vi.mock('@/components/RichTextEditor.vue', () => ({
	default: { template: '<div />' },
}))
vi.mock('@/components/Layouts/pages/ListPage.vue', () => ({
	default: {
		name: 'ListPage',
		props: ['rows', 'columns'],
		template: '<div />',
	},
}))

import { setConfig } from 'frappe-ui'
import JobApplications from '@/pages/JobApplications.vue'

describe('job applications page', () => {
	it('lists applicants and opens a resume through Learning', async () => {
		setConfig('resourceFetcher', async ({ url, params }: any) => {
			requests.push({ url, params })
			return answers[url]
		})
		const page = mount(JobApplications, {
			props: { job: 'teacher-acme' },
			global: {
				provide: { $dayjs: dayjs },
				mocks: { __: (globalThis as any).__ },
			},
		})
		await flushPromises()

		expect(requests.map((request) => request.url).sort()).toEqual(
			Object.keys(answers).sort()
		)
		const list = page.findComponent({ name: 'ListPage' })
		expect(list.props('rows')).toMatchObject([
			{ full_name: 'Ann Applicant', applied_on: '01 Dec 2026' },
		])

		const vm = page.vm as any
		const [viewResume] = vm.$.setupState.getActionOptions(
			list.props('rows')[0]
		)
		viewResume.onClick()
		expect(openExternal).toHaveBeenCalledWith(
			'/api/method/lms.lms.api.download_resume?application=APP-1'
		)
	})
})
