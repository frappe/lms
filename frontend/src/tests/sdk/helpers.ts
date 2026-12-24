import { createApp, effectScope, nextTick } from 'vue'
import { createFrappe, FrappeVue } from '@/data/sdk'
import type { FrappeConfig, FrappeVueOptions } from '@/data/sdk'
import type { Network } from '@/data/sdk/transport'

export interface MockRequest {
	method: string
	url: string
	params?: any
	data?: any
	headers: Record<string, any>
	withCredentials?: boolean
	config: any
}

export interface MockResponse {
	status?: number
	data?: any
}

export type Handler = (
	req: MockRequest,
) => MockResponse | Promise<MockResponse> | undefined

type Respond = (req: MockRequest) => Promise<MockResponse>

// The query as the old request config held it. Method calls read it as a
// URLSearchParams (also by key, as the db reads did); resource reads and DELETE
// as a plain object with whole numbers as numbers.
function readParams(method: string, path: string, search: string) {
	const query = new URLSearchParams(search)
	if (method === 'GET' && path.includes('/api/method/')) {
		for (const [key, value] of query)
			Object.defineProperty(query, key, { value })
		return query
	}
	if (!search) return undefined
	const params: Record<string, any> = {}
	for (const [key, value] of query)
		params[key] = /^\d+$/.test(value) ? Number(value) : value
	return params
}

function toMockRequest(
	method: string,
	fullURL: string,
	headers: Record<string, string>,
	data: unknown,
	withCredentials: boolean,
	config: any = {},
): MockRequest {
	// The v2 reads put the query in the URL itself.
	const [url, search = ''] = fullURL.includes('/api/v2/')
		? [fullURL]
		: fullURL.split('?')
	return {
		method: method.toUpperCase(),
		url: url!,
		params: readParams(method.toUpperCase(), url!, search),
		data,
		headers,
		withCredentials,
		config,
	}
}

function toFetchResponse(res: MockResponse) {
	return new Response(JSON.stringify(res.data ?? {}), {
		status: res.status ?? 200,
		statusText: (res.status ?? 200) >= 400 ? 'Error' : 'OK',
	})
}

class FakeXHR {
	constructor(private respond: Respond) {}
	upload: { onprogress: ((event: any) => void) | null } = { onprogress: null }
	onload: (() => void) | null = null
	onerror: (() => void) | null = null
	onabort: (() => void) | null = null
	withCredentials = false
	status = 0
	statusText = ''
	responseText = ''
	private method = ''
	private url = ''
	private headers: Record<string, string> = {}
	private aborted = false

	open(method: string, url: string) {
		this.method = method
		this.url = url
	}
	setRequestHeader(name: string, value: string) {
		this.headers[name] = value
	}
	abort() {
		this.aborted = true
		this.onabort?.()
	}
	async send(body: unknown) {
		const req = toMockRequest(
			this.method,
			this.url,
			this.headers,
			body,
			this.withCredentials,
			{
				onUploadProgress: (event: { loaded: number; total: number }) =>
					this.upload.onprogress?.({ ...event, lengthComputable: true }),
			},
		)
		const res = await this.respond(req)
		if (this.aborted) return
		this.status = res.status ?? 200
		this.statusText = this.status >= 400 ? 'Error' : 'OK'
		this.responseText = JSON.stringify(res.data ?? {})
		this.onload?.()
	}
}

/**
 * A network for one transport: fetch, and XMLHttpRequest for uploads. Requests
 * still pass through the real transport, so headers are the ones that would be sent.
 */
export function fakeNetwork(handler: Handler) {
	const requests: MockRequest[] = []
	const respond: Respond = async (req) => {
		requests.push(req)
		return (await handler(req)) ?? { data: {} }
	}
	const network: Network = {
		createXhr: () => new FakeXHR(respond) as unknown as XMLHttpRequest,
		fetch: async (url, init = {}) => {
			const req = toMockRequest(
				init.method ?? 'GET',
				String(url),
				init.headers as Record<string, string>,
				init.body,
				init.credentials === 'include',
			)
			const aborted = new Promise<never>((_, reject) => {
				const abort = () =>
					reject(new DOMException('The operation was aborted.', 'AbortError'))
				if (init.signal?.aborted) abort()
				init.signal?.addEventListener('abort', abort)
			})
			return toFetchResponse(await Promise.race([respond(req), aborted]))
		},
	}
	return { requests, network }
}

/** Replaces the network under one Frappe config's transport. */
export function mockServer(frappe: FrappeConfig, handler: Handler) {
	const { requests, network } = fakeNetwork(handler)
	frappe.transport.network = network
	return requests
}

export function setup<T>(
	fn: () => T,
	handler: Handler = () => undefined,
	options: FrappeVueOptions = {},
) {
	const frappe = createFrappe({ enableSocket: false, ...options })
	const requests = mockServer(frappe, handler)
	return { ...setupWith(frappe, fn), requests }
}

export function setupWith<T>(frappe: FrappeConfig, fn: () => T) {
	const app = createApp({ render: () => null })
	app.use(FrappeVue, frappe)
	const scope = effectScope()
	const result = app.runWithContext(() => scope.run(fn)) as T
	return { result, frappe, app, scope, stop: () => scope.stop() }
}

export async function flush(times = 5) {
	for (let i = 0; i < times; i++) {
		await new Promise((resolve) => setTimeout(resolve, 0))
		await nextTick()
	}
}

export async function waitFor(check: () => boolean, timeout = 1000) {
	const start = Date.now()
	while (!check()) {
		if (Date.now() - start > timeout) throw new Error('waitFor timed out')
		await flush(1)
	}
}
