import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { FrappeVue } from '@/data'
import { installFrappe, message, methodOf } from './helpers/frappe'

const { saveAndReplace } = vi.hoisted(() => ({ saveAndReplace: vi.fn() }))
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

describe('the chapter form', () => {
	it('fills from the outline, saves, and refreshes the outline', async () => {
		const { frappe, requests } = installFrappe((req) =>
			methodOf(req) === OUTLINE
				? message([{ name: 'CH-1', title: 'Basics', is_scorm_package: 0 }])
				: message('CH-1')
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
		expect(requests.map((req) => [req.method, methodOf(req)])).toEqual([
			['GET', OUTLINE],
			['POST', UPSERT],
			['GET', OUTLINE],
		])
		expect(JSON.parse(requests[1].data)).toMatchObject({
			name: 'CH-1',
			course: 'C-1',
			title: 'Basics, again',
		})
		expect(saveAndReplace).toHaveBeenCalled()
	})
})
