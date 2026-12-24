import type { Ref } from 'vue'
import { useFrappe } from '../context'
import { hashKey, type QueryKey } from '../cache/keys'
import type { QueryCache } from '../cache/store'
import type {
	FrappeError,
	MethodParams,
	MethodPath,
	MethodResponse,
	UntypedMethod,
} from '../types'
import { useAsyncAction } from './utils'

type Update<V> = (old: any, vars: V) => any

/** `E` holds a string only when `validate` can return one. */
export interface MutationOptions<T, V, E = FrappeError | string> {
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
	onError?: (error: E, vars: V) => void
	onSettled?: (vars: V) => void
}

/** The `method` shortcut for a method the app has types for. */
type MethodMutationOptions<
	M extends MethodPath,
	E = FrappeError | string,
> = Omit<
	MutationOptions<MethodResponse<M>, MethodParams<M>, E>,
	'method' | 'run'
> & { method: M }

/** Per-call handlers, run after the hook's own. */
export type MutationCallbacks<T, V, E = FrappeError | string> = Pick<
	MutationOptions<T, V, E>,
	'onSuccess' | 'onError'
>

export interface Mutation<T, V, E> {
	run(vars: V, callbacks?: MutationCallbacks<T, V, E>): Promise<T | undefined>
	data: Ref<T | null>
	error: Ref<E | null>
	isLoading: Ref<boolean>
	isCompleted: Ref<boolean>
	reset(): void
}

/** A failure the request itself reported: an SDK error carries `httpStatus`. */
const isRequestError = (error: unknown) =>
	typeof error === 'object' && error !== null && 'httpStatus' in error

const same = (a: unknown, b: unknown) => hashKey([a]) === hashKey([b])
const isPlain = (value: unknown): value is Record<string, any> =>
	typeof value === 'object' && value !== null && !Array.isArray(value)

/** Puts back what a mutation changed (`before` to `after`) and keeps later changes in `current`. */
function undoChange(current: any, before: any, after: any): any {
	if ([current, before, after].every(Array.isArray))
		return undoArray(current, before, after)
	if ([current, before, after].every(isPlain))
		return undoObject(current, before, after)
	return same(current, after) ? before : current
}

function undoArray(current: any[], before: any[], after: any[]) {
	const added = after.filter((item) => !before.some((o) => same(o, item)))
	const removed = before.filter((item) => !after.some((o) => same(o, item)))
	const kept = current.filter((item) => !added.some((o) => same(o, item)))
	for (const item of removed)
		kept.splice(Math.min(before.indexOf(item), kept.length), 0, item)
	return kept
}

function undoObject(current: any, before: any, after: any) {
	const result = { ...current }
	for (const name of new Set([...Object.keys(before), ...Object.keys(after)])) {
		if (same(before[name], after[name])) continue
		if (name in before)
			result[name] = undoChange(current[name], before[name], after[name])
		else if (same(current[name], after[name])) delete result[name]
	}
	return result
}

const running = new WeakMap<QueryCache, Map<string, number>>()

/** Applies one optimistic update; the returned function settles it. */
function applyOptimistic(
	cache: QueryCache,
	key: QueryKey,
	apply: (old: any) => any,
) {
	if (!running.has(cache)) running.set(cache, new Map())
	const counts = running.get(cache)!
	const hash = hashKey(key)
	counts.set(hash, (counts.get(hash) ?? 0) + 1)
	const before = cache.get(key)?.data
	// Nothing cached to show the change on.
	const after = before === undefined ? undefined : apply(before)
	if (after !== undefined) cache.setData(key, after)
	return (failed: boolean) => {
		if (failed && after !== undefined)
			cache.setData(key, (now: any) =>
				now === undefined ? now : undoChange(now, before, after),
			)
		const left = counts.get(hash)! - 1
		if (left) return counts.set(hash, left)
		counts.delete(hash)
		void cache.invalidate(key, { exact: true })
	}
}

/**
 * A save: a failed request goes to `onError`, or
 * the app's `onError` toast, and `run` resolves undefined; a bug is rethrown.
 *
 * @example
 * const save = useFrappeMutation({ method: 'lms.save_note', refreshes: [['note']] })
 * await save.run({ note }, { onSuccess: close })
 */
export function useFrappeMutation<M extends MethodPath>(
	options: MethodMutationOptions<M, FrappeError> & { validate?: undefined },
): Mutation<MethodResponse<M>, MethodParams<M>, FrappeError>
export function useFrappeMutation<M extends MethodPath>(
	options: MethodMutationOptions<M>,
): Mutation<MethodResponse<M>, MethodParams<M>, FrappeError | string>
export function useFrappeMutation<T = any, V = void, M extends string = string>(
	options: MutationOptions<T, V, FrappeError> & {
		validate?: undefined
		method?: UntypedMethod<M>
	},
): Mutation<T, V, FrappeError>
export function useFrappeMutation<T = any, V = void, M extends string = string>(
	options: MutationOptions<T, V> & { method?: UntypedMethod<M> },
): Mutation<T, V, FrappeError | string>
export function useFrappeMutation<T = any, V = void>(
	options: MutationOptions<T, V, any>,
) {
	const frappe = useFrappe()
	const send =
		options.run ??
		((vars: V) => frappe.call.post<T>(options.method!, vars as any))
	const action = useAsyncAction(send)

	async function run(
		vars: V,
		callbacks: MutationCallbacks<T, V, any> = {},
	): Promise<T | undefined> {
		const onErrors = [options.onError, callbacks.onError].filter((h) => !!h)
		const invalid = options.validate?.(vars)
		if (invalid) {
			action.error.value = invalid as unknown as FrappeError
			onErrors.forEach((onError) => onError(invalid, vars))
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
			if (!onErrors.length) frappe.onError?.(error as FrappeError)
			onErrors.forEach((onError) => onError(error as FrappeError, vars))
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
		await callbacks.onSuccess?.(data, vars)
		options.onSettled?.(vars)
		return data
	}

	return {
		run,
		data: action.result,
		error: action.error,
		isLoading: action.loading,
		isCompleted: action.isCompleted,
		reset: action.reset,
	}
}
