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

interface ServerMessage {
	message?: unknown
	raise_exception?: unknown
}

function readMessage(raw: unknown): ServerMessage {
	if (typeof raw !== 'string') return { message: raw }
	try {
		const parsed = JSON.parse(raw)
		return parsed.message == null ? { message: raw } : parsed
	} catch {
		return { message: raw }
	}
}

// The permission engine's own messages name the function, the doctype and the
// user, in markup. Only a refusal the app raised in plain words is fit to show.
const isAppRefusal = ({ message, raise_exception }: ServerMessage) =>
	Boolean(raise_exception) && !/<[a-z]/i.test(String(message))

/** The user-facing messages of a failed response, read as frappe-ui's frappeRequest reads them. */
export function getErrorMessages(body: ErrorBody, status?: number): string[] {
	const denied = status === 403 || body.exc_type === 'PermissionError'
	let raw: ServerMessage[] = []
	try {
		raw = body._server_messages
			? JSON.parse(body._server_messages).map(readMessage)
			: []
	} catch {
		raw = []
	}
	if (denied) raw = raw.filter(isAppRefusal)
	if (body.message !== undefined) raw = raw.concat(readMessage(body.message))
	const messages = raw
		.map((read) => read.message)
		.filter(
			(message): message is string =>
				typeof message === 'string' && message !== '',
		)
	if (messages.length) return messages
	if (denied) return [__('You do not have permission to do this.')]
	if (body._error_message) return [body._error_message]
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
