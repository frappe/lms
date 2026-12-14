import type { FrappeApp } from 'frappe-js-sdk'

interface ErrorBody {
	message?: unknown
	exc?: string
	exc_type?: string
	_server_messages?: string
	_error_message?: string
	messages?: string[]
	status?: number
}

function readMessage(raw: unknown): unknown {
	if (typeof raw !== 'string') return raw
	try {
		return JSON.parse(raw).message ?? raw
	} catch {
		return raw
	}
}

/** The user-facing messages of a failed response, read as frappe-ui's frappeRequest reads them. */
export function getErrorMessages(body: ErrorBody): string[] {
	let raw: unknown[] = []
	try {
		raw = body._server_messages ? JSON.parse(body._server_messages) : []
	} catch {
		raw = []
	}
	if (body.message !== undefined) raw = raw.concat(body.message)
	const messages = raw
		.map(readMessage)
		.filter(
			(message): message is string =>
				typeof message === 'string' && message !== '',
		)
	if (messages.length) return messages
	return [body._error_message || 'Internal Server Error']
}

/**
 * Adds `messages` and `status` to a failed response and makes `message` the
 * first readable message, so the thrown FrappeError reads like frappe-ui's.
 */
export function applyReadableErrors(axios: FrappeApp['axios']) {
	axios.interceptors.response.use(undefined, (error) => {
		const response = error?.response
		if (response) {
			const body: ErrorBody =
				typeof response.data === 'object' && response.data !== null
					? response.data
					: {}
			const messages = getErrorMessages(body)
			response.data = {
				...body,
				messages,
				message: messages[0],
				status: response.status,
			}
		}
		return Promise.reject(error)
	})
}
