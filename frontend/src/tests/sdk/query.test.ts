import { describe, expect, it, vi } from 'vitest'
import { ref, type MaybeRefOrGetter } from 'vue'
import {
	frappeQuery,
	prefetch,
	useFrappeCache,
	useFrappeQuery,
} from '@/data/sdk'
import { flush, setup, setupWith, waitFor } from './helpers'

const outline = (course: MaybeRefOrGetter<string>) =>
	frappeQuery<{ message: string }>({
		key: ['course', course, 'outline'],
		method: 'lms.get_outline',
		params: { course },
	})

describe('query definitions', () => {
	it('invalidate refetches a mounted query under the prefix', async () => {
		let version = 1
		const course = ref('py')
		const { result, requests } = setup(
			() => ({
				read: useFrappeQuery(outline(course)),
				cache: useFrappeCache(),
			}),
			(req) => ({
				data: { message: `${req.params.get('course')}-${version}` },
			}),
		)
		await waitFor(() => result.read.data.value?.message === 'py-1')
		version = 2
		await result.cache.invalidate(['course', 'py'])
		expect(result.read.data.value?.message).toBe('py-2')
		await result.cache.invalidate(['course', 'js'])
		expect(requests).toHaveLength(2)
	})

	it('prefetch fills the cache so useFrappeQuery shows data without a request', async () => {
		const { requests, frappe } = setup(
			() => null,
			() => ({ data: { message: 'ready' } }),
		)
		await prefetch(outline(ref('py')))
		expect(requests).toHaveLength(1)
		const { result } = setupWith(frappe, () => useFrappeQuery(outline('py')))
		expect(result.data.value?.message).toBe('ready')
		await flush()
		expect(requests).toHaveLength(1)
	})

	it('setData, getData and remove work on keys', async () => {
		const { result } = setup(() => useFrappeCache())
		result.setData(['a', 1], 'one')
		expect(result.getData(['a', 1])).toBe('one')
		result.remove(['a'])
		expect(result.getData(['a', 1])).toBeUndefined()
	})

	it('clear also clears persisted entries', async () => {
		const persist = await import('@/data/sdk/cache/persist')
		const clearPersisted = vi.spyOn(persist, 'clearPersisted')
		const { result } = setup(() => useFrappeCache())
		result.setData(['a'], 1)
		await result.clear()
		expect(result.getData(['a'])).toBeUndefined()
		expect(clearPersisted).toHaveBeenCalled()
	})
})
