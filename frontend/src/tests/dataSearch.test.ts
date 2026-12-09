import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { useSearch } from '@/data/useSearch'

beforeEach(() => {
	vi.useFakeTimers()
	vi.stubGlobal(
		'fetch',
		vi.fn(() => Promise.resolve(new Response(JSON.stringify({ data: [] }))))
	)
})
afterEach(() => {
	vi.useRealTimers()
	vi.unstubAllGlobals()
})

const searchedFor = () =>
	vi
		.mocked(fetch)
		.mock.calls.map(([url]) =>
			new URL(String(url), 'http://x').searchParams.get('txt')
		)

describe('useSearch', () => {
	it('sends one request once typing pauses', async () => {
		const text = ref('')
		useSearch('User', text, { debounce: 300 })
		await flushPromises()
		expect(searchedFor()).toEqual([''])

		for (const typed of ['a', 'ad', 'ada']) {
			text.value = typed
			await nextTick()
			vi.advanceTimersByTime(100)
		}
		await flushPromises()
		expect(searchedFor()).toEqual([''])

		vi.advanceTimersByTime(300)
		await nextTick()
		await flushPromises()
		expect(searchedFor()).toEqual(['', 'ada'])
	})
})
