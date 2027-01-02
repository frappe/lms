import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { translate } from './helpers/translate'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import InstructorsField from '@/components/InlineEdit/InstructorsField.vue'

vi.stubGlobal('__', translate)
vi.mock('frappe-ui', async (original) => ({
	...(await original<object>()),
	createResource: () => ({ data: [], reload: vi.fn(), update: vi.fn() }),
}))

const nameWith = async (modelValue: string[]) => {
	const wrapper = mount(InstructorsField, {
		props: { modelValue, doctype: 'LMS Course' },
		global: { mocks: { __: translate }, stubs: { NewMemberModal: true } },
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
