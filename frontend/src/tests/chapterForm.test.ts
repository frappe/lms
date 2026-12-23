import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { toast } from 'frappe-ui'
import { FrappeVue } from '@/data'
import { installFrappe, message, methodOf } from './helpers/frappe'

const { saveAndReplace, uploadZipMock } = vi.hoisted(() => ({
	saveAndReplace: vi.fn(),
	uploadZipMock: vi.fn(),
}))
vi.mock('@/utils/zipUpload', () => ({ uploadZip: uploadZipMock }))
vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal<typeof import('vue-router')>()),
	useRoute: () => ({ hash: '', query: {} }),
}))
vi.mock('@/composables/useFormRoute', () => ({
	useFormRoute: () => ({ close: vi.fn(), saveAndReplace }),
}))
vi.mock('@/components/FormShell.vue', () => ({
	default: { template: '<div><slot /><slot name="actions" /></div>' },
}))

// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import ChapterForm from '@/pages/Forms/ChapterForm.vue'

const OUTLINE =
	'lms.lms.doctype.course_chapter.course_chapter.get_course_outline'
const UPSERT = 'lms.lms.lessons.editing.upsert_chapter'
const DETAILS = 'lms.lms.catalog.course.get_course_details'

describe('the chapter form', () => {
	it('fills from the outline, saves, and refreshes the outline', async () => {
		const { frappe, requests } = installFrappe((req) =>
			methodOf(req) === DETAILS
				? message({ can_edit: true })
				: methodOf(req) === OUTLINE
					? message([{ name: 'CH-1', title: 'Basics', is_scorm_package: 0 }])
					: message('CH-1'),
		)
		const wrapper = mount(ChapterForm, {
			props: { courseName: 'C-1', chapterName: 'CH-1' },
			global: {
				plugins: [[FrappeVue, frappe]],
				provide: { $user: { data: { name: 'author' } } },
			},
		})
		await flushPromises()
		const vm = wrapper.vm as any
		expect(vm.chapter.title).toBe('Basics')

		vm.chapter.title = 'Basics, again'
		await vm.saveChapter()
		await flushPromises()
		const calls = requests.filter((req) => methodOf(req) !== DETAILS)
		expect(calls.map((req) => [req.method, methodOf(req)])).toEqual([
			['GET', OUTLINE],
			['POST', UPSERT],
			['GET', OUTLINE],
		])
		expect(JSON.parse(calls[1].data)).toMatchObject({
			name: 'CH-1',
			course: 'C-1',
			title: 'Basics, again',
		})
		expect(saveAndReplace).toHaveBeenCalled()
	})

	it('is refused to someone who cannot edit the course', async () => {
		const { frappe } = installFrappe((req) =>
			methodOf(req) === DETAILS ? message({ can_edit: false }) : message([]),
		)
		const wrapper = mount(ChapterForm, {
			props: { courseName: 'C-1', chapterName: 'CH-1' },
			global: {
				plugins: [[FrappeVue, frappe]],
				provide: { $user: { data: { name: 'learner' } } },
			},
		})
		await flushPromises()
		expect((wrapper.vm as any).refusal).toBeTruthy()
	})

	describe('uploading a SCORM package', () => {
		const mountScorm = async () => {
			const { frappe } = installFrappe((req) =>
				methodOf(req) === DETAILS
					? message({ can_edit: true })
					: message([{ name: 'CH-1', title: 'Basics', is_scorm_package: 1 }]),
			)
			const wrapper = mount(ChapterForm, {
				props: { courseName: 'C-1', chapterName: 'CH-1' },
				global: {
					plugins: [[FrappeVue, frappe]],
					provide: { $user: { data: { name: 'author' } } },
				},
			})
			await flushPromises()
			return wrapper
		}
		const pick = async (wrapper: any, name: string) => {
			const input = wrapper.find('input[type="file"]')
			Object.defineProperty(input.element, 'files', {
				value: [new File(['zip-bytes'], name)],
				configurable: true,
			})
			await input.trigger('change')
			await flushPromises()
		}

		it('uploads it in chunks and shows the saved file', async () => {
			uploadZipMock.mockResolvedValueOnce({
				name: 'FILE-1',
				file_name: 'pkg.zip',
			})
			const wrapper = await mountScorm()
			await pick(wrapper, 'pkg.zip')
			expect(uploadZipMock).toHaveBeenCalledWith(
				expect.any(File),
				expect.any(Function),
			)
			expect(wrapper.text()).toContain('pkg.zip')
		})

		it.each([
			['a file that is not a zip', 'notes.txt', 'Only zip files are allowed'],
			['an upload the server refuses', 'pkg.zip', 'File too large'],
		])('toasts %s', async (_label, name, expected) => {
			uploadZipMock.mockRejectedValueOnce(new Error('File too large'))
			const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
			const wrapper = await mountScorm()
			await pick(wrapper, name)
			expect(errorToast).toHaveBeenCalledWith(expected)
		})
	})
})
