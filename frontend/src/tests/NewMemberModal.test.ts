/**
 * Tests for NewMemberModal.vue: the single component reused for BOTH adding a
 * new member and editing an existing member's roles.
 *
 * The goal is to pin every branch: add vs edit, required-email, the role
 * allocation on add, and (most importantly) the roles on edit: a change sends
 * the member's full wanted set in one `set_member_roles`, and a no-op edit
 * should still succeed without any network calls.
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import NewMemberModal from '@/components/Modals/NewMemberModal.vue'

// frappe-ui's internal module resolution doesn't work under vitest, and we want
// to drive the Dialog's action button + observe `call`/`toast`. Hoisted so the
// mock factory and the tests share the same spies.
const { callMock, toastMock, closeMock } = vi.hoisted(() => ({
	callMock: vi.fn(),
	toastMock: { success: vi.fn(), error: vi.fn() },
	closeMock: vi.fn(),
}))

// RoleSwitches.vue pulls in members.ts -> Members.vue -> MemberForm.vue, which
// imports `@framework/ui/telemetry` and `@framework/ui/components/Onboarding`.
// Both must resolve even though nothing here renders MemberForm.vue.
vi.mock('@framework/ui/telemetry/index', () => ({}))
vi.mock('@framework/ui/components/Onboarding/index', () => ({}))

vi.mock('frappe-ui', () => ({
	call: callMock,
	toast: toastMock,
	Dialog: {
		// Mirrors Dialog. v-model:open, flat title/actions, body in default slot.
		props: ['open', 'title', 'actions'],
		setup() {
			return { closeMock }
		},
		template: `
			<div v-if="open">
				<div data-testid="title">{{ title }}</div>
				<slot />
				<button
					v-for="a in actions"
					:key="a.label"
					:data-testid="'action-' + a.label"
					@click="a.onClick({ close: closeMock })"
				>{{ a.label }}</button>
			</div>
		`,
	},
	FormControl: {
		props: ['modelValue', 'label', 'type', 'disabled', 'required'],
		emits: ['update:modelValue'],
		template: `
			<input
				:data-testid="'field-' + label"
				:type="type"
				:disabled="disabled"
				:data-required="required ? 'true' : 'false'"
				:value="modelValue"
				@input="$emit('update:modelValue', $event.target.value)"
			/>
		`,
	},
}))

vi.mock('@/components/Controls/BooleanSwitch.vue', () => ({
	default: {
		props: ['modelValue', 'label', 'size'],
		emits: ['update:modelValue'],
		template: `
			<button
				:data-testid="'role-' + label"
				:data-checked="modelValue ? 'true' : 'false'"
				@click="$emit('update:modelValue', !modelValue)"
			/>
		`,
	},
}))

vi.mock('@/utils', () => ({ cleanError: (e: unknown) => e }))

// `__` (translation) is a bare global used in the component's <script>, not just
// its template, so it needs to exist on the global scope.
vi.stubGlobal('__', (s: string) => s)

const mountModal = (props: Record<string, unknown> = {}) =>
	mount(NewMemberModal, {
		props: { modelValue: false, ...props },
		global: { mocks: { __: (s: string) => s } },
	})

// Open by transitioning modelValue false -> true so the component's
// watch(show) runs (it has no `immediate`).
const open = async (wrapper: ReturnType<typeof mountModal>) => {
	await wrapper.setProps({ modelValue: true })
	await flushPromises()
}

const clickAction = async (
	wrapper: ReturnType<typeof mountModal>,
	label: string
) => {
	await wrapper.get(`[data-testid="action-${label}"]`).trigger('click')
	await flushPromises()
}

const setRolesCalls = () =>
	callMock.mock.calls.filter((c) => c[0] === 'lms.lms.user.set_member_roles')

beforeEach(() => {
	callMock.mockReset()
	callMock.mockResolvedValue(true)
	toastMock.success.mockReset()
	toastMock.error.mockReset()
	closeMock.mockReset()
})

describe('NewMemberModal: add mode', () => {
	it('shows add title/action, visible name fields, editable required email', async () => {
		const w = mountModal()
		await open(w)
		expect(w.get('[data-testid="title"]').text()).toBe('New Member')
		expect(w.find('[data-testid="action-Create"]').exists()).toBe(true)
		expect(w.find('[data-testid="field-First Name"]').exists()).toBe(true)
		const email = w.get('[data-testid="field-Email"]')
		expect(email.attributes('disabled')).toBeUndefined()
		expect(email.attributes('data-required')).toBe('true')
	})

	it('blocks submit and toasts when email is empty (no network)', async () => {
		const w = mountModal()
		await open(w)
		await clickAction(w, 'Create')
		expect(toastMock.error).toHaveBeenCalledWith('Email is required')
		expect(callMock).not.toHaveBeenCalled()
		expect(closeMock).not.toHaveBeenCalled()
	})

	it('adds the member then sets the selected roles plus Student, emits created, closes', async () => {
		const w = mountModal()
		await open(w)
		callMock.mockResolvedValueOnce({ name: 'jane@doe.com' }) // add_member
		await w.get('[data-testid="field-Email"]').setValue('jane@doe.com')
		await w.get('[data-testid="role-Moderator"]').trigger('click')
		await clickAction(w, 'Create')

		expect(callMock).toHaveBeenCalledWith('lms.lms.user.add_member', {
			email: 'jane@doe.com',
			first_name: undefined,
			last_name: undefined,
		})
		const roleCalls = setRolesCalls()
		expect(roleCalls).toHaveLength(1)
		expect(roleCalls[0][1]).toEqual({
			member: 'jane@doe.com',
			roles: ['LMS Student', 'Moderator'],
		})
		expect(w.emitted('created')?.[0]?.[0]).toEqual({ name: 'jane@doe.com' })
		expect(closeMock).toHaveBeenCalled()
	})

	it('sets several selected roles in one call', async () => {
		const w = mountModal()
		await open(w)
		callMock.mockResolvedValueOnce({ name: 'x@y.com' })
		await w.get('[data-testid="field-Email"]').setValue('x@y.com')
		await w.get('[data-testid="role-Moderator"]').trigger('click')
		await w.get('[data-testid="role-Course Creator"]').trigger('click')
		await clickAction(w, 'Create')
		expect(setRolesCalls()).toHaveLength(1)
		expect(setRolesCalls()[0][1].roles).toEqual([
			'LMS Student',
			'Course Creator',
			'Moderator',
		])
	})

	it('adds a member with no role ticked without setting roles', async () => {
		const w = mountModal()
		await open(w)
		callMock.mockResolvedValueOnce({ name: 'x@y.com' })
		await w.get('[data-testid="field-Email"]').setValue('x@y.com')
		await clickAction(w, 'Create')
		expect(setRolesCalls()).toHaveLength(0)
		expect(closeMock).toHaveBeenCalled()
	})

	it('pre-applies defaultRoles when opened', async () => {
		const w = mountModal({ defaultRoles: ['lms_student'] })
		await open(w)
		expect(
			w.get('[data-testid="role-Student"]').attributes('data-checked')
		).toBe('true')
		expect(
			w.get('[data-testid="role-Moderator"]').attributes('data-checked')
		).toBe('false')
	})

	it('toasts when adding fails, without closing', async () => {
		const w = mountModal()
		await open(w)
		callMock.mockRejectedValueOnce({ messages: ['boom'] })
		await w.get('[data-testid="field-Email"]').setValue('a@b.com')
		await clickAction(w, 'Create')
		expect(toastMock.error).toHaveBeenCalledWith('boom')
		expect(closeMock).not.toHaveBeenCalled()
	})
})

const editMember = (roles: string[] = []) => ({
	name: 'mod@x.com',
	full_name: 'Mod X',
	roles,
})

describe('NewMemberModal: edit mode', () => {
	it('shows edit title/action, hides name fields, disables prefilled email', async () => {
		const w = mountModal({ editMember: editMember(['Moderator']) })
		await open(w)
		expect(w.get('[data-testid="title"]').text()).toBe('Edit Member')
		expect(w.find('[data-testid="action-Save"]').exists()).toBe(true)
		expect(w.find('[data-testid="field-First Name"]').exists()).toBe(false)
		const email = w.get('[data-testid="field-Email"]')
		expect(email.attributes('disabled')).toBeDefined()
		expect((email.element as HTMLInputElement).value).toBe('mod@x.com')
	})

	it('reflects the member current roles in the switches', async () => {
		const w = mountModal({
			editMember: editMember(['Moderator', 'Batch Evaluator']),
		})
		await open(w)
		expect(
			w.get('[data-testid="role-Moderator"]').attributes('data-checked')
		).toBe('true')
		expect(
			w.get('[data-testid="role-Evaluator"]').attributes('data-checked')
		).toBe('true')
		expect(
			w.get('[data-testid="role-Course Creator"]').attributes('data-checked')
		).toBe('false')
	})

	it('no-op save makes ZERO set_member_roles calls but still emits updated + closes', async () => {
		const w = mountModal({ editMember: editMember(['Moderator']) })
		await open(w)
		await clickAction(w, 'Save')
		expect(setRolesCalls()).toHaveLength(0)
		expect(w.emitted('updated')).toBeTruthy()
		expect(closeMock).toHaveBeenCalled()
	})

	it('adding a role sends the full set, kept roles included', async () => {
		const w = mountModal({ editMember: editMember(['Moderator']) })
		await open(w)
		await w.get('[data-testid="role-Course Creator"]').trigger('click')
		await clickAction(w, 'Save')
		expect(setRolesCalls()).toHaveLength(1)
		expect(setRolesCalls()[0][1]).toEqual({
			member: 'mod@x.com',
			roles: ['Course Creator', 'Moderator'],
		})
	})

	it('removing an existing role leaves it out of the set', async () => {
		const w = mountModal({ editMember: editMember(['Moderator']) })
		await open(w)
		await w.get('[data-testid="role-Moderator"]').trigger('click')
		await clickAction(w, 'Save')
		expect(setRolesCalls()).toHaveLength(1)
		expect(setRolesCalls()[0][1]).toEqual({ member: 'mod@x.com', roles: [] })
	})

	it('toggling a role on then off (back to initial) makes no call for it', async () => {
		const w = mountModal({ editMember: editMember(['Moderator']) })
		await open(w)
		const ev = w.get('[data-testid="role-Evaluator"]')
		await ev.trigger('click') // on
		await ev.trigger('click') // off again -> back to initial (false)
		await clickAction(w, 'Save')
		expect(setRolesCalls()).toHaveLength(0)
	})

	it('applies several changes in one call', async () => {
		const w = mountModal({ editMember: editMember(['Moderator']) })
		await open(w)
		await w.get('[data-testid="role-Moderator"]').trigger('click') // remove
		await w.get('[data-testid="role-Course Creator"]').trigger('click') // add
		await clickAction(w, 'Save')
		expect(setRolesCalls()).toHaveLength(1)
		expect(setRolesCalls()[0][1].roles).toEqual(['Course Creator'])
	})

	it('reloads roles when reopened for a different member', async () => {
		const w = mountModal({ editMember: editMember(['Moderator']) })
		await open(w)
		await w.setProps({ modelValue: false })
		await w.setProps({ editMember: editMember(['Batch Evaluator']) })
		await open(w)
		expect(
			w.get('[data-testid="role-Moderator"]').attributes('data-checked')
		).toBe('false')
		expect(
			w.get('[data-testid="role-Evaluator"]').attributes('data-checked')
		).toBe('true')
	})

	it('toasts on set_member_roles failure without closing', async () => {
		const w = mountModal({ editMember: editMember(['Moderator']) })
		await open(w)
		callMock.mockRejectedValueOnce({ messages: ['nope'] })
		await w.get('[data-testid="role-Course Creator"]').trigger('click')
		await clickAction(w, 'Save')
		expect(toastMock.error).toHaveBeenCalledWith('nope')
		expect(closeMock).not.toHaveBeenCalled()
	})

	it('treats LMS Student like any other role when editing', async () => {
		const w = mountModal({
			editMember: editMember(['LMS Student', 'Moderator']),
		})
		await open(w)
		expect(
			w.get('[data-testid="role-Student"]').attributes('data-checked')
		).toBe('true')
		await w.get('[data-testid="role-Student"]').trigger('click') // remove
		await clickAction(w, 'Save')
		expect(setRolesCalls()).toHaveLength(1)
		expect(setRolesCalls()[0][1]).toEqual({
			member: 'mod@x.com',
			roles: ['Moderator'],
		})
	})
})

describe('NewMemberModal: adversarial / state isolation', () => {
	it('switching from edit back to add resets to a blank add form', async () => {
		const w = mountModal({ editMember: editMember(['Moderator']) })
		await open(w)
		expect(w.get('[data-testid="title"]').text()).toBe('Edit Member')

		await w.setProps({ modelValue: false })
		await w.setProps({ editMember: null })
		await open(w)

		expect(w.get('[data-testid="title"]').text()).toBe('New Member')
		expect(w.find('[data-testid="field-First Name"]').exists()).toBe(true)
		expect(
			w.get('[data-testid="role-Moderator"]').attributes('data-checked')
		).toBe('false')
		const email = w.get('[data-testid="field-Email"]')
		expect((email.element as HTMLInputElement).value).toBe('')
		expect(email.attributes('disabled')).toBeUndefined()
	})

	it('blocks a whitespace-only email in add mode', async () => {
		const w = mountModal()
		await open(w)
		await w.get('[data-testid="field-Email"]').setValue('   ')
		await clickAction(w, 'Create')
		expect(toastMock.error).toHaveBeenCalledWith('Email is required')
		expect(callMock).not.toHaveBeenCalled()
	})

	it('does not double-submit role changes when Save is clicked twice', async () => {
		const w = mountModal({ editMember: editMember(['Moderator']) })
		await open(w)
		await w.get('[data-testid="role-Course Creator"]').trigger('click')
		// fire both clicks synchronously so the 2nd lands while the 1st is
		// still in-flight (submitting === true)
		const btn = w.get('[data-testid="action-Save"]')
		btn.trigger('click')
		btn.trigger('click')
		await flushPromises()
		expect(setRolesCalls()).toHaveLength(1)
	})
})
