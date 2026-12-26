import { afterEach, describe, expect, it, vi } from 'vitest'
import { createTransport } from '@/data/sdk/transport'
import type { Handler } from './helpers'
import { fakeNetwork } from './helpers'

// A transport on a fake network, and the requests it sent.
function serve(handler: Handler = () => undefined, tokenParams?: unknown) {
	const transport = createTransport({ tokenParams: tokenParams as any })
	const { requests, network } = fakeNetwork(handler)
	transport.network = network
	return { transport, requests }
}

const tokenParams = {
	useToken: true,
	type: 'Bearer' as const,
	token: async () => 'abc',
}

afterEach(() => {
	delete (window as { csrf_token?: string }).csrf_token
})

describe('credentials', () => {
	it('sends the token header and no cookies in token mode', async () => {
		const { transport, requests } = serve(undefined, tokenParams)
		await transport.request('GET', '/api/method/m')
		expect(requests[0]!.headers.Authorization).toBe('Bearer abc')
		expect(requests[0]!.withCredentials).toBe(false)
	})

	it('sends cookies and no token header in cookie mode', async () => {
		const { transport, requests } = serve()
		await transport.request('GET', '/api/method/m')
		expect(requests[0]!.headers.Authorization).toBeUndefined()
		expect(requests[0]!.withCredentials).toBe(true)
	})
})

describe('request encoding', () => {
	it('sends the CSRF header and a JSON body on a write', async () => {
		window.csrf_token = 'csrf-1'
		const { transport, requests } = serve()
		await transport.request('POST', '/api/method/m', { body: { a: 1 } })
		const req = requests[0]!
		expect(req.headers['X-Frappe-CSRF-Token']).toBe('csrf-1')
		expect(req.headers['Content-Type']).toBe('application/json; charset=utf-8')
		expect(JSON.parse(req.data)).toEqual({ a: 1 })
	})

	it('puts params in the query, JSON for objects, skipping null', async () => {
		const { transport, requests } = serve()
		await transport.request('GET', '/api/method/m', {
			params: { a: 1, b: { c: 2 }, d: null, e: undefined },
		})
		const { params } = requests[0]!
		expect(params.get('a')).toBe('1')
		expect(params.get('b')).toBe('{"c":2}')
		expect(params.get('d')).toBeNull()
		expect(params.get('e')).toBeNull()
		expect(requests[0]!.data).toBeUndefined()
	})
})

describe('errors', () => {
	const failWith = (status: number, data: object) =>
		serve(() => ({ status, data }))
			.transport.request('POST', '/api/method/m')
			.catch((error) => error)

	it('reads the server message of a 403', async () => {
		expect(
			await failWith(403, {
				_server_messages: JSON.stringify([
					JSON.stringify({ message: 'Not permitted', raise_exception: 1 }),
				]),
			}),
		).toMatchObject({
			httpStatus: 403,
			status: 403,
			messages: ['Not permitted'],
		})
	})

	it('reads a 417 validation error', async () => {
		const error = await failWith(417, {
			exc_type: 'ValidationError',
			_server_messages: JSON.stringify([JSON.stringify({ message: 'Bad' })]),
		})
		expect(error).toMatchObject({
			httpStatus: 417,
			exception: 'ValidationError',
			message: 'Bad',
			messages: ['Bad'],
		})
	})

	it('rejects a network failure with status 0', async () => {
		const { transport } = serve()
		transport.network.fetch = vi
			.fn()
			.mockRejectedValue(new TypeError('Failed to fetch'))
		await expect(transport.request('GET', '/x')).rejects.toMatchObject({
			httpStatus: 0,
			message: 'Failed to fetch',
			exception: '',
		})
	})

	it('aborts through the signal', async () => {
		const { transport } = serve(() => new Promise(() => {}))
		const controller = new AbortController()
		const pending = transport.request('GET', '/x', {
			signal: controller.signal,
		})
		controller.abort()
		await expect(pending).rejects.toMatchObject({ httpStatus: 0 })
	})
})

describe('upload', () => {
	const form = () => {
		const data = new FormData()
		data.append('file', new File(['hello'], 'a.txt'))
		return data
	}

	it('reports bytes sent up to the total, and sends token and CSRF', async () => {
		window.csrf_token = 'csrf-1'
		const { transport, requests } = serve((req) => {
			req.config.onUploadProgress({ loaded: 5, total: 10 })
			req.config.onUploadProgress({ loaded: 10, total: 10 })
			return { data: { message: 'ok' } }
		}, tokenParams)
		const onProgress = vi.fn()
		const body = await transport.upload('/api/method/upload_file', form(), {
			onProgress,
		})
		expect(body).toEqual({ message: 'ok' })
		expect(onProgress.mock.calls).toEqual([
			[5, 10],
			[10, 10],
		])
		expect(requests[0]!.headers.Authorization).toBe('Bearer abc')
		expect(requests[0]!.headers['X-Frappe-CSRF-Token']).toBe('csrf-1')
		expect(requests[0]!.headers['Content-Type']).toBeUndefined()
	})

	it('rejects with the error shape on a failed upload', async () => {
		const { transport } = serve(() => ({
			status: 417,
			data: { exc_type: 'ValidationError' },
		}))
		await expect(transport.upload('/x', form())).rejects.toMatchObject({
			httpStatus: 417,
			status: 417,
		})
	})

	it('aborts through the signal', async () => {
		const { transport } = serve(() => new Promise(() => {}))
		const controller = new AbortController()
		const pending = transport.upload('/x', form(), {
			signal: controller.signal,
		})
		await new Promise((resolve) => setTimeout(resolve, 0))
		controller.abort()
		await expect(pending).rejects.toMatchObject({ httpStatus: 0 })
	})
})
