import { toFrappeError } from './errors'
import { getAuthorizationHeader } from './token'
import type { FrappeError, TokenParams } from './types'

export interface TransportOptions {
	/** Site URL; empty when the app is served by the site itself. */
	url?: string
	tokenParams?: TokenParams
	headers?: Record<string, string>
}

export interface RequestOptions {
	/** Query string; null and undefined are skipped, objects are sent as JSON. */
	params?: Record<string, any>
	/** Sent as a JSON body. */
	body?: unknown
	signal?: AbortSignal
}

export interface UploadOptions {
	/** Bytes sent so far and the total. */
	onProgress?: (sent: number, total: number) => void
	signal?: AbortSignal
}

function failure(error: unknown): FrappeError {
	return {
		httpStatus: 0,
		httpStatusText: '',
		message: (error as Error)?.message ?? 'Network Error',
		exception: '',
	}
}

function parseBody(text: string): any {
	try {
		return text ? JSON.parse(text) : ''
	} catch {
		return text
	}
}

function settle(status: number, statusText: string, text: string) {
	const body = parseBody(text)
	if (status < 200 || status >= 300)
		throw toFrappeError(status, statusText, body)
	return body
}

function toQuery(params: Record<string, any> = {}): string {
	const query = new URLSearchParams()
	for (const [key, value] of Object.entries(params)) {
		if (value === null || value === undefined) continue
		query.set(
			key,
			typeof value === 'object' ? JSON.stringify(value) : String(value),
		)
	}
	const text = query.toString()
	return text ? `?${text}` : ''
}

/** What goes over the wire. Tests replace it on one transport. */
export interface Network {
	fetch: typeof fetch
	createXhr: () => XMLHttpRequest
}

/** fetch for requests, XMLHttpRequest for uploads (fetch cannot report progress). */
export function createTransport(options: TransportOptions = {}) {
	const network: Network = {
		fetch: (input, init) => fetch(input, init),
		createXhr: () => new XMLHttpRequest(),
	}
	const url = options.url ?? ''
	const credentials = options.tokenParams?.useToken ? 'same-origin' : 'include'

	async function getHeaders(): Promise<Record<string, string>> {
		const headers: Record<string, string> = { Accept: 'application/json' }
		if (!url || url === window.location.origin)
			headers['X-Frappe-Site-Name'] = window.location.hostname
		const csrfToken = window.csrf_token
		if (csrfToken && csrfToken !== '{{ csrf_token }}')
			headers['X-Frappe-CSRF-Token'] = csrfToken
		Object.assign(headers, options.headers)
		const authorization = await getAuthorizationHeader(options.tokenParams)
		if (authorization) headers.Authorization = authorization
		return headers
	}

	/** Resolves the parsed response body; rejects with a FrappeError on a non-2xx status. */
	async function request<T = any>(
		method: string,
		path: string,
		{ params, body, signal }: RequestOptions = {},
	): Promise<T> {
		const headers = await getHeaders()
		if (body !== undefined)
			headers['Content-Type'] = 'application/json; charset=utf-8'
		let response: Response
		let text: string
		try {
			response = await transport.network.fetch(
				`${url}${path}${toQuery(params)}`,
				{
					method,
					headers,
					credentials,
					signal,
					body: body === undefined ? undefined : JSON.stringify(body),
				},
			)
			text = await response.text()
		} catch (error) {
			throw failure(error)
		}
		return settle(response.status, response.statusText, text)
	}

	async function upload<T = any>(
		path: string,
		form: FormData,
		{ onProgress, signal }: UploadOptions = {},
	): Promise<T> {
		const headers = await getHeaders()
		return new Promise<T>((resolve, reject) => {
			const abortError = () =>
				failure(new DOMException('The operation was aborted.', 'AbortError'))
			if (signal?.aborted) return reject(abortError())
			const xhr = transport.network.createXhr()
			xhr.open('POST', `${url}${path}`)
			for (const [name, value] of Object.entries(headers))
				xhr.setRequestHeader(name, value)
			xhr.withCredentials = credentials === 'include'
			xhr.upload.onprogress = (event) => {
				if (event.lengthComputable) onProgress?.(event.loaded, event.total)
			}
			xhr.onload = () => {
				try {
					resolve(settle(xhr.status, xhr.statusText, xhr.responseText))
				} catch (error) {
					reject(error)
				}
			}
			xhr.onerror = () => reject(failure(new Error('Network Error')))
			xhr.onabort = () => reject(abortError())
			signal?.addEventListener('abort', () => xhr.abort(), { once: true })
			xhr.send(form)
		})
	}

	const transport = { network, request, upload }
	return transport
}

export type Transport = ReturnType<typeof createTransport>
