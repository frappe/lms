/**
 * A lesson with Lumi left unfinished a short while ago opens where it was. A page loaded again
 * by mistake used to go back to the start screen, and the learner began again with every key
 * idea unticked.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const api = vi.hoisted(() => ({
	prepare: vi.fn(async () => ({ opening: null })),
	startTeaching: vi.fn(async () => 'new-session'),
	recordMoment: vi.fn(async () => null),
	dialog: vi.fn(),
}))

vi.mock('@/utils/lessonApi', () => ({ lessonApi: api }))
vi.mock('@/utils/dialogs', () => ({ createDialog: api.dialog }))
vi.mock('@/composables/useVoice', () => ({
	preferredMode: () => 'type',
	rememberMode: vi.fn(),
	useVoice: () => ({ canListen: false }),
}))
vi.mock('@/composables/useSpeech', () => ({ warmSpeech: vi.fn() }))
vi.mock('frappe-ui', () => ({
	Button: {
		props: ['label'],
		emits: ['click'],
		template: '<button @click="$emit(\'click\')"><slot name="prefix" />{{ label }}<slot /></button>',
	},
	toast: { error: vi.fn() },
}))
vi.mock('@/components/AI/FlowChat.vue', () => ({
	default: { name: 'FlowChat', props: ['session'], template: '<div class="chat">{{ session }}</div>' },
}))
vi.mock('@/components/AI/CharacterAvatar.vue', () => ({ default: { render: () => null } }))
vi.mock('@/components/AI/KeyIdeas.vue', () => ({ default: { render: () => null } }))
vi.mock('@/components/AI/ProgressTiles.vue', () => ({ default: { render: () => null } }))

import TeachStep from '@/components/AI/steps/TeachStep.vue'

const open = async (activity: Record<string, unknown>) => {
	const wrapper = mount(TeachStep, {
		props: { activity, lesson: 'lesson-1', ideas: [] },
		global: { mocks: { __: (globalThis as any).__ }, provide: { $socket: { on: vi.fn(), off: vi.fn() } } },
	})
	await flushPromises()
	return wrapper
}

beforeEach(() => Object.values(api).forEach((mock) => mock.mockClear()))

describe('a lesson with Lumi, opened again', () => {
	it('opens the conversation it was left in, and prepares no new one', async () => {
		const wrapper = await open({ evidence: { status: 'Recorded' }, resume: 'left-session' })
		expect(wrapper.find('.chat').text()).toBe('left-session')
		expect(wrapper.text()).not.toContain('Start learning with')
		expect(api.prepare).not.toHaveBeenCalled()
		expect(api.startTeaching).not.toHaveBeenCalled()
	})

	it('offers to start over, asks first, and then opens a new conversation', async () => {
		const wrapper = await open({ evidence: { status: 'Recorded' }, resume: 'left-session' })
		await wrapper.get('[data-testid="start-over"]').trigger('click')
		expect(api.startTeaching).not.toHaveBeenCalled()
		const confirm = api.dialog.mock.calls[0][0].actions[0]
		await confirm.onClick({ close: vi.fn() })
		await flushPromises()
		expect(api.startTeaching).toHaveBeenCalledWith('lesson-1')
		expect(wrapper.find('.chat').text()).toBe('new-session')
		// A conversation just begun has nothing to start over from.
		expect(wrapper.find('[data-testid="start-over"]').exists()).toBe(false)
	})

	it('shows the start screen when there is nothing to open again', async () => {
		const wrapper = await open({ evidence: null, resume: null })
		expect(wrapper.find('.chat').exists()).toBe(false)
		expect(wrapper.text()).toContain('Start learning with')
		expect(wrapper.find('[data-testid="start-over"]').exists()).toBe(false)
		expect(api.prepare).toHaveBeenCalled()
	})

	it('shows a finished lesson as finished, not its old conversation', async () => {
		const wrapper = await open({ evidence: { status: 'Graded' }, resume: 'left-session' })
		expect(wrapper.find('.chat').exists()).toBe(false)
		expect(wrapper.text()).toContain("You've finished this lesson")
	})
})
