import type { Ref } from 'vue'
import { useFrappe } from '../context'
import { hashKey, type QueryKey } from '../cache/keys'
import type { QueryCache } from '../cache/store'
import type { FrappeError } from '../types'
import { useAsyncAction } from './utils'

type Update<V> = (old: any, vars: V) => any

export interface MutationOptions<T, V> {
	run?: (vars: V) => Promise<T>
	/** Shortcut for `run: (vars) => call.post(method, vars)`. */
	method?: string
	/** A message blocks the save and goes to `onError`. */
	validate?: (vars: V) => string | undefined
	/** Key prefixes invalidated after a successful save. */
	refreshes?: QueryKey[] | ((data: T, vars: V) => QueryKey[])
	/** Shown at once, rolled back on error; the key refetches once every save on it settles. */
	optimistic?: { key: QueryKey | ((vars: V) => QueryKey); update: Update<V> }
	onSuccess?: (data: T, vars: V) => void | Promise<void>
	onError?: (error: FrappeError | string, vars: V) => void
	onSettled?: (vars: V) => void
}

/** A failure the request itself reported: an SDK error carries `httpStatus`. */
const isRequestError = (error: unknown) =>
	typeof error === 'object' && error !== null && 'httpStatus' in error

type Pending = { apply: (old: any) => any }
const optimisticState = new WeakMap<
	QueryCache,
	Map<string, { base: unknown; pending: Pending[] }>
>()

/** Applies one optimistic update; the returned function settles it. */
function applyOptimistic(
	cache: QueryCache,
	key: QueryKey,
	apply: Pending['apply'],
) {
	if (!optimisticState.has(cache)) optimisticState.set(cache, new Map())
	const byKey = optimisticState.get(cache)!
	const hash = hashKey(key)
	const state = byKey.get(hash) ?? { base: cache.get(key)?.data, pending: [] }
	byKey.set(hash, state)
	const item = { apply }
	state.pending.push(item)
	cache.setData(key, apply)
	return (failed: boolean) => {
		state.pending.splice(state.pending.indexOf(item), 1)
		// Replay the saves still running over the last known good data.
		if (failed)
			cache.setData(
				key,
				state.pending.reduce((data, p) => p.apply(data), state.base),
			)
		else state.base = apply(state.base)
		if (state.pending.length) return
		byKey.delete(hash)
		void cache.invalidate(key, { exact: true })
	}
}

/**
 * A save with `submitResource`'s rules: a failed request goes to `onError`, or
 * the app's `onError` toast, and `run` resolves undefined; a bug is rethrown.
 *
 * @example
 * const save = useFrappeMutation({ method: 'lms.save_note', refreshes: [['note']] })
 * await save.run({ note })
 */
export function useFrappeMutation<T = any, V = void>(
	options: MutationOptions<T, V>,
) {
	const frappe = useFrappe()
	const send =
		options.run ??
		((vars: V) => frappe.call.post<T>(options.method!, vars as any))
	const action = useAsyncAction(send)

	async function run(vars: V): Promise<T | undefined> {
		const invalid = options.validate?.(vars)
		if (invalid) {
			action.error.value = invalid as unknown as FrappeError
			options.onError?.(invalid, vars)
			return undefined
		}
		const { optimistic } = options
		const key =
			typeof optimistic?.key === 'function'
				? optimistic.key(vars)
				: optimistic?.key
		const settle =
			key &&
			applyOptimistic(frappe.cache, key, (old) => optimistic!.update(old, vars))
		let data: T
		try {
			data = await action.run(vars)
		} catch (error) {
			settle?.(true)
			if (!isRequestError(error)) throw error
			if (options.onError) options.onError(error as FrappeError, vars)
			else frappe.onError?.(error as FrappeError)
			options.onSettled?.(vars)
			return undefined
		}
		settle?.(false)
		const { refreshes = [] } = options
		const keys =
			typeof refreshes === 'function' ? refreshes(data, vars) : refreshes
		for (const prefix of keys) void frappe.cache.invalidate(prefix)
		// Outside the try: a bug in onSuccess is not reported as a failed save.
		await options.onSuccess?.(data, vars)
		options.onSettled?.(vars)
		return data
	}

	return {
		run,
		data: action.result,
		error: action.error as Ref<FrappeError | string | null>,
		isLoading: action.loading,
		isCompleted: action.isCompleted,
		reset: action.reset,
	}
}
