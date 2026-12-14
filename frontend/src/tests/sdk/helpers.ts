import { createApp, effectScope, nextTick } from 'vue'
import { createFrappe, FrappeVue } from '@/data/sdk'
import type { FrappeConfig, FrappeVueOptions } from '@/data/sdk'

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

/**
 * Replaces the network under frappe-js-sdk's axios instance. Requests still go
 * through the SDK's interceptors, so headers are the ones that would be sent.
 */
export function mockServer(frappe: FrappeConfig, handler: Handler) {
	const requests: MockRequest[] = []
	frappe.app.axios.defaults.adapter = async (config: any) => {
		const req: MockRequest = {
			method: String(config.method).toUpperCase(),
			url: `${config.baseURL ?? ''}${config.url}`,
			params: config.params,
			data: config.data,
			headers: config.headers.toJSON(),
			withCredentials: config.withCredentials,
			config,
		}
		requests.push(req)
		const res = (await handler(req)) ?? { data: {} }
		const status = res.status ?? 200
		const response = {
			data: res.data,
			status,
			statusText: status >= 400 ? 'Error' : 'OK',
			headers: {},
			config,
		}
		if (status >= 400) {
			throw { message: `Request failed with status ${status}`, response }
		}
		return response
	}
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
