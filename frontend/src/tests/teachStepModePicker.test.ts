/**
 * The Type or Speak choice showed before every lesson, even to a learner who had chosen
 * already. Now it shows only until the first choice; after that, Start uses the saved mode.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const api = vi.hoisted(() => ({
	prepare: vi.fn(async () => ({ opening: null })),
	startTeaching: vi.fn(async () => 'new-session'),
	recordMoment: vi.fn(async () => null),
}))
const voice = vi.hoisted(() => ({
	saved: null as 'type' | 'speak' | null,
	remember: vi.fn(),
}))

vi.mock('@/utils/lessonApi', () => ({ lessonApi: api }))
vi.mock('@/utils/dialogs', () => ({ createDialog: vi.fn() }))
vi.mock('@/composables/useVoice', () => ({
	preferredMode: () => voice.saved,
	rememberMode: voice.remember,
	useVoice: () => ({ canListen: true }),
}))
vi.mock('@/composables/useSpeech', () => ({ warmSpeech: vi.fn() }))
vi.mock('frappe-ui', () => ({
	Button: {
		props: ['label'],
		emits: ['click'],
		template: '<button @click="$emit(\'click\')"><slot name="prefix" />{{ label }}<slot /></button>',
	},
	Popover: { template: '<div><slot name="target" /><slot name="body" /></div>' },
	toast: { error: vi.fn() },
}))
vi.mock('@/components/InfoTip.vue', () => ({ default: { render: () => null } }))
vi.mock('@/components/AI/FlowChat.vue', () => ({
	default: { name: 'FlowChat', props: ['session'], template: '<div class="chat">{{ session }}</div>' },
}))
vi.mock('@/components/AI/CharacterAvatar.vue', () => ({ default: { render: () => null } }))
vi.mock('@/components/AI/KeyIdeas.vue', () => ({ default: { render: () => null } }))
vi.mock('@/components/AI/ProgressTiles.vue', () => ({ default: { render: () => null } }))

import TeachStep from '@/components/AI/steps/TeachStep.vue'

const open = async () => {
	const wrapper = mount(TeachStep, {
		props: { activity: { evidence: null, resume: null }, lesson: 'lesson-1', ideas: [] },
		global: { mocks: { __: (globalThis as any).__ }, provide: { $socket: { on: vi.fn(), off: vi.fn() } } },
	})
	await flushPromises()
	return wrapper
}

const startButton = (wrapper: Awaited<ReturnType<typeof open>>) =>
	wrapper.findAll('button').find((button) => button.text().includes('Start learning with'))!

beforeEach(() => {
	voice.saved = null
	voice.remember.mockClear()
	api.startTeaching.mockClear()
})

describe('the Type or Speak choice before a lesson', () => {
	it('shows on the first lesson, and Start uses the choice', async () => {
		const wrapper = await open()
		expect(wrapper.find('[role="radiogroup"]').exists()).toBe(true)
		await wrapper.findAll('[role="radio"]')[1].trigger('click')
		await startButton(wrapper).trigger('click')
		await flushPromises()
		expect(voice.remember).toHaveBeenCalledWith('speak')
		expect(api.startTeaching).toHaveBeenCalledWith('lesson-1', 'speak')
	})

	it('is hidden once chosen, and Start uses the saved mode', async () => {
		voice.saved = 'speak'
		const wrapper = await open()
		expect(wrapper.find('[role="radiogroup"]').exists()).toBe(false)
		expect(wrapper.text()).not.toContain('How would you like to talk?')
		await startButton(wrapper).trigger('click')
		await flushPromises()
		expect(api.startTeaching).toHaveBeenCalledWith('lesson-1', 'speak')
	})
})
