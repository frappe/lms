import { toast } from 'frappe-ui'
import type { FrappeError } from '@/data'

/**
 * A user-facing message for whatever onError was handed.
 *
 * Validation arrives as the string itself. A resource failure carries
 * `messages`. Anything else — a network drop, a bug — has no message fit to
 * show, so `.message` is deliberately NOT read: for a failed fetch that is raw
 * browser text like "Failed to fetch".
 */
// The SDK fills `messages` with this literal when the server sent no
// _server_messages (data/sdk/errors.ts). It is untranslated English and says
// nothing useful, so it counts as "no message" and the caller's translated
// fallback wins.
const NO_SERVER_MESSAGE = 'Internal Server Error'

export const resourceErrorMessage = (
	error: unknown,
	fallback: string = __('Something went wrong. Please try again.')
): string => {
	if (typeof error === 'string') return error
	if (typeof error === 'object' && error !== null) {
		const { messages } = error as { messages?: unknown }
		if (
			Array.isArray(messages) &&
			typeof messages[0] === 'string' &&
			messages[0] !== NO_SERVER_MESSAGE
		) {
			return messages[0]
		}
	}
	return fallback
}

// A silent autosave failure skips the toast only. isDirty stays set, so the
// "Not Saved" badge still shows the edit was not saved.
export const reportAutosaveError = (
	error: FrappeError,
	silent?: boolean
): void => {
	if (!silent) toast.error(resourceErrorMessage(error, __('Error')))
	console.error(error)
}

export interface SubmitHandlers<T, E = FrappeError> {
	/** Return a user-facing message to block the submit; undefined to proceed. */
	validate?: () => string | undefined
	/** May be async — a chained submit is awaited before this call settles. */
	onSuccess?: (data: T) => void | Promise<void>
	/** Receives the validation string, or the resource's error object. */
	onError?: (error: E) => void
}

type Send<T> = () => Promise<T>

/** A failure the request itself reported: an SDK error carries `httpStatus`. */
const isRequestError = (error: unknown): boolean =>
	typeof error === 'object' && error !== null && 'httpStatus' in error

/**
 * Sends without leaking an unhandled rejection. frappe-ui's Dialog awaits an
 * action inside a try/finally with no catch, so a bare failing send would print
 * an uncaught error. A failed request is shown (by onError, or a toast) and
 * swallowed; a bug, including one thrown from onSuccess after the save landed,
 * is rethrown and never reported as a failed save. Validation runs before
 * sending and hands its message string to onError.
 */
// Only a caller passing `validate` can get a validation string, so only its
// onError has to accept one.
export function submitResource<T>(
	send: Send<T>,
	handlers?: SubmitHandlers<T> & { validate?: undefined }
): Promise<void>
export function submitResource<T>(
	send: Send<T>,
	handlers: SubmitHandlers<T, string | FrappeError>
): Promise<void>
export async function submitResource<T>(
	send: Send<T>,
	handlers: SubmitHandlers<T, never> = {}
): Promise<void> {
	// Safe per the overloads. A string reaches onError only through validate.
	const onError = handlers.onError as
		| SubmitHandlers<T, string | FrappeError>['onError']
	const invalid = handlers.validate?.()
	if (invalid) {
		onError?.(invalid)
		return
	}
	let data: T
	try {
		data = await send()
	} catch (error) {
		if (!isRequestError(error)) throw error
		if (onError) onError(error as FrappeError)
		else toast.error(resourceErrorMessage(error))
		return
	}
	// Outside the try: a bug in onSuccess is not reported as a failed save.
	await handlers.onSuccess?.(data)
}

interface FetchOptions {
	method?: string
	params?: Record<string, unknown> | null
}

/**
 * A GET sends null as the text "null", so leave unset params out, as useCall
 * does. For frappe-ui resources inside @framework/ui components.
 */
export function dropUnsetGetParams<T extends FetchOptions>(options: T): T {
	if (options.method !== 'GET' || !options.params) return options
	const params = Object.fromEntries(
		Object.entries(options.params).filter(([, value]) => value != null)
	)
	return { ...options, params }
}
