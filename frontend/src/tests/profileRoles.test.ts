/**
 * @vitest-environment jsdom
 *
 * The role switches on a member's profile: a save the server refuses puts the
 * switch back, and a toggle made while a save is in flight is undone.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const { callMock, toastSuccess, toastError } = vi.hoisted(() => ({
	callMock: vi.fn(),
	toastSuccess: vi.fn(),
	toastError: vi.fn(),
}))

vi.mock('frappe-ui', () => ({
	call: callMock,
	// Loaded with no roles, so the page shows its switches rather than the skeleton.
	createResource: () => ({ reload: vi.fn(), data: {}, error: null }),
	toast: { success: toastSuccess, error: toastError },
}))
vi.mock('@/utils', () => ({
	convertToTitleCase: (text: string) =>
		text.replace(/\b\w/g, (letter) => letter.toUpperCase()),
}))
vi.mock('@/components/Controls/BooleanSwitch.vue', () => ({
	default: {
		name: 'BooleanSwitch',
		props: ['label', 'modelValue'],
		emits: ['update:modelValue'],
		render: () => null,
	},
}))

import ProfileRoles from '@/pages/ProfileRoles.vue'

const REFUSED = 'Only a System Manager can change this account.'

const mountRoles = () =>
	mount(ProfileRoles, {
		props: { profile: { data: { name: 'member@example.com' } } },
		global: { mocks: { __: (text: string) => text } },
	})

// The page's role switches emit `toggle(key, value)`; the Moderator row is keyed `moderator`.
const moderatorSwitch = (wrapper: ReturnType<typeof mountRoles>) => {
	const switches = () => wrapper.findComponent({ name: 'RoleSwitches' })
	return {
		toggle: (value: boolean) => switches().vm.$emit('toggle', 'moderator', value),
		value: () => switches().props('modelValue').moderator,
	}
}

beforeEach(() => {
	callMock.mockReset()
	toastSuccess.mockReset()
	toastError.mockReset()
})

describe('profile role switches', () => {
	it('saves a toggled role', async () => {
		callMock.mockResolvedValue(undefined)
		const wrapper = mountRoles()
		const row = moderatorSwitch(wrapper)

		row.toggle(true)
		await flushPromises()

		expect(callMock).toHaveBeenCalledWith('lms.lms.api.save_role', {
			user: 'member@example.com',
			role: 'Moderator',
			value: true,
		})
		expect(row.value()).toBe(true)
		expect(toastSuccess).toHaveBeenCalledOnce()
	})

	it('puts the switch back when the server refuses the save', async () => {
		callMock.mockRejectedValue({ messages: [REFUSED] })
		const wrapper = mountRoles()
		const row = moderatorSwitch(wrapper)

		row.toggle(true)
		await flushPromises()

		expect(row.value()).toBe(false)
		expect(toastError).toHaveBeenCalledWith(REFUSED)
		expect(toastSuccess).not.toHaveBeenCalled()
	})

	it('undoes a toggle made while the same role is saving', async () => {
		let refuse: (error: unknown) => void = () => {}
		callMock.mockReturnValue(
			new Promise((_resolve, reject) => (refuse = reject))
		)
		const wrapper = mountRoles()
		const row = moderatorSwitch(wrapper)

		row.toggle(true)
		await flushPromises()
		row.toggle(false)
		await flushPromises()

		expect(callMock).toHaveBeenCalledOnce()
		expect(row.value()).toBe(true)

		refuse({ messages: [REFUSED] })
		await flushPromises()

		expect(row.value()).toBe(false)
	})
})
