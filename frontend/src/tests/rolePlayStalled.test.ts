import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const api = vi.hoisted(() => ({
	prepare: vi.fn(async () => ({ opening: null })),
	finishRoleplay: vi.fn(async () => null),
}))

vi.mock('@/utils/lessonApi', () => ({ lessonApi: api }))
vi.mock('@/composables/useVoice', () => ({
	preferredMode: () => 'type',
	useVoice: () => ({ canListen: false }),
}))
vi.mock('@/data', () => ({ useFrappe: () => ({ call: { get: vi.fn() } }) }))
vi.mock('@/components/AI/FlowChat.vue', () => ({
	default: { render: () => null },
}))
vi.mock('@/components/AI/CharacterAvatar.vue', () => ({
	default: { render: () => null },
}))

import RolePlayStep from '@/components/AI/steps/RolePlayStep.vue'

const open = (grading_stalled: boolean) =>
	mount(RolePlayStep, {
		props: {
			lesson: 'lesson-1',
			activity: {
				content: {},
				evidence: { status: 'Grading', grading_stalled },
			},
		},
		global: {
			mocks: { __: (globalThis as any).__ },
			provide: { $socket: { on: vi.fn(), off: vi.fn() } },
		},
	})

describe('a role-play whose grader never answered', () => {
	it('offers to send it again, which a grader still at work does not', async () => {
		expect(open(false).text()).toContain('Looking at how it went')
		expect(open(false).find('button').exists()).toBe(false)

		const wrapper = open(true)
		expect(wrapper.text()).not.toContain('Looking at how it went')
		await wrapper.get('button').trigger('click')
		await flushPromises()
		expect(api.finishRoleplay).toHaveBeenCalledWith('lesson-1')
		expect(wrapper.emitted('refresh')).toHaveLength(1)
	})
})
