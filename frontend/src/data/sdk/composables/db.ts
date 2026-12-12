import { toValue, type MaybeRefOrGetter } from 'vue'
import type {
	Filter,
	FrappeDoc,
	GetDocListArgs,
} from 'frappe-js-sdk/lib/db/types'
import { useFrappe } from '../context'
import { useSWR } from '../swr/useSWR'
import type { MaybeKey, SWRConfiguration, SWRResponse } from '../types'
import {
	encodeQueryData,
	getDocListQueryString,
	getRequestURL,
	useAsyncAction,
} from './utils'

type MaybeName = MaybeRefOrGetter<string | null | undefined>

function docKey(
	url: string,
	doctype: MaybeRefOrGetter<string | null>,
	name: MaybeName,
	swrKey: MaybeKey | undefined,
) {
	if (swrKey !== undefined) return toValue(swrKey)
	const d = toValue(doctype)
	const n = toValue(name)
	if (!d || n === null) return null
	return getRequestURL(d, url, n)
}

function listKey<K>(
	url: string,
	doctype: MaybeRefOrGetter<string | null>,
	args: MaybeRefOrGetter<GetDocListArgs<K> | undefined>,
	swrKey: MaybeKey | undefined,
) {
	if (swrKey !== undefined) return toValue(swrKey)
	const d = toValue(doctype)
	if (!d) return null
	return `${getRequestURL(d, url)}?${getDocListQueryString(toValue(args))}`
}

function countKey<T>(
	url: string,
	doctype: MaybeRefOrGetter<string | null>,
	filters: MaybeRefOrGetter<Filter<T>[] | undefined>,
	debug: MaybeRefOrGetter<boolean>,
	swrKey: MaybeKey | undefined,
) {
	if (swrKey !== undefined) return toValue(swrKey)
	const d = toValue(doctype)
	if (!d) return null
	const params = encodeQueryData({
		doctype: d,
		filters: toValue(filters) ?? [],
		debug: toValue(debug),
	})
	return `${url}/api/method/frappe.client.get_count?${params}`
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
	const { url, db } = useFrappe()
	return useSWR<FrappeDoc<T>>(
		() => docKey(url, doctype, name, swrKey),
		() => db.getDoc<T>(toValue(doctype) ?? '', toValue(name) ?? undefined),
		options,
	)
}

export function useFrappePrefetchDoc<T = any>(
	doctype: MaybeRefOrGetter<string | null>,
	name?: MaybeName,
	swrKey?: MaybeKey,
) {
	const { url, db, preload } = useFrappe()
	return () => {
		const key = docKey(url, doctype, name, swrKey)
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
	const { url, db } = useFrappe()
	return useSWR<T[]>(
		() => listKey(url, doctype, args, swrKey),
		() => db.getDocList<T, K>(toValue(doctype) ?? '', toValue(args)),
		options,
	)
}

export function useFrappePrefetchDocList<T = any, K = FrappeDoc<T>>(
	doctype: MaybeRefOrGetter<string | null>,
	args?: MaybeRefOrGetter<GetDocListArgs<K> | undefined>,
	swrKey?: MaybeKey,
) {
	const { url, db, preload } = useFrappe()
	return () => {
		const key = listKey(url, doctype, args, swrKey)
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
	const { url, db } = useFrappe()
	return useSWR<number>(
		() => countKey(url, doctype, filters, debug, swrKey),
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
	const { url, db, preload } = useFrappe()
	return () => {
		const key = countKey(url, doctype, filters, debug, swrKey)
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
