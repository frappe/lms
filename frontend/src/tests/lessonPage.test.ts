import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { ref } from 'vue'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'
import { withSetup } from './helpers/withSetup'

const push = vi.fn()
const query = vi.hoisted(() => ({ value: {} as Record<string, unknown> }))
vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal<typeof import('vue-router')>()),
	useRoute: () => ({ query: query.value }),
	useRouter: () => ({ push, replace: push }),
}))
vi.mock('@/directives/prefetch', () => ({ prefetchQueries: vi.fn() }))
vi.mock('@/stores/settings', () => ({
	useSettings: () => ({ settings: { data: {} } }),
}))

import { useLessonNavigation } from '@/composables/lesson/useLessonNavigation'
import { useLessonProgress } from '@/composables/lesson/useLessonProgress'

const props = { courseName: 'C-1', chapterNumber: '1', lessonNumber: '2' }

describe('lesson navigation', () => {
	const open = () => {
		const beforeLeave = vi.fn()
		const nav = withSetup(() =>
			useLessonNavigation(props, {
				lessonData: ref({ prev: '1.1', next: '1.3' }),
				outlineData: ref([
					{
						lessons: [{ number: '1-1' }, { number: '1-2' }, { number: '1-3' }],
					},
				]),
				beforeLeave,
				offersBlockNav: () => false,
			})
		)
		return { nav, beforeLeave }
	}

	beforeEach(() => {
		push.mockClear()
		query.value = { studentView: '1' }
		installFrappe()
	})

	it('carries the student view flag on every hop', () => {
		const { nav, beforeLeave } = open()
		nav.goNext()
		nav.goPrev()
		nav.switchLesson('next')
		nav.goToCourse()
		expect(push).toHaveBeenCalledTimes(4)
		for (const [target] of push.mock.calls)
			expect(target.query).toEqual({ studentView: 1 })
		expect(push.mock.calls[0][0].params).toMatchObject({ lessonNumber: '3' })
		expect(beforeLeave).toHaveBeenCalledTimes(3)
	})

	it('adds no flag outside student view', () => {
		query.value = {}
		open().nav.goNext()
		expect(push.mock.calls[0][0].query).toBeUndefined()
	})
})

describe('lesson progress', () => {
	let requests: MockRequest[]

	beforeEach(() => {
		;({ requests } = installFrappe(() => message(100)))
	})

	it('saves a completion once while a save is in flight', async () => {
		const progress = withSetup(() =>
			useLessonProgress(props, {
				lessonData: ref({ name: 'L-1', membership: {} }),
				user: { data: { name: 'a@b.c' } },
				reloadOutline: vi.fn(),
			})
		)
		progress.markProgress()
		progress.markProgress()
		await flushPromises()
		const saves = requests.filter((req) =>
			methodOf(req).endsWith('completion.save_progress')
		)
		expect(saves).toHaveLength(1)
		expect(progress.completedLesson.value).toBe('L-1')
	})
})
