import { describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, reactive, ref } from 'vue'
import {
	useFrappeCreateDoc,
	useFrappeDeleteDoc,
	useFrappeGetDoc,
	useFrappeGetDocCount,
	useFrappeGetDocList,
	useFrappePrefetchDoc,
	useFrappeUpdateDoc,
	useSWRConfig,
} from '@/data/sdk'
import { flush, mockServer, setup, setupWith, waitFor } from './helpers'
import { createFrappe, useFrappe, useFrappeGetCall } from '@/data/sdk'

const URL = 'https://site.test'
const token = { useToken: true, token: () => 'abc', type: 'Bearer' as const }

function docHandler(req: { url: string }) {
	const name = decodeURIComponent(req.url.split('/').pop() ?? '')
	return { data: { data: { name, doctype: 'User' } } }
}

describe('useFrappeGetDoc', () => {
	it('loads the document and exposes loading state', async () => {
		const { result, requests } = setup(
			() => useFrappeGetDoc('User', 'a@b.c'),
			docHandler,
			{ url: URL },
		)
		expect(result.isLoading.value).toBe(true)
		expect(result.data.value).toBeUndefined()
		await waitFor(() => result.data.value !== undefined)
		expect(result.data.value?.name).toBe('a@b.c')
		expect(result.isLoading.value).toBe(false)
		expect(result.error.value).toBeUndefined()
		expect(requests).toHaveLength(1)
		expect(requests[0]!.method).toBe('GET')
		expect(requests[0]!.url).toBe(`${URL}/api/resource/User/a%40b.c`)
	})

	it('exposes the Frappe error', async () => {
		const { result } = setup(
			() =>
				useFrappeGetDoc('User', 'missing', undefined, {
					shouldRetryOnError: false,
				}),
			() => ({
				status: 404,
				data: { exc_type: 'DoesNotExistError', message: 'Not found' },
			}),
			{ url: URL },
		)
		await waitFor(() => result.error.value !== undefined)
		expect(result.error.value?.httpStatus).toBe(404)
		expect(result.error.value?.exception).toBe('DoesNotExistError')
		expect(result.data.value).toBeUndefined()
		expect(result.isLoading.value).toBe(false)
	})

	it('refetches when a reactive name changes and drops the old data', async () => {
		const name = ref('one')
		const { result, requests } = setup(
			() => useFrappeGetDoc('User', name),
			docHandler,
			{ url: URL },
		)
		await waitFor(() => result.data.value?.name === 'one')
		name.value = 'two'
		await nextTick()
		expect(result.data.value).toBeUndefined()
		await waitFor(() => result.data.value?.name === 'two')
		expect(requests.map((r) => r.url)).toEqual([
			`${URL}/api/resource/User/one`,
			`${URL}/api/resource/User/two`,
		])
	})

	it('keeps the previous data while loading when keepPreviousData is set', async () => {
		const name = ref('one')
		const { result } = setup(
			() =>
				useFrappeGetDoc('User', name, undefined, { keepPreviousData: true }),
			docHandler,
			{ url: URL },
		)
		await waitFor(() => result.data.value?.name === 'one')
		name.value = 'two'
		await nextTick()
		expect(result.data.value?.name).toBe('one')
		await waitFor(() => result.data.value?.name === 'two')
	})

	it('skips the fetch for a null name or null swrKey', async () => {
		const name = ref<string | null>(null)
		const { result, requests } = setup(
			() => ({
				byName: useFrappeGetDoc('User', name),
				byKey: useFrappeGetDoc('User', 'x', null),
			}),
			docHandler,
			{ url: URL },
		)
		await flush()
		expect(requests).toHaveLength(0)
		expect(result.byName.isLoading.value).toBe(false)
		expect(result.byKey.isLoading.value).toBe(false)
		expect(result.byName.data.value).toBeUndefined()
		name.value = 'now'
		await waitFor(() => result.byName.data.value?.name === 'now')
		expect(requests).toHaveLength(1)
	})

	it('mutate writes local data and revalidates', async () => {
		let fullName = 'Server'
		const { result, requests } = setup(
			() => useFrappeGetDoc<{ full_name: string }>('User', 'a'),
			() => ({ data: { data: { name: 'a', full_name: fullName } } }),
			{ url: URL },
		)
		await waitFor(() => result.data.value?.full_name === 'Server')

		await result.mutate((doc) => ({ ...doc!, full_name: 'Local' }), {
			revalidate: false,
		})
		expect(result.data.value?.full_name).toBe('Local')
		expect(requests).toHaveLength(1)

		fullName = 'Server 2'
		await result.mutate()
		expect(result.data.value?.full_name).toBe('Server 2')
		expect(requests).toHaveLength(2)
	})

	it('sends the token and calls the getter on every request', async () => {
		let n = 0
		const getter = vi.fn(async () => `token-${++n}`)
		const { result, requests } = setup(
			() => useFrappeGetDoc('User', 'a'),
			docHandler,
			{
				url: URL,
				tokenParams: { useToken: true, token: getter, type: 'Bearer' },
			},
		)
		await waitFor(() => result.data.value !== undefined)
		await result.mutate()
		expect(getter).toHaveBeenCalledTimes(2)
		expect(requests.map((r) => r.headers.Authorization)).toEqual([
			'Bearer token-1',
			'Bearer token-2',
		])
		expect(requests[0]!.withCredentials).toBe(false)
	})

	it('sends cookies and no Authorization header without token auth', async () => {
		const { result, requests } = setup(
			() => useFrappeGetDoc('User', 'a'),
			docHandler,
		)
		await waitFor(() => result.data.value !== undefined)
		expect(requests[0]!.headers.Authorization).toBeUndefined()
		expect(requests[0]!.withCredentials).toBe(true)
		expect(requests[0]!.url).toBe('/api/resource/User/a')
	})

	it('supports the token type used by API keys', async () => {
		const { result, requests } = setup(
			() => useFrappeGetDoc('User', 'a'),
			docHandler,
			{
				url: URL,
				tokenParams: {
					useToken: true,
					token: () => 'key:secret',
					type: 'token',
				},
			},
		)
		await waitFor(() => result.data.value !== undefined)
		expect(requests[0]!.headers.Authorization).toBe('token key:secret')
	})

	it('dedupes composables that share a key', async () => {
		const { result, requests } = setup(
			() => [useFrappeGetDoc('User', 'a'), useFrappeGetDoc('User', 'a')],
			docHandler,
			{ url: URL },
		)
		await waitFor(() => result.every((r) => r.data.value !== undefined))
		expect(requests).toHaveLength(1)
	})

	it('revalidates when the browser comes back online', async () => {
		const { result, requests } = setup(
			() => useFrappeGetDoc('User', 'a', undefined, { dedupingInterval: 0 }),
			docHandler,
			{ url: URL },
		)
		await waitFor(() => result.data.value !== undefined)
		window.dispatchEvent(new Event('online'))
		await waitFor(() => requests.length === 2)
	})

	it('stops listening once the scope is disposed', async () => {
		const { result, requests, stop } = setup(
			() => useFrappeGetDoc('User', 'a', undefined, { dedupingInterval: 0 }),
			docHandler,
			{ url: URL },
		)
		await waitFor(() => result.data.value !== undefined)
		stop()
		window.dispatchEvent(new Event('online'))
		window.dispatchEvent(new Event('focus'))
		await flush()
		expect(requests).toHaveLength(1)
	})
})

describe('global mutate', () => {
	it('revalidates every mounted composable whose key matches', async () => {
		let version = 1
		const { result, requests } = setup(
			() => ({
				a: useFrappeGetDoc('User', 'a'),
				b: useFrappeGetDoc('User', 'b'),
				todo: useFrappeGetDoc('ToDo', 'c'),
				config: useSWRConfig(),
			}),
			(req) => ({
				data: { data: { name: req.url.split('/').pop(), version } },
			}),
			{ url: URL },
		)
		await waitFor(() => requests.length === 3 && !result.a.isLoading.value)
		await waitFor(() => result.todo.data.value !== undefined)
		version = 2
		await result.config.mutate((key) => key[0] === 'doc' && key[1] === 'User')
		expect(result.a.data.value?.version).toBe(2)
		expect(result.b.data.value?.version).toBe(2)
		expect(result.todo.data.value?.version).toBe(1)
		expect(requests).toHaveLength(5)
	})

	it('writes data for a key from outside setup', async () => {
		const { result, frappe } = setup(
			() => useFrappeGetDoc('User', 'a'),
			docHandler,
			{ url: URL },
		)
		await waitFor(() => result.data.value !== undefined)
		await frappe.mutate(
			['doc', 'User', 'a'],
			{ name: 'patched' },
			{
				revalidate: false,
			},
		)
		expect(result.data.value?.name).toBe('patched')
	})
})

describe('useFrappePrefetchDoc', () => {
	it('fills the cache so a later composable does not refetch', async () => {
		const frappe = createFrappe({ url: URL, enableSocket: false })
		const requests = mockServer(frappe, docHandler)
		const prefetch = setupWith(frappe, () => useFrappePrefetchDoc('User', 'a'))
		prefetch.result()
		await flush()
		expect(requests).toHaveLength(1)
		const { result } = setupWith(frappe, () => useFrappeGetDoc('User', 'a'))
		expect(result.data.value?.name).toBe('a')
		await flush()
		expect(requests).toHaveLength(1)
	})
})

describe('useFrappeGetDocList', () => {
	it('passes list args and refetches when they change', async () => {
		const args = reactive({
			fields: ['name', 'status'] as ('name' | 'status')[],
			filters: [['status', '=', 'Open']] as any,
			limit: 5,
		})
		const { result, requests } = setup(
			() => useFrappeGetDocList<{ name: string; status: string }>('ToDo', args),
			(req) => ({ data: { data: [{ name: req.params.filters }] } }),
			{ url: URL, tokenParams: token },
		)
		await waitFor(() => result.data.value !== undefined)
		expect(requests[0]!.url).toBe(`${URL}/api/resource/ToDo`)
		expect(requests[0]!.params).toMatchObject({
			fields: '["name","status"]',
			filters: '[["status","=","Open"]]',
			limit: 5,
		})
		args.filters[0][2] = 'Closed'
		await waitFor(() => requests.length === 2)
		expect(requests[1]!.params.filters).toBe('[["status","=","Closed"]]')
		await waitFor(
			() => result.data.value?.[0]?.name === requests[1]!.params.filters,
		)
	})

	it('skips when the doctype is null', async () => {
		const { result, requests } = setup(
			() => useFrappeGetDocList(null),
			() => ({ data: { data: [] } }),
		)
		await flush()
		expect(requests).toHaveLength(0)
		expect(result.isLoading.value).toBe(false)
	})
})

describe('useFrappeGetDocCount', () => {
	it('returns the count and keys on the filters', async () => {
		const filters = ref<any[]>([['status', '=', 'Open']])
		const { result, requests } = setup(
			() => useFrappeGetDocCount('ToDo', filters),
			(req) => ({
				data: { message: req.params.filters.includes('Open') ? 3 : 7 },
			}),
			{ url: URL },
		)
		await waitFor(() => result.data.value === 3)
		expect(requests[0]!.url).toBe(`${URL}/api/method/frappe.client.get_count`)
		filters.value = [['status', '=', 'Closed']]
		await waitFor(() => result.data.value === 7)
	})
})

describe('document mutations', () => {
	it('createDoc tracks loading, completion and returns the doc', async () => {
		let resolve!: () => void
		const gate = new Promise<void>((r) => (resolve = r))
		const { result, requests } = setup(
			() => useFrappeCreateDoc<{ description: string }>(),
			async (req) => {
				await gate
				return { data: { data: { name: 'T-1', ...JSON.parse(req.data) } } }
			},
			{ url: URL, tokenParams: token },
		)
		const promise = result.createDoc('ToDo', { description: 'x' })
		expect(result.loading.value).toBe(true)
		resolve()
		const doc = await promise
		expect(doc.name).toBe('T-1')
		expect(result.loading.value).toBe(false)
		expect(result.isCompleted.value).toBe(true)
		expect(requests[0]!.method).toBe('POST')
		expect(requests[0]!.headers.Authorization).toBe('Bearer abc')
		result.reset()
		expect(result.isCompleted.value).toBe(false)
	})

	it('updateDoc and deleteDoc expose errors', async () => {
		const { result } = setup(
			() => ({ update: useFrappeUpdateDoc(), remove: useFrappeDeleteDoc() }),
			(req) =>
				req.method === 'PUT'
					? { data: { data: { name: 'a', done: 1 } } }
					: { status: 403, data: { exc_type: 'PermissionError' } },
			{ url: URL },
		)
		const doc = await result.update.updateDoc('ToDo', 'a', { done: 1 })
		expect(doc.done).toBe(1)
		expect(result.update.isCompleted.value).toBe(true)
		await expect(result.remove.deleteDoc('ToDo', 'a')).rejects.toMatchObject({
			httpStatus: 403,
		})
		expect(result.remove.error.value?.exception).toBe('PermissionError')
		expect(result.remove.isCompleted.value).toBe(false)
		expect(result.remove.loading.value).toBe(false)
	})
})

describe('useFrappe outside a component', () => {
	it('returns the config the plugin installed', () => {
		const { frappe } = setup(() => null)
		expect(useFrappe()).toBe(frappe)
	})

	it('shares the installed cache with a component of another app', async () => {
		const { frappe } = setup(() => null)
		mockServer(frappe, () => ({ data: { message: 'served' } }))
		let read!: ReturnType<typeof useFrappeGetCall>
		const other = createApp({
			setup() {
				read = useFrappeGetCall('m.read')
				return () => null
			},
		})
		other.mount(document.createElement('div'))
		await flush()
		expect(read.data.value).toEqual({ message: 'served' })
		await frappe.mutate(
			['m.read', {}],
			{ message: 'set' },
			{ revalidate: false },
		)
		expect(read.data.value).toEqual({ message: 'set' })
		other.unmount()
	})
})

describe('the options form of the db hooks', () => {
	it('shares the positional key and takes a custom one', async () => {
		const { result, requests, frappe } = setup(
			() => ({
				positional: useFrappeGetDoc('User', 'a'),
				options: useFrappeGetDoc({ doctype: 'User', name: 'a' }),
				list: useFrappeGetDocList({ doctype: 'ToDo', key: ['todos'] }),
				count: useFrappeGetDocCount({ doctype: 'ToDo' }),
			}),
			(req) => ({ data: { data: [], message: 0 } }),
			{ url: URL },
		)
		await waitFor(() => result.count.data.value !== undefined)
		await waitFor(() => result.list.data.value !== undefined)
		expect(requests).toHaveLength(3)
		expect(frappe.cache.find([]).map((entry) => entry.key)).toEqual([
			['doc', 'User', 'a'],
			['todos'],
			['count', 'ToDo', []],
		])
	})
})
