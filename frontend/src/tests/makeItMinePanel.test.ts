/**
 * @vitest-environment jsdom
 *
 * The example's "make it mine" panel on a site with no AI provider: an admin connects one in the
 * panel and the course starts with the goal they typed. Anyone else goes straight to the server,
 * which tells them to ask an admin.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const state = vi.hoisted(() => ({
	calls: [] as { method: string; args?: Record<string, unknown> }[],
	answers: {} as Record<string, unknown>,
	toastError: vi.fn(),
}))

vi.mock('frappe-ui', () => ({
	Button: {
		props: ['label'],
		template: `<button @click="$emit('click')"><slot name="icon" />{{ label }}</button>`,
	},
	call: (method: string, args?: Record<string, unknown>) => {
		state.calls.push({ method, args })
		const answer = state.answers[method]
		return answer instanceof Error
			? Promise.reject(answer)
			: Promise.resolve(answer)
	},
	FileUploader: { template: `<div />` },
	Textarea: {
		props: ['modelValue'],
		emits: ['update:modelValue'],
		template: `<textarea :value="modelValue" @input="$emit('update:modelValue', $event.target.value)" />`,
	},
	toast: { error: state.toastError },
}))
vi.mock('vue-router', () => ({
	useRoute: () => ({ name: 'CourseDetail', params: {} }),
	useRouter: () => ({ push: vi.fn() }),
}))
vi.mock('@framework/ui/telemetry/index', () => ({
	useTelemetry: () => ({ capture: vi.fn() }),
}))
vi.mock('@/utils/composables', () => ({
	useScreenSize: () => ({ isMobile: { value: false } }),
}))
vi.mock('@/components/AI/CharacterAvatar.vue', () => ({
	default: { template: `<span />` },
}))
vi.mock('@/components/AI/AiConnect.vue', () => ({
	default: {
		name: 'AiConnect',
		props: {
			stacked: Boolean,
			embeddingOnly: Boolean,
			chatProvider: String,
		},
		emits: ['connected'],
		template: `<section data-testid="connect" />`,
	},
}))

import MakeItMinePanel from '@/components/MakeItMinePanel.vue'

const NOT_CONNECTED = {
	ready: false,
	chat_provider: null,
	embedding_needs_other_key: false,
}
const SEARCH_MISSING = {
	ready: false,
	chat_provider: 'anthropic',
	embedding_needs_other_key: true,
}
const CONNECTED = { ...NOT_CONNECTED, ready: true, chat_provider: 'gemini' }

const mountPanel = (canConnectAi: boolean) =>
	mount(MakeItMinePanel, {
		props: {
			user: 'admin@example.com',
			onExample: true,
			onBatch: false,
			canConnectAi,
		},
		global: { mocks: { __: (text: string) => text } },
	})

type Panel = ReturnType<typeof mountPanel>

const submitGoal = async (wrapper: Panel) => {
	await wrapper.find('textarea').setValue('Handle a refund request calmly')
	await wrapper.find('form').trigger('submit')
	await flushPromises()
}
const connectStep = (wrapper: Panel) =>
	wrapper.findComponent({ name: 'AiConnect' })
const methods = () => state.calls.map((made) => made.method)

beforeEach(() => {
	localStorage.clear()
	sessionStorage.clear()
	state.calls = []
	state.toastError.mockReset()
	state.answers = {
		'lms.lms.ai.api.make_example_mine': 'my-course',
		'lms.lms.ai.api.example_copy_state': { status: 'Drafting' },
	}
})

describe('make it mine without an AI provider', () => {
	it('lets an admin connect one in the panel, goal kept', async () => {
		state.answers['lms.lms.ai.api.ai_status'] = NOT_CONNECTED
		const wrapper = mountPanel(true)

		await submitGoal(wrapper)

		expect(connectStep(wrapper).exists()).toBe(true)
		expect(connectStep(wrapper).props('stacked')).toBe(true)
		expect(wrapper.find('form').exists()).toBe(false)
		expect(wrapper.text()).toContain('Handle a refund request calmly')
		expect(methods()).not.toContain('lms.lms.ai.api.make_example_mine')
		expect(state.toastError).not.toHaveBeenCalled()
	})

	it('starts the course once the key works', async () => {
		state.answers['lms.lms.ai.api.ai_status'] = NOT_CONNECTED
		const wrapper = mountPanel(true)
		await submitGoal(wrapper)

		state.answers['lms.lms.ai.api.ai_status'] = CONNECTED
		connectStep(wrapper).vm.$emit('connected')
		await flushPromises()

		expect(connectStep(wrapper).exists()).toBe(false)
		expect(state.calls).toContainEqual({
			method: 'lms.lms.ai.api.make_example_mine',
			args: { goal: 'Handle a refund request calmly', file_url: undefined },
		})
	})

	it('stays for a second key when the first brings no search', async () => {
		state.answers['lms.lms.ai.api.ai_status'] = NOT_CONNECTED
		const wrapper = mountPanel(true)
		await submitGoal(wrapper)

		state.answers['lms.lms.ai.api.ai_status'] = SEARCH_MISSING
		connectStep(wrapper).vm.$emit('connected')
		await flushPromises()

		expect(connectStep(wrapper).props('embeddingOnly')).toBe(true)
		expect(connectStep(wrapper).props('chatProvider')).toBe('anthropic')
		expect(methods()).not.toContain('lms.lms.ai.api.make_example_mine')
	})

	it('lets the goal be changed before connecting', async () => {
		state.answers['lms.lms.ai.api.ai_status'] = NOT_CONNECTED
		const wrapper = mountPanel(true)
		await submitGoal(wrapper)

		await wrapper.find('button[aria-label="Change"]').trigger('click')

		expect(connectStep(wrapper).exists()).toBe(false)
		expect(wrapper.find('textarea').element.value).toBe(
			'Handle a refund request calmly'
		)
	})

	it('does not ask a connected site twice', async () => {
		state.answers['lms.lms.ai.api.ai_status'] = CONNECTED
		const wrapper = mountPanel(true)

		await submitGoal(wrapper)

		expect(connectStep(wrapper).exists()).toBe(false)
		expect(methods()).toContain('lms.lms.ai.api.make_example_mine')
	})

	it('leaves anyone else to the server, which says to ask an admin', async () => {
		const refusal = Object.assign(new Error('refused'), {
			messages: [
				'AI is not connected yet. Ask your admin to connect an AI provider.',
			],
		})
		state.answers['lms.lms.ai.api.make_example_mine'] = refusal
		const wrapper = mountPanel(false)

		await submitGoal(wrapper)

		expect(methods()).not.toContain('lms.lms.ai.api.ai_status')
		expect(connectStep(wrapper).exists()).toBe(false)
		expect(state.toastError).toHaveBeenCalledWith(refusal.messages[0])
	})
})
