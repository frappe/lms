import { toValue, type MaybeRefOrGetter } from 'vue'
import { useFrappe } from '../context'
import { useSWR } from '../cache/useSWR'
import { normalizeKey } from '../cache/keys'
import type { MaybeKey, SWRConfiguration, SWRResponse } from '../types'
import { useAsyncAction } from './utils'

type Params = Record<string, any> | undefined
type MaybeMethod = MaybeRefOrGetter<string | null>

function callKey(
	method: MaybeMethod,
	params: MaybeRefOrGetter<Params>,
	swrKey: MaybeKey | undefined,
) {
	if (swrKey !== undefined) return toValue(swrKey)
	const m = toValue(method)
	return m ? [m, toValue(params) ?? {}] : null
}

/**
 * Calls a whitelisted method and caches the response body (`{ message }`).
 * `params` may be a ref or getter; changing it refetches. A `null` method or
 * swrKey skips the call.
 *
 * @example
 * const { data } = useFrappeGetCall<{ message: string }>('frappe.auth.get_logged_user')
 */
export function useFrappeGetCall<T = any>(
	method: MaybeMethod,
	params?: MaybeRefOrGetter<Params>,
	swrKey?: MaybeKey,
	options?: SWRConfiguration<T>,
	type: 'GET' | 'POST' = 'GET',
): SWRResponse<T> {
	const { call } = useFrappe()
	return useSWR<T>(
		() => callKey(method, params, swrKey),
		() => {
			const m = toValue(method) ?? ''
			const p = toValue(params)
			return type === 'GET' ? call.get<T>(m, p) : call.post<T>(m, p)
		},
		options,
	)
}

export function useFrappePrefetchCall<T = any>(
	method: MaybeMethod,
	params?: MaybeRefOrGetter<Params>,
	swrKey?: MaybeKey,
	type: 'GET' | 'POST' = 'GET',
) {
	const { call, preload } = useFrappe()
	return () => {
		const key = normalizeKey(callKey(method, params, swrKey))
		if (!key) return
		const m = toValue(method) ?? ''
		const p = toValue(params)
		preload(key, () =>
			type === 'GET' ? call.get<T>(m, p) : call.post<T>(m, p),
		)
	}
}

function useMethodCall<T>(
	send: (method: string, params: Record<string, any>) => Promise<T>,
	method: MaybeRefOrGetter<string>,
) {
	const { run, result, loading, error, isCompleted, reset } = useAsyncAction(
		(params: Record<string, any> = {}) => send(toValue(method), params),
	)
	return { call: run, result, loading, error, isCompleted, reset }
}

/**
 * @example
 * const { call, result, loading, error } = useFrappePostCall('frappe.client.set_value')
 * await call({ doctype: 'User', name: 'test@example.com', fieldname: 'full_name', value: 'Test' })
 */
export function useFrappePostCall<T = any>(method: MaybeRefOrGetter<string>) {
	const { call } = useFrappe()
	return useMethodCall<T>((m, p) => call.post<T>(m, p), method)
}

export function useFrappePutCall<T = any>(method: MaybeRefOrGetter<string>) {
	const { call } = useFrappe()
	return useMethodCall<T>((m, p) => call.put<T>(m, p), method)
}

export function useFrappeDeleteCall<T = any>(method: MaybeRefOrGetter<string>) {
	const { call } = useFrappe()
	return useMethodCall<T>((m, p) => call.delete<T>(m, p), method)
}
