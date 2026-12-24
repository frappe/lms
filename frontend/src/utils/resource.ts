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
