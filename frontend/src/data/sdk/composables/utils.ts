import { ref, type Ref } from 'vue'
import type { GetDocListArgs } from 'frappe-js-sdk/lib/db/types'
import type { FrappeError } from '../types'

/** The user the `user_id` cookie names, or null for a guest. */
export function readUserCookie(): string | null {
	if (typeof document === 'undefined') return null
	const cookie = document.cookie
		.split(';')
		.find((c) => c.trim().startsWith('user_id='))
	const user = cookie ? decodeURIComponent(cookie.split('=')[1] ?? '') : ''
	return user && user !== 'Guest' ? user : null
}

export const getRequestURL = (
	doctype: string,
	url: string,
	docname?: string | null,
): string => {
	const base = `${url}/api/resource/${doctype}`
	return docname ? `${base}/${docname}` : base
}

/** Same query string the React SDK builds, used as the cache key for list calls. */
export const getDocListQueryString = (args?: GetDocListArgs): string => {
	let queryString = ''
	if (args?.fields) queryString += `fields=${JSON.stringify(args.fields)}&`
	if (args?.filters) queryString += `filters=${JSON.stringify(args.filters)}&`
	if (args?.orFilters) {
		queryString += `or_filters=${JSON.stringify(args.orFilters)}&`
	}
	if (args?.limit_start) {
		queryString += `limit_start=${JSON.stringify(args.limit_start)}&`
	}
	if (args?.limit) queryString += `limit=${JSON.stringify(args.limit)}&`
	if (args?.groupBy) queryString += `group_by=${String(args.groupBy)}&`
	if (args?.orderBy) {
		const order = args.orderBy.order ?? 'asc'
		queryString += `order_by=${String(args.orderBy.field)} ${order}&`
	}
	if (args?.asDict) queryString += `as_dict=${args.asDict}`
	return queryString
}

/** Object and array values are JSON-encoded so different filters never share a key. */
export function encodeQueryData(data: Record<string, any>): string {
	return Object.entries(data)
		.map(([key, value]) => {
			const encoded =
				value !== null && typeof value === 'object'
					? JSON.stringify(value)
					: String(value)
			return `${encodeURIComponent(key)}=${encodeURIComponent(encoded)}`
		})
		.join('&')
}

export interface AsyncActionState<Result> {
	result: Ref<Result | null>
	loading: Ref<boolean>
	error: Ref<FrappeError | null>
	isCompleted: Ref<boolean>
	reset: () => void
}

/**
 * Loading/error/completed state around a promise-returning action. Only the
 * latest call writes state, so a slow earlier call cannot overwrite it.
 */
export function useAsyncAction<Args extends any[], Result>(
	action: (...args: Args) => Promise<Result>,
): AsyncActionState<Result> & {
	run: (...args: Args) => Promise<Result>
} {
	const result = ref<Result | null>(null) as Ref<Result | null>
	const loading = ref(false)
	const error = ref<FrappeError | null>(null)
	const isCompleted = ref(false)
	let latest = 0

	const reset = () => {
		latest++
		result.value = null
		loading.value = false
		error.value = null
		isCompleted.value = false
	}

	const run = async (...args: Args): Promise<Result> => {
		const id = ++latest
		result.value = null
		error.value = null
		isCompleted.value = false
		loading.value = true
		try {
			const value = await action(...args)
			if (id === latest) {
				result.value = value
				isCompleted.value = true
				loading.value = false
			}
			return value
		} catch (err) {
			if (id === latest) {
				error.value = err as FrappeError
				loading.value = false
			}
			throw err
		}
	}

	return { result, loading, error, isCompleted, reset, run }
}
