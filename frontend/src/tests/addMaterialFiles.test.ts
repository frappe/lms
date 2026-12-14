/**
 * Several files can be picked at once to teach a course from: each uploads as a private file, and
 * all of them are read in one call, one after another.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const server = vi.hoisted(() => ({ calls: [] as [string, any][], uploads: [] as [string, any][] }))

vi.mock('frappe-ui', () => ({
	toast: { error: vi.fn() },
	Button: { props: ['label'], template: '<button>{{ label }}</button>' },
	Dropdown: { template: '<div><slot /></div>' },
	FileUploadHandler: class {
		on() {}
		async upload(file: File, options: any) {
			server.uploads.push([file.name, options])
			return { file_url: `/private/files/${file.name}` }
		}
	},
}))

import { toast } from 'frappe-ui'
import AddMaterialMenu from '@/components/Courses/AddMaterialMenu.vue'
import { installFrappe, message, methodOf } from './helpers/frappe'

beforeEach(() => {
	installFrappe((req) => {
		server.calls.push([methodOf(req), JSON.parse(req.data)])
		return message([])
	})
	server.calls = []
	server.uploads = []
	vi.mocked(toast.error).mockClear()
})

describe('adding several files at once', () => {
	it('uploads each as private and reads them all in one call', async () => {
		const wrapper = mount(AddMaterialMenu, {
			props: { ensureCourse: async () => 'data-handling' },
			global: {
				mocks: { __: (globalThis as any).__ },
				stubs: { AddLinkDialog: true, AddCourseDialog: true, FindMaterialDialog: true },
			},
		})
		const input = wrapper.get('[data-testid="material-files"]')
		expect(input.attributes('multiple')).toBeDefined()
		const files = [
			new File(['a'], 'Data Breach Procedure.pdf'),
			new File(['b'], 'Data Protection Policy.pdf'),
		]
		Object.defineProperty(input.element, 'files', { value: files, configurable: true })
		await input.trigger('change')
		await flushPromises()

		expect(server.uploads).toEqual([
			['Data Breach Procedure.pdf', { private: true }],
			['Data Protection Policy.pdf', { private: true }],
		])
		expect(server.calls).toEqual([
			[
				'lms.lms.ai.api.add_source',
				{
					course: 'data-handling',
					file_urls: [
						'/private/files/Data Breach Procedure.pdf',
						'/private/files/Data Protection Policy.pdf',
					],
				},
			],
		])
		expect(wrapper.emitted('changed')).toHaveLength(1)
	})

	it('leaves out a file of another type, names it, and still reads the rest', async () => {
		const wrapper = mount(AddMaterialMenu, {
			props: { ensureCourse: async () => 'data-handling' },
			global: {
				mocks: { __: (globalThis as any).__ },
				stubs: { AddLinkDialog: true, AddCourseDialog: true, FindMaterialDialog: true },
			},
		})
		const input = wrapper.get('[data-testid="material-files"]')
		const files = [new File(['a'], 'Policy.pdf'), new File(['b'], 'Budget.xlsx')]
		Object.defineProperty(input.element, 'files', { value: files, configurable: true })
		await input.trigger('change')
		await flushPromises()

		expect(server.uploads.map(([name]) => name)).toEqual(['Policy.pdf'])
		expect(server.calls[0][1].file_urls).toEqual(['/private/files/Policy.pdf'])
		expect(vi.mocked(toast.error).mock.calls[0][0]).toContain('Budget.xlsx')
	})
})

describe('a move to a renamed course while files upload', () => {
	it('waits until the files are in', async () => {
		const { BEFORE_COURSE_MOVE } = await import('@/utils/courseRename')
		let finishUpload!: () => void
		const uploaded = new Promise<void>((resolve) => (finishUpload = resolve))
		const handler = (await import('frappe-ui')).FileUploadHandler as any
		const realUpload = handler.prototype.upload
		handler.prototype.upload = async function (file: File) {
			await uploaded
			return { file_url: `/private/files/${file.name}` }
		}
		const wrapper = mount(AddMaterialMenu, {
			props: { ensureCourse: async () => 'untitled-course-2' },
			global: {
				mocks: { __: (globalThis as any).__ },
				stubs: { AddLinkDialog: true, AddCourseDialog: true, FindMaterialDialog: true },
			},
		})
		const input = wrapper.get('[data-testid="material-files"]')
		Object.defineProperty(input.element, 'files', { value: [new File(['a'], 'Policy.pdf')], configurable: true })
		await input.trigger('change')
		await flushPromises()

		const waits: Promise<unknown>[] = []
		window.dispatchEvent(new CustomEvent(BEFORE_COURSE_MOVE, { detail: { wait: (p: Promise<unknown>) => waits.push(p) } }))
		let moved = false
		Promise.all(waits).then(() => (moved = true))
		await flushPromises()
		expect(waits).toHaveLength(1)
		expect(moved).toBe(false)
		finishUpload()
		await flushPromises()
		expect(moved).toBe(true)
		handler.prototype.upload = realUpload
		wrapper.unmount()
	})
})
