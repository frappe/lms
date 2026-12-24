/**
 * The Feedback entry shows only during a running trial on a Frappe Cloud v2
 * site, telemetry on or off. The dialog renders the content it is given, sends
 * stable reason keys to Frappe through the framework (Pulse gets a copy), and
 * emails Frappe support what went wrong, or links to the helpdesk when the
 * site cannot send email.
 */
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import TrialFeedbackModal from '@/components/Modals/TrialFeedbackModal.vue'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'
import { FrappeVue, type FrappeConfig } from '@/data'

const capture = vi.hoisted(() => vi.fn())
const state = vi.hoisted(() => ({
	cloud: true,
	telemetry: true,
	trial: { state: 'Active', days_left: 5 } as Record<string, unknown> | null,
}))

/** `call` is every write the modal sends, by method and body. */
const support = vi.hoisted(() => ({
	canEmail: true,
	call: vi.fn(async (..._args: unknown[]): Promise<unknown> => undefined),
}))

// The real editor is Tiptap; a textarea stands in for what it emits
vi.mock('@/components/RichTextEditor.vue', () => ({
	default: {
		props: ['placeholder'],
		emits: ['change'],
		template:
			'<textarea :placeholder="placeholder" @input="$emit(\'change\', $event.target.value)" />',
	},
}))
vi.mock('@/composables/cloudSettings', () => ({
	hasCloudSettings: () => state.cloud,
}))
vi.mock('@framework/ui/telemetry/index', () => ({
	useTelemetry: () => ({ isEnabled: state.telemetry, capture }),
}))
vi.mock('@frappe/cloud-sdk/api', () => ({
	getBilling: async () => ({ trial: state.trial }),
}))

async function canSend() {
	vi.resetModules()
	const { useCanSendTrialFeedback, useTrialCard } = await import(
		'@/composables/useTrialCard'
	)
	const result = useCanSendTrialFeedback()
	await new Promise((resolve) => setTimeout(resolve))
	return { result, useTrialCard }
}

describe('useCanSendTrialFeedback', () => {
	beforeEach(() => {
		localStorage.clear()
		state.cloud = true
		state.telemetry = true
		state.trial = { state: 'Active', days_left: 5 }
	})

	it('is true during a running trial', async () => {
		expect((await canSend()).result.value).toBe(true)
	})

	it('is false once the trial has ended', async () => {
		state.trial = { state: 'Ended' }
		const { result, useTrialCard } = await canSend()
		expect(useTrialCard().trial.value?.state).toBe('Ended')
		expect(result.value).toBe(false)
	})

	it('stays on with telemetry off', async () => {
		state.telemetry = false
		expect((await canSend()).result.value).toBe(true)
	})

	it('is false off Frappe Cloud v2', async () => {
		state.cloud = false
		expect((await canSend()).result.value).toBe(false)
	})
})

describe('TrialFeedbackModal', () => {
	const content = {
		title: 'Title',
		description: 'Description',
		reasons: [
			{ value: 'first', label: 'First reason' },
			{ value: 'second', label: 'Second reason' },
			{ value: 'broke', label: 'Broke', reportsIssue: true },
		],
		issueTitle: 'What went wrong',
		issuePlaceholder: 'Issue',
		issueHint: 'Emailed with site details',
		issueSubmitLabel: 'Send to support',
		supportLinkLabel: 'Report it',
		notePlaceholder: 'Note',
		contactLabel: 'Contact',
		contactHint: 'Hint',
		submitLabel: 'Send',
		thanksTitle: 'Thanks',
		thanksDescription: 'Read',
		thanksContactDescription: 'Reach out',
		thanksIssueDescription: 'Support will reply',
	}

	const press = async (key: string, ctrlKey = false) => {
		window.dispatchEvent(new KeyboardEvent('keydown', { key, ctrlKey }))
		await nextTick()
	}

	let requests: MockRequest[]
	let frappe: FrappeConfig
	beforeEach(() => {
		;({ requests, frappe } = installFrappe(async (req) =>
			methodOf(req) === 'lms.lms.trial_feedback.can_email_support'
				? message(support.canEmail)
				: message(await support.call(methodOf(req), JSON.parse(req.data)))
		))
	})

	async function mountModal() {
		const wrapper = mount(TrialFeedbackModal, {
			props: { content, modelValue: true },
			global: {
				// Its own SWR cache, so one test's answer is not the next one's.
				plugins: [[FrappeVue, frappe]],
				mocks: { __: (s: string) => s },
				stubs: { Dialog: { template: '<div><slot /></div>' } },
			},
			attachTo: document.body,
		})
		await flushPromises()
		return wrapper
	}

	it('renders the content it is fed', async () => {
		const wrapper = await mountModal()
		expect(requests[0].method).toBe('GET')
		expect(wrapper.text()).toContain('Title')
		expect(wrapper.text()).toContain('First reason')
		expect(wrapper.text()).toContain('Second reason')
		wrapper.unmount()
	})

	it('sends the picked reason keys to Frappe, with a copy to Pulse', async () => {
		capture.mockClear()
		support.call.mockClear()
		const wrapper = await mountModal()
		await press('2')
		await press('Enter', true)
		await flushPromises()
		const feedback = { reasons: ['second'], note: '', contact_requested: false }
		expect(support.call).toHaveBeenCalledWith(
			'frappe.integrations.frappe_providers.trial_feedback.submit_trial_feedback',
			{ ...feedback, app: 'lms' }
		)
		expect(capture).toHaveBeenCalledWith('trial_feedback', feedback)
		wrapper.unmount()
	})

	it('falls back to Pulse when the framework sender is missing', async () => {
		capture.mockClear()
		support.call.mockRejectedValueOnce(new Error('method not found'))
		const wrapper = await mountModal()
		await press('2')
		await press('Enter', true)
		await flushPromises()
		expect(capture).toHaveBeenCalledWith('trial_feedback', {
			reasons: ['second'],
			note: '',
			contact_requested: false,
		})
		expect(wrapper.text()).toContain('Thanks')
		wrapper.unmount()
	})

	it('sends nothing while the support email fails, so a retry repeats nothing', async () => {
		capture.mockClear()
		support.call.mockClear()
		support.canEmail = true
		const wrapper = await mountModal()
		await press('3')
		await press('Enter', true)
		await wrapper
			.find('textarea[placeholder="Issue"]')
			.setValue('<p>It broke</p>')
		support.call.mockRejectedValueOnce(new Error('mail down'))
		await press('Enter', true)
		await flushPromises()
		expect(capture).not.toHaveBeenCalled()
		expect(wrapper.text()).not.toContain('Thanks')
		await press('Enter', true)
		await flushPromises()
		const methods = support.call.mock.calls.map(([method]) => method)
		expect(methods).toEqual([
			'lms.lms.trial_feedback.email_support',
			'lms.lms.trial_feedback.email_support',
			'frappe.integrations.frappe_providers.trial_feedback.submit_trial_feedback',
		])
		expect(capture).toHaveBeenCalledTimes(1)
		wrapper.unmount()
	})

	it('emails support what went wrong, then sends to Pulse', async () => {
		capture.mockClear()
		support.call.mockClear()
		support.canEmail = true
		const wrapper = await mountModal()
		await press('3')
		await press('Enter', true)
		expect(wrapper.text()).toContain('What went wrong')
		await wrapper
			.find('textarea[placeholder="Issue"]')
			.setValue('<p>It broke</p>')
		await press('Enter', true)
		await flushPromises()
		expect(support.call).toHaveBeenCalledWith(
			'lms.lms.trial_feedback.email_support',
			{ issue: '<p>It broke</p>' }
		)
		expect(capture).toHaveBeenCalledWith('trial_feedback', {
			reasons: ['broke'],
			note: '',
			contact_requested: false,
		})
		expect(wrapper.text()).toContain('Support will reply')
		wrapper.unmount()
	})

	it('waits for the problem before sending when support can be emailed', async () => {
		capture.mockClear()
		support.call.mockClear()
		support.canEmail = true
		const wrapper = await mountModal()
		await press('3')
		await press('Enter', true)
		await wrapper.find('textarea[placeholder="Issue"]').setValue('<p></p>')
		await press('Enter', true)
		await flushPromises()
		expect(support.call).not.toHaveBeenCalled()
		expect(capture).not.toHaveBeenCalled()
		wrapper.unmount()
	})

	it('links to the helpdesk when the site cannot email support', async () => {
		support.canEmail = false
		const wrapper = await mountModal()
		await press('3')
		expect(wrapper.find('a[href="https://support.frappe.io"]').exists()).toBe(
			true
		)
		await press('Enter', true)
		await flushPromises()
		expect(wrapper.text()).not.toContain('What went wrong')
		expect(wrapper.text()).toContain('Thanks')
		wrapper.unmount()
	})
})
