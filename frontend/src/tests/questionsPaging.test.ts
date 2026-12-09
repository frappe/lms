import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { useList } from '@/data'

// Questions.vue hands useList refs for start and limit, so a filter or page-size
// change refetches from the first page. This guards that frappe-ui keeps them.
beforeEach(() => {
	vi.stubGlobal(
		'fetch',
		vi.fn(() =>
			Promise.resolve(
				new Response(JSON.stringify({ data: [], has_next_page: false }))
			)
		)
	)
})
afterEach(() => vi.unstubAllGlobals())

const requested = () =>
	vi.mocked(fetch).mock.calls.map(([url]) => {
		const params = new URL(String(url), 'http://x').searchParams
		return [params.get('start'), params.get('limit')]
	})

describe('Questions paging', () => {
	it('follows the start and limit refs it was given', async () => {
		const start = ref(0)
		const limit = ref(24)
		const list = useList<{ name: string }>({
			doctype: 'LMS Question',
			start: start as unknown as number,
			limit: limit as unknown as number,
		})
		await flushPromises()

		list.next()
		await nextTick()
		await flushPromises()
		expect(start.value).toBe(24)

		start.value = 0
		limit.value = 60
		await nextTick()
		await flushPromises()
		expect(requested()).toEqual([
			['0', '24'],
			['24', '24'],
			['0', '60'],
		])
	})
})
