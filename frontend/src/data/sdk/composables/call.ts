import { toValue, type MaybeRefOrGetter } from 'vue'
import type { FrappeCall } from 'frappe-js-sdk'
import { useFrappe } from '../context'
import { useSWR } from '../cache/useSWR'
import { normalizeKey } from '../cache/keys'
import type {
	MaybeKey,
	MethodParams,
	MethodPath,
	MethodResponse,
	RefParams,
	SWRConfiguration,
	SWRResponse,
	UntypedMethod,
} from '../types'
import { encodeQueryData, useAsyncAction } from './utils'

export type Params = Record<string, any> | undefined
type MaybeMethod = MaybeRefOrGetter<string | null | undefined>

export interface CallOptions<T = any> extends SWRConfiguration<T> {
	method: MaybeMethod
	params?: MaybeRefOrGetter<Params>
	/** Replaces the default key `[method, params]`. */
	key?: MaybeKey
	/** Defaults to POST only when a param is an object or the URL would be too long. */
	post?: boolean
}

/** A dict sent by GET arrives as a string, and a long URL is refused. */
export function shouldPost(params: Params, method: string): boolean {
	const values = Object.values(params ?? {})
	if (values.some((value) => value !== null && typeof value === 'object'))
		return true
	return method.length + encodeQueryData(params ?? {}).length > 2000
}

// Unwraps refs one level down too, as in `params: { course }` with a ref `course`.
function resolveParams(params: MaybeRefOrGetter<Params>): Params {
	const value = toValue(params)
	if (!value) return value
	const entries = Object.entries(value).map(([k, v]) => [k, toValue(v)])
	return Object.fromEntries(entries)
}

export const isOptions = (value: unknown, field: string) =>
	value !== null && typeof value === 'object' && field in value

/** The positional style as an options object; an omitted `type` is GET, as it always was. */
function toOptions<T>(args: any[]): CallOptions<T> {
	if (isOptions(args[0], 'method')) return args[0]
	const [method, params, key, options, type = 'GET'] = args
	return { ...options, method, params, key, post: type === 'POST' }
}

export function callQuery<T>(call: FrappeCall, options: CallOptions<T>) {
	const { method, params, key, post } = options
	return {
		key: () => {
			if (key !== undefined) return toValue(key)
			const m = toValue(method)
			return m ? [m, resolveParams(params) ?? {}] : null
		},
		fetch: () => {
			const m = toValue(method) ?? ''
			const p = resolveParams(params)
			const usePost = post ?? shouldPost(p, m)
			return usePost ? call.post<T>(m, p) : call.get<T>(m, p)
		},
	}
}

/** Options for a method the app has types for. */
export type TypedCallOptions<M extends MethodPath> = Omit<
	CallOptions<MethodResponse<M>>,
	'method' | 'params'
> & {
	method: M
	params?: MaybeRefOrGetter<RefParams<MethodParams<M>>>
}

type UntypedCallOptions<T, M> = Omit<CallOptions<T>, 'method'> & {
	method: MaybeRefOrGetter<UntypedMethod<M> | null | undefined>
}

/**
 * Calls a whitelisted method and caches the response body (`{ message }`).
 * `params` may be a ref or getter; changing it refetches. A `null` method or
 * key skips the call.
 *
 * @example
 * const { data } = useFrappeGetCall({ method: 'frappe.auth.get_logged_user' })
 * useFrappeGetCall<{ message: string }>('frappe.auth.get_logged_user') // positional
 */
export function useFrappeGetCall<M extends MethodPath>(
	options: TypedCallOptions<M>,
): SWRResponse<MethodResponse<M>>
export function useFrappeGetCall<M extends MethodPath>(
	method: M,
	params?: MaybeRefOrGetter<RefParams<MethodParams<M>>>,
	key?: MaybeKey,
	options?: SWRConfiguration<MethodResponse<M>>,
	type?: 'GET' | 'POST',
): SWRResponse<MethodResponse<M>>
export function useFrappeGetCall<T = any, M extends string = string>(
	options: UntypedCallOptions<T, M>,
): SWRResponse<T>
export function useFrappeGetCall<T = any, M extends string = string>(
	method: MaybeRefOrGetter<UntypedMethod<M> | null | undefined>,
	params?: MaybeRefOrGetter<Params>,
	key?: MaybeKey,
	options?: SWRConfiguration<T>,
	type?: 'GET' | 'POST',
): SWRResponse<T>
export function useFrappeGetCall<T = any>(...args: any[]): SWRResponse<T> {
	const options = toOptions<T>(args)
	const query = callQuery<T>(useFrappe().call, options)
	return useSWR<T>(query.key, query.fetch, options)
}

/** Positional: `(method, params, key, type)`. */
export function useFrappePrefetchCall<T = any>(
	...args:
		| [CallOptions<T>]
		| [MaybeMethod, MaybeRefOrGetter<Params>?, MaybeKey?, ('GET' | 'POST')?]
) {
	const [method, params, key, type] = args
	const options = toOptions<T>(
		isOptions(method, 'method') ? args : [method, params, key, {}, type],
	)
	const { call, preload } = useFrappe()
	const query = callQuery<T>(call, options)
	return () => {
		const key = normalizeKey(query.key())
		if (key) preload(key, query.fetch)
	}
}

function useMethodCall<T, P = Record<string, any>>(
	send: (method: string, params: P) => Promise<T>,
	method: MaybeRefOrGetter<string>,
) {
	const { run, result, loading, error, isCompleted, reset } = useAsyncAction(
		(params: P = {} as P) => send(toValue(method), params),
	)
	return {
		call: run,
		result,
		loading,
		isLoading: loading,
		error,
		isCompleted,
		reset,
	}
}

/**
 * @example
 * const { call, result, loading, error } = useFrappePostCall('frappe.client.set_value')
 * await call({ doctype: 'User', name: 'test@example.com', fieldname: 'full_name', value: 'Test' })
 */
export function useFrappePostCall<M extends MethodPath>(
	method: M,
): MethodCall<MethodResponse<M>, MethodParams<M>>
export function useFrappePostCall<T = any, M extends string = string>(
	method: MaybeRefOrGetter<UntypedMethod<M>>,
): MethodCall<T>
export function useFrappePostCall(method: MaybeRefOrGetter<string>) {
	const { call } = useFrappe()
	return useMethodCall((m, p) => call.post(m, p), method)
}

type MethodCall<T, P = Record<string, any>> = ReturnType<
	typeof useMethodCall<T, P>
>

export function useFrappePutCall<T = any>(method: MaybeRefOrGetter<string>) {
	const { call } = useFrappe()
	return useMethodCall<T>((m, p) => call.put<T>(m, p), method)
}

export function useFrappeDeleteCall<T = any>(method: MaybeRefOrGetter<string>) {
	const { call } = useFrappe()
	return useMethodCall<T>((m, p) => call.delete<T>(m, p), method)
}
