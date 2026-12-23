import type { FrappeError } from './types'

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
export function getErrorMessages(body: ErrorBody, status?: number): string[] {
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
	if (body._error_message) return [body._error_message]
	// A bare PermissionError carries no message, which the server reports as a crash.
	if (status === 403) return [__('You do not have permission to do this.')]
	return ['Internal Server Error']
}

/**
 * The rejection for a non-2xx response: the body, plus `httpStatus` and
 * `exception`, and `messages` with `message` as the first readable one.
 */
export function toFrappeError(
	status: number,
	statusText: string,
	data: unknown,
): FrappeError {
	const body: ErrorBody = typeof data === 'object' && data !== null ? data : {}
	const messages = getErrorMessages(body, status)
	return {
		...body,
		messages,
		message: messages[0]!,
		status,
		httpStatus: status,
		httpStatusText: statusText,
		exception: (body as any).exception ?? body.exc_type ?? '',
	}
}
