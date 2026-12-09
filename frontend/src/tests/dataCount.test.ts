import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { useCount } from '@/data/useCount'

beforeEach(() => {
	vi.stubGlobal(
		'fetch',
		vi.fn((url: string) =>
			Promise.resolve(
				new Response(JSON.stringify({ data: url.includes('filters') ? 3 : 9 }))
			)
		)
	)
})
afterEach(() => vi.unstubAllGlobals())

describe('useCount', () => {
	it('refetches when the filters change', async () => {
		const filters = ref<Record<string, unknown>>({})
		const count = useCount('LMS Question', filters)
		await flushPromises()
		expect(count.data).toBe(9)
		expect(String(vi.mocked(fetch).mock.calls[0][0])).toContain(
			'/api/v2/doctype/LMS%20Question/count'
		)

		filters.value = { type: 'Choices' }
		await nextTick()
		await flushPromises()
		expect(count.data).toBe(3)
		const url = decodeURIComponent(String(vi.mocked(fetch).mock.calls[1][0]))
		expect(url).toContain('filters={"type":"Choices"}')
	})
})
