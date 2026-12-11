/**
 * Several files can be picked at once to teach a course from: each uploads as a private file, and
 * all of them are read in one call, one after another.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const server = vi.hoisted(() => ({ calls: [] as [string, any][], uploads: [] as [string, any][] }))

vi.mock('frappe-ui', () => ({
	call: vi.fn(async (method: string, args: any) => {
		server.calls.push([method, args])
		return []
	}),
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

import AddMaterialMenu from '@/components/Courses/AddMaterialMenu.vue'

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
})
