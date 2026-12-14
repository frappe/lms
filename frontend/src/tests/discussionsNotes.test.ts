import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { FrappeVue } from '@/data'
import type { FrappeConfig } from '@/data'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'

const { stub } = vi.hoisted(() => ({ stub: { template: '<div />' } }))
vi.mock('@/components/RichTextEditor.vue', () => ({ default: stub }))
vi.mock('@/components/DiscussionReplies.vue', () => ({
	default: {
		props: ['topic'],
		template: '<div data-replies>{{ topic.name }}</div>',
	},
}))
vi.mock('@/components/UserAvatar.vue', () => ({ default: stub }))

// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import Discussions from '@/components/Discussions.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import DiscussionModal from '@/components/Modals/DiscussionModal.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import Notes from '@/components/Notes/Notes.vue'

const THREADS = 'lms.lms.discussions.threads'
const SAVE_NOTE = 'lms.lms.doctype.lms_lesson_note.lms_lesson_note.save_note'

let requests: MockRequest[]
let frappe: FrappeConfig
let topics: { name: string; title: string }[]

beforeEach(() => {
	topics = [{ name: 'T-1', title: 'First' }]
	;({ requests, frappe } = installFrappe((req) => {
		if (methodOf(req) === `${THREADS}.get_topics`) return message(topics)
		if (methodOf(req) === `${THREADS}.create_topic`) return message('T-2')
		return message({ name: 'NOTE-1' })
	}))
})

const called = () => requests.map((req) => [req.method, methodOf(req)])

const mountDiscussions = () =>
	mount(Discussions, {
		props: { title: 'Questions', doctype: 'Course Lesson', docname: 'L-1' },
		global: {
			plugins: [[FrappeVue, frappe]],
			provide: { $user: { data: { name: 'learner' } } },
		},
	})

describe('discussions', () => {
	it('list the topics, and open a new one once it is listed', async () => {
		const wrapper = mountDiscussions()
		await flushPromises()
		expect(called()).toEqual([['GET', `${THREADS}.get_topics`]])
		expect(wrapper.text()).toContain('First')

		topics = [...topics, { name: 'T-2', title: 'Second' }]
		wrapper.findComponent(DiscussionModal).vm.$emit('created', 'T-2')
		await flushPromises()
		expect(wrapper.find('[data-replies]').text()).toBe('T-2')
	})

	it('post a new topic and say which one', async () => {
		const close = vi.fn()
		const wrapper = mount(DiscussionModal, {
			props: { title: 'Questions', doctype: 'Course Lesson', docname: 'L-1' },
			global: { stubs: { Dialog: true } },
		})
		Object.assign((wrapper.vm as any).topic, {
			title: 'Why?',
			reply: 'Because',
		})
		await (wrapper.vm as any).submitTopic(close)
		expect(called()).toEqual([['POST', `${THREADS}.create_topic`]])
		expect(wrapper.emitted('created')).toEqual([['T-2']])
		expect(close).toHaveBeenCalled()
	})
})

describe('notes', () => {
	it('create the note once, then update that one', async () => {
		const wrapper = mount(Notes, {
			props: { lesson: 'L-1', notes: { data: [], reload: () => {} } },
		})
		const vm = wrapper.vm as any
		vm.updateNoteText('<p>first</p>')
		vm.saveUnsaved()
		await flushPromises()
		vm.updateNoteText('<p>second</p>')
		vm.saveUnsaved()
		await flushPromises()
		expect(called()).toEqual([
			['POST', SAVE_NOTE],
			['POST', SAVE_NOTE],
		])
		expect(requests.map((req) => JSON.parse(req.data))).toEqual([
			{ lesson: 'L-1', note: '<p>first</p>', color: 'Yellow' },
			{ lesson: 'L-1', name: 'NOTE-1', note: '<p>second</p>' },
		])
		expect(wrapper.emitted('updateNotes')).toHaveLength(2)
	})
})
