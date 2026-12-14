import { toValue, type MaybeRefOrGetter } from 'vue'
import type {
	Filter,
	FrappeDoc,
	GetDocListArgs,
} from 'frappe-js-sdk/lib/db/types'
import { useFrappe } from '../context'
import { useSWR } from '../cache/useSWR'
import { normalizeKey } from '../cache/keys'
import type { MaybeKey, SWRConfiguration, SWRResponse } from '../types'
import { useAsyncAction } from './utils'

type MaybeName = MaybeRefOrGetter<string | null | undefined>

function docKey(
	doctype: MaybeRefOrGetter<string | null>,
	name: MaybeName,
	swrKey: MaybeKey | undefined,
) {
	if (swrKey !== undefined) return toValue(swrKey)
	const d = toValue(doctype)
	const n = toValue(name)
	if (!d || n === null) return null
	return ['doc', d, n]
}

function listKey<K>(
	doctype: MaybeRefOrGetter<string | null>,
	args: MaybeRefOrGetter<GetDocListArgs<K> | undefined>,
	swrKey: MaybeKey | undefined,
) {
	if (swrKey !== undefined) return toValue(swrKey)
	const d = toValue(doctype)
	return d ? ['list', d, toValue(args) ?? {}] : null
}

function countKey<T>(
	doctype: MaybeRefOrGetter<string | null>,
	filters: MaybeRefOrGetter<Filter<T>[] | undefined>,
	swrKey: MaybeKey | undefined,
) {
	if (swrKey !== undefined) return toValue(swrKey)
	const d = toValue(doctype)
	return d ? ['count', d, toValue(filters) ?? []] : null
}

/**
 * Fetches one document. `name` set to `null` (or a `null` swrKey) skips the
 * fetch; `undefined` fetches the doctype itself, for Single doctypes.
 *
 * @example
 * const { data, error, isLoading } = useFrappeGetDoc<User>('User', () => route.params.id as string)
 */
export function useFrappeGetDoc<T = any>(
	doctype: MaybeRefOrGetter<string | null>,
	name?: MaybeName,
	swrKey?: MaybeKey,
	options?: SWRConfiguration<FrappeDoc<T>>,
): SWRResponse<FrappeDoc<T>> {
	const { db } = useFrappe()
	return useSWR<FrappeDoc<T>>(
		() => docKey(doctype, name, swrKey),
		() => db.getDoc<T>(toValue(doctype) ?? '', toValue(name) ?? undefined),
		options,
	)
}

export function useFrappePrefetchDoc<T = any>(
	doctype: MaybeRefOrGetter<string | null>,
	name?: MaybeName,
	swrKey?: MaybeKey,
) {
	const { db, preload } = useFrappe()
	return () => {
		const key = normalizeKey(docKey(doctype, name, swrKey))
		if (!key) return
		preload(key, () =>
			db.getDoc<T>(toValue(doctype) ?? '', toValue(name) ?? undefined),
		)
	}
}

/**
 * Fetches a list of documents. `args` may be a ref, reactive object or getter;
 * changing it refetches.
 *
 * @example
 * const { data } = useFrappeGetDocList<Todo>('ToDo', () => ({ filters: [['status', '=', status.value]] }))
 */
export function useFrappeGetDocList<T = any, K = FrappeDoc<T>>(
	doctype: MaybeRefOrGetter<string | null>,
	args?: MaybeRefOrGetter<GetDocListArgs<K> | undefined>,
	swrKey?: MaybeKey,
	options?: SWRConfiguration<T[]>,
): SWRResponse<T[]> {
	const { db } = useFrappe()
	return useSWR<T[]>(
		() => listKey(doctype, args, swrKey),
		() => db.getDocList<T, K>(toValue(doctype) ?? '', toValue(args)),
		options,
	)
}

export function useFrappePrefetchDocList<T = any, K = FrappeDoc<T>>(
	doctype: MaybeRefOrGetter<string | null>,
	args?: MaybeRefOrGetter<GetDocListArgs<K> | undefined>,
	swrKey?: MaybeKey,
) {
	const { db, preload } = useFrappe()
	return () => {
		const key = normalizeKey(listKey(doctype, args, swrKey))
		if (!key) return
		preload(key, () =>
			db.getDocList<T, K>(toValue(doctype) ?? '', toValue(args)),
		)
	}
}

export function useFrappeGetDocCount<T = any>(
	doctype: MaybeRefOrGetter<string | null>,
	filters?: MaybeRefOrGetter<Filter<T>[] | undefined>,
	debug: MaybeRefOrGetter<boolean> = false,
	swrKey?: MaybeKey,
	options?: SWRConfiguration<number>,
): SWRResponse<number> {
	const { db } = useFrappe()
	return useSWR<number>(
		() => countKey(doctype, filters, swrKey),
		() =>
			db.getCount<T>(toValue(doctype) ?? '', toValue(filters), toValue(debug)),
		options,
	)
}

export function useFrappePrefetchDocCount<T = any>(
	doctype: MaybeRefOrGetter<string | null>,
	filters?: MaybeRefOrGetter<Filter<T>[] | undefined>,
	debug: MaybeRefOrGetter<boolean> = false,
	swrKey?: MaybeKey,
) {
	const { db, preload } = useFrappe()
	return () => {
		const key = normalizeKey(countKey(doctype, filters, swrKey))
		if (!key) return
		preload(key, () =>
			db.getCount<T>(toValue(doctype) ?? '', toValue(filters), false),
		)
	}
}

/**
 * @example
 * const { createDoc, loading, error, isCompleted, reset } = useFrappeCreateDoc<Todo>()
 * await createDoc('ToDo', { description: 'Write docs' })
 */
export function useFrappeCreateDoc<T = any>() {
	const { db } = useFrappe()
	const { run, loading, error, isCompleted, reset } = useAsyncAction(
		(doctype: string, doc: T) => db.createDoc<T>(doctype, doc),
	)
	return { createDoc: run, loading, error, isCompleted, reset }
}

export function useFrappeUpdateDoc<T = any>() {
	const { db } = useFrappe()
	const { run, loading, error, isCompleted, reset } = useAsyncAction(
		(doctype: string, docname: string | null, doc: Partial<T>) =>
			db.updateDoc<T>(doctype, docname, doc),
	)
	return { updateDoc: run, loading, error, isCompleted, reset }
}

export function useFrappeDeleteDoc() {
	const { db } = useFrappe()
	const { run, loading, error, isCompleted, reset } = useAsyncAction(
		(doctype: string, docname?: string | null) =>
			db.deleteDoc(doctype, docname),
	)
	return { deleteDoc: run, loading, error, isCompleted, reset }
}
