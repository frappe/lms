import { afterEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import {
	useFrappeDeleteCall,
	useFrappeFileUpload,
	useFrappeGetCall,
	useFrappePostCall,
	useFrappePrefetchCall,
	useFrappePutCall,
	useSearch,
} from '@/data/sdk'
import { shouldPost } from '@/data/sdk/composables/call'
import { flush, setup, setupWith, waitFor } from './helpers'

const URL = 'https://site.test'
const tokenParams = {
	useToken: true,
	token: () => 'abc',
	type: 'Bearer' as const,
}

describe('useFrappeGetCall', () => {
	it('GETs the method with params and caches the body', async () => {
		const { result, requests } = setup(
			() =>
				useFrappeGetCall<{ message: string }>('lms.api.get_course', {
					course: 'c-1',
					fields: ['title'],
				}),
			() => ({ data: { message: 'ok' } }),
			{ url: URL, tokenParams },
		)
		await waitFor(() => result.data.value !== undefined)
		expect(result.data.value).toEqual({ message: 'ok' })
		expect(requests[0]!.method).toBe('GET')
		expect(requests[0]!.url).toBe(`${URL}/api/method/lms.api.get_course`)
		expect(requests[0]!.params.get('course')).toBe('c-1')
		expect(requests[0]!.params.get('fields')).toBe('["title"]')
		expect(requests[0]!.headers.Authorization).toBe('Bearer abc')
	})

	it('POSTs when the type is POST', async () => {
		const { result, requests } = setup(
			() =>
				useFrappeGetCall('lms.api.search', { q: 'x' }, undefined, {}, 'POST'),
			() => ({ data: { message: [] } }),
			{ url: URL },
		)
		await waitFor(() => result.data.value !== undefined)
		expect(requests[0]!.method).toBe('POST')
		expect(JSON.parse(requests[0]!.data)).toEqual({ q: 'x' })
	})

	it('refetches when reactive params change', async () => {
		const page = ref(1)
		const { result, requests } = setup(
			() => useFrappeGetCall('lms.api.list', () => ({ page: page.value })),
			(req) => ({ data: { message: Number(req.params.get('page')) } }),
		)
		await waitFor(() => result.data.value?.message === 1)
		page.value = 2
		await waitFor(() => result.data.value?.message === 2)
		expect(requests).toHaveLength(2)
	})

	it('skips for a null method or null swrKey', async () => {
		const method = ref<string | null>(null)
		const { result, requests } = setup(
			() => ({
				byMethod: useFrappeGetCall(method),
				byKey: useFrappeGetCall('ping', undefined, null),
			}),
			() => ({ data: { message: 'pong' } }),
		)
		await flush()
		expect(requests).toHaveLength(0)
		expect(result.byMethod.isLoading.value).toBe(false)
		method.value = 'ping'
		await waitFor(() => result.byMethod.data.value !== undefined)
		expect(requests).toHaveLength(1)
	})

	it('uses a custom swrKey for caching', async () => {
		const { result, frappe } = setup(
			() => useFrappeGetCall('ping', undefined, 'my-key'),
			() => ({ data: { message: 'pong' } }),
		)
		await waitFor(() => result.data.value !== undefined)
		await frappe.mutate('my-key', { message: 'patched' }, { revalidate: false })
		expect(result.data.value).toEqual({ message: 'patched' })
	})

	it('prefetches into the same cache entry', async () => {
		const {
			result: prefetch,
			requests,
			frappe,
		} = setup(
			() => useFrappePrefetchCall('ping', { a: 1 }),
			() => ({ data: { message: 'pong' } }),
		)
		prefetch()
		await flush()
		const { result } = setupWith(frappe, () =>
			useFrappeGetCall('ping', { a: 1 }),
		)
		expect(result.data.value).toEqual({ message: 'pong' })
		await flush()
		expect(requests).toHaveLength(1)
	})
})

describe('post, put and delete calls', () => {
	it('tracks result, loading, completion and reset', async () => {
		const { result, requests } = setup(
			() => useFrappePostCall<{ message: string }>('frappe.client.set_value'),
			(req) => ({ data: { message: JSON.parse(req.data).value } }),
			{ url: URL, tokenParams },
		)
		const promise = result.call({ value: 'v' })
		expect(result.loading.value).toBe(true)
		expect(await promise).toEqual({ message: 'v' })
		expect(result.result.value).toEqual({ message: 'v' })
		expect(result.isCompleted.value).toBe(true)
		expect(requests[0]!.headers.Authorization).toBe('Bearer abc')
		result.reset()
		expect(result.result.value).toBeNull()
		expect(result.isCompleted.value).toBe(false)
	})

	it('keeps the state of the latest call when an earlier one settles later', async () => {
		const resolvers: Array<() => void> = []
		const { result } = setup(
			() => useFrappePostCall('m'),
			(req) =>
				new Promise((resolve) =>
					resolvers.push(() =>
						resolve({ data: { message: JSON.parse(req.data).n } }),
					),
				),
		)
		const first = result.call({ n: 1 })
		const second = result.call({ n: 2 })
		await waitFor(() => resolvers.length === 2)
		resolvers[1]!()
		await second
		resolvers[0]!()
		await first
		expect(result.result.value).toEqual({ message: 2 })
	})

	it('uses PUT and DELETE and exposes errors', async () => {
		const { result, requests } = setup(
			() => ({
				put: useFrappePutCall('m.put'),
				del: useFrappeDeleteCall('m.del'),
			}),
			(req) =>
				req.method === 'PUT'
					? { data: { message: 'put' } }
					: {
							status: 417,
							data: { exc_type: 'ValidationError', _server_messages: '[]' },
						},
		)
		await result.put.call({})
		await expect(result.del.call({ name: 'x' })).rejects.toMatchObject({
			httpStatus: 417,
			exception: 'ValidationError',
		})
		expect(result.del.error.value?.httpStatus).toBe(417)
		expect(requests.map((r) => r.method)).toEqual(['PUT', 'DELETE'])
		expect(requests[1]!.params).toEqual({ name: 'x' })
	})
})

describe('useFrappeFileUpload', () => {
	it('uploads with the token and reports progress', async () => {
		const { result, requests } = setup(
			() => useFrappeFileUpload(),
			(req) => {
				req.config.onUploadProgress?.({ loaded: 5, total: 10 })
				return { data: { message: { name: 'F-1', file_url: '/files/a.txt' } } }
			},
			{ url: URL, tokenParams },
		)
		const file = new File(['hello'], 'a.txt', { type: 'text/plain' })
		const uploaded = result.upload(file, {
			isPrivate: true,
			doctype: 'User',
			docname: 'a',
		})
		expect(result.loading.value).toBe(true)
		const response = await uploaded
		expect(response.file_url).toBe('/files/a.txt')
		expect(result.isCompleted.value).toBe(true)
		expect(result.progress.value).toBe(100)
		const req = requests[0]!
		expect(req.url).toBe(`${URL}/api/method/upload_file`)
		expect(req.headers.Authorization).toBe('Bearer abc')
		expect(req.data).toBeInstanceOf(FormData)
		expect((req.data as FormData).get('is_private')).toBe('1')
		expect((req.data as FormData).get('doctype')).toBe('User')
	})

	it('records the halfway progress the server reports', async () => {
		let seen = 0
		const { result } = setup(
			() => useFrappeFileUpload(),
			(req) => {
				req.config.onUploadProgress?.({ loaded: 5, total: 10 })
				seen = result.progress.value
				return { data: { message: {} } }
			},
		)
		await result.upload(new File(['x'], 'x.txt'), {})
		expect(seen).toBe(50)
	})

	it('exposes upload errors', async () => {
		const { result } = setup(
			() => useFrappeFileUpload(),
			() => ({ status: 413, data: { message: 'Too large' } }),
		)
		await expect(
			result.upload(new File(['x'], 'x.txt'), {}),
		).rejects.toMatchObject({
			httpStatus: 413,
		})
		expect(result.error.value?.message).toBe('Too large')
		expect(result.loading.value).toBe(false)
	})
})

describe('useSearch', () => {
	afterEach(() => {
		vi.useRealTimers()
	})

	it('debounces the text before searching', async () => {
		vi.useFakeTimers()
		const text = ref('')
		const { result, requests } = setup(
			() => useSearch('User', text, [], 5, 300),
			(req) => ({
				data: {
					message: [
						{ value: req.params.get('txt'), label: '', description: '' },
					],
				},
			}),
		)
		await vi.advanceTimersByTimeAsync(0)
		expect(requests).toHaveLength(1)
		text.value = 'a'
		await vi.advanceTimersByTimeAsync(100)
		text.value = 'ad'
		await vi.advanceTimersByTimeAsync(100)
		expect(requests).toHaveLength(1)
		await vi.advanceTimersByTimeAsync(300)
		expect(requests).toHaveLength(2)
		const params = requests[1]!.params
		expect(requests[1]!.url).toBe('/api/method/frappe.desk.search.search_link')
		expect(params.get('txt')).toBe('ad')
		expect(params.get('doctype')).toBe('User')
		expect(params.get('page_length')).toBe('5')
		expect(params.get('filters')).toBe('[]')
		await vi.advanceTimersByTimeAsync(0)
		expect(result.data.value?.message[0]?.value).toBe('ad')
	})
})

describe('errors and same-origin requests', () => {
	afterEach(() => {
		delete (window as { csrf_token?: string }).csrf_token
	})

	it('reads server messages into a readable error, as frappeRequest does', async () => {
		const { result } = setup(
			() => useFrappePostCall('m.save'),
			() => ({
				status: 417,
				data: {
					exc_type: 'ValidationError',
					_server_messages: JSON.stringify([
						JSON.stringify({ message: 'Title is required' }),
					]),
				},
			}),
		)
		await expect(result.call({})).rejects.toMatchObject({
			message: 'Title is required',
			messages: ['Title is required'],
			exc_type: 'ValidationError',
			status: 417,
		})
	})

	it('falls back to the error message, then to a generic one', async () => {
		const bodies = [
			{ status: 417, data: { _error_message: 'Not valid' } },
			{ status: 403, data: { _error_message: 'No permission for LMS Quiz' } },
			{ status: 500, data: {} },
		]
		const { result } = setup(
			() => useFrappePostCall('m.save'),
			() => bodies.shift()!,
		)
		await expect(result.call({})).rejects.toMatchObject({
			messages: ['Not valid'],
		})
		await expect(result.call({})).rejects.toMatchObject({
			messages: ['You do not have permission to do this.'],
		})
		await expect(result.call({})).rejects.toMatchObject({
			messages: ['Internal Server Error'],
		})
	})

	it('shows a refusal the app raised, never the permission engine\'s own text', async () => {
		const refusal = (...messages: object[]) => ({
			status: 403,
			data: {
				exc_type: 'PermissionError',
				_server_messages: JSON.stringify(messages.map((m) => JSON.stringify(m))),
			},
		})
		const bodies = [
			refusal({ message: 'Only the poster can edit it.', raise_exception: 1 }),
			refusal({
				message: 'User <strong>a@b.c</strong> does not have doctype access',
			}),
			refusal({
				message: '<p>Login to access</p><div>Function <strong>m.save</strong> is not whitelisted.</div>',
				raise_exception: 1,
			}),
		]
		const { result } = setup(
			() => useFrappePostCall('m.save'),
			() => bodies.shift()!,
		)
		await expect(result.call({})).rejects.toMatchObject({
			messages: ['Only the poster can edit it.'],
		})
		for (let i = 0; i < 2; i++) {
			await expect(result.call({})).rejects.toMatchObject({
				messages: ['You do not have permission to do this.'],
			})
		}
	})

	it('sends the CSRF token and cookies on the same origin', async () => {
		window.csrf_token = 'csrf-1'
		const { result, requests } = setup(() => useFrappePostCall('m.save'))
		await result.call({})
		expect(requests[0]!.headers['X-Frappe-CSRF-Token']).toBe('csrf-1')
		expect(requests[0]!.withCredentials).toBe(true)
		expect(requests[0]!.url).toBe('/api/method/m.save')
	})
})

describe('the options form', () => {
	it('options form and positional form hit the same key', async () => {
		const { result, requests } = setup(
			() => [
				useFrappeGetCall('ping', { a: 1 }),
				useFrappeGetCall({ method: 'ping', params: { a: 1 } }),
			],
			() => ({ data: { message: 'pong' } }),
		)
		await waitFor(() => result.every((r) => r.data.value !== undefined))
		expect(requests).toHaveLength(1)
	})

	it('a dict param posts', async () => {
		const { result, requests } = setup(
			() => useFrappeGetCall({ method: 'm', params: { filters: { a: 1 } } }),
			() => ({ data: { message: 1 } }),
		)
		await waitFor(() => result.data.value !== undefined)
		expect(requests[0]!.method).toBe('POST')
	})

	it('an explicit GET with a dict param stays GET', async () => {
		const { result, requests } = setup(
			() => ({
				positional: useFrappeGetCall(
					'm',
					{ f: { a: 1 } },
					undefined,
					{},
					'GET',
				),
				options: useFrappeGetCall({
					method: 'n',
					params: { f: [1] },
					post: false,
				}),
			}),
			() => ({ data: { message: 1 } }),
		)
		await waitFor(() => result.options.data.value !== undefined)
		await waitFor(() => result.positional.data.value !== undefined)
		expect(requests.map((r) => r.method)).toEqual(['GET', 'GET'])
	})

	it('a 2,100-character GET URL posts', async () => {
		expect(shouldPost({ q: 'x'.repeat(2100) }, 'm')).toBe(true)
		expect(shouldPost({ q: 'x' }, 'm')).toBe(false)
	})

	it('a custom array key replaces the default', async () => {
		const { result, frappe } = setup(
			() => useFrappeGetCall({ method: 'ping', key: ['mine', 1] }),
			() => ({ data: { message: 'pong' } }),
		)
		await waitFor(() => result.data.value !== undefined)
		expect(frappe.cache.find([]).map((entry) => entry.key)).toEqual([
			['mine', 1],
		])
	})
})
