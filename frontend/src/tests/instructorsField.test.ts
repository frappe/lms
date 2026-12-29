import { describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { installFrappe, message } from './helpers/frappe'
import { FrappeVue } from '@/data'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import InstructorsField from '@/components/InlineEdit/InstructorsField.vue'

const nameWith = async (modelValue: string[]) => {
	const { frappe } = installFrappe(() => message([]))
	const wrapper = mount(InstructorsField, {
		props: { modelValue, doctype: 'LMS Course' },
		global: { plugins: [[FrappeVue, frappe]], stubs: { NewMemberModal: true } },
	})
	await flushPromises()
	return wrapper.find('button').attributes('aria-label')
}

describe('the instructor picker name', () => {
	it('invites when nobody is picked', async () => {
		expect(await nameWith([])).toBe('Add instructors')
	})

	it('names who is picked, since it replaces the visible text', async () => {
		expect(await nameWith(['ada@x.com'])).toBe('Instructors: ada')
	})
})
