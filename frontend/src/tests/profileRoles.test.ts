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
	createResource: () => ({ reload: vi.fn() }),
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

const moderatorSwitch = (wrapper: ReturnType<typeof mountRoles>) =>
	wrapper
		.findAllComponents({ name: 'BooleanSwitch' })
		.find((row) => row.props('label') === 'Moderator')!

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

		row.vm.$emit('update:modelValue', true)
		await flushPromises()

		expect(callMock).toHaveBeenCalledWith('lms.lms.api.save_role', {
			user: 'member@example.com',
			role: 'Moderator',
			value: true,
		})
		expect(row.props('modelValue')).toBe(true)
		expect(toastSuccess).toHaveBeenCalledOnce()
	})

	it('puts the switch back when the server refuses the save', async () => {
		callMock.mockRejectedValue({ messages: [REFUSED] })
		const wrapper = mountRoles()
		const row = moderatorSwitch(wrapper)

		row.vm.$emit('update:modelValue', true)
		await flushPromises()

		expect(row.props('modelValue')).toBe(false)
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

		row.vm.$emit('update:modelValue', true)
		await flushPromises()
		row.vm.$emit('update:modelValue', false)
		await flushPromises()

		expect(callMock).toHaveBeenCalledOnce()
		expect(row.props('modelValue')).toBe(true)

		refuse({ messages: [REFUSED] })
		await flushPromises()

		expect(row.props('modelValue')).toBe(false)
	})
})
