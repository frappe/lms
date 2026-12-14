import { toValue, type MaybeRefOrGetter } from 'vue'
import type {
	Filter,
	FrappeDoc,
	GetDocListArgs,
} from 'frappe-js-sdk/lib/db/types'
import { useFrappe } from '../context'
import { useSWR } from '../cache/useSWR'
import { normalizeKey, type KeyInput } from '../cache/keys'
import type { MaybeKey, SWRConfiguration, SWRResponse } from '../types'
import { useAsyncAction } from './utils'
import { isOptions } from './call'

type MaybeDoctype = MaybeRefOrGetter<string | null>
type MaybeName = MaybeRefOrGetter<string | null | undefined>
type Query<T> = { key: () => KeyInput; fetch: () => Promise<T> }

interface ReadOptions<T> extends SWRConfiguration<T> {
	doctype: MaybeDoctype
	/** Replaces the default key. */
	key?: MaybeKey
}
export interface DocOptions<T> extends ReadOptions<FrappeDoc<T>> {
	name?: MaybeName
}
export interface DocListOptions<T, K> extends ReadOptions<T[]> {
	args?: MaybeRefOrGetter<GetDocListArgs<K> | undefined>
}
export interface DocCountOptions<T> extends ReadOptions<number> {
	filters?: MaybeRefOrGetter<Filter<T>[] | undefined>
	debug?: MaybeRefOrGetter<boolean>
}

const keyOr = (key: MaybeKey | undefined, fallback: () => KeyInput) =>
	key !== undefined ? toValue(key) : fallback()

// Positional `(doctype, second, key, options)`, or one options object.
function readOptions<O>(args: any[], second: string): O {
	if (isOptions(args[0], 'doctype')) return args[0]
	const [doctype, value, key, options] = args
	return { ...options, doctype, [second]: value, key }
}

function docQuery<T>(o: DocOptions<T>): Query<FrappeDoc<T>> {
	const { db } = useFrappe()
	return {
		key: () =>
			keyOr(o.key, () => {
				const d = toValue(o.doctype)
				const n = toValue(o.name)
				return d && n !== null ? ['doc', d, n] : null
			}),
		fetch: () =>
			db.getDoc<T>(toValue(o.doctype) ?? '', toValue(o.name) ?? undefined),
	}
}

function listQuery<T, K>(o: DocListOptions<T, K>): Query<T[]> {
	const { db } = useFrappe()
	return {
		key: () =>
			keyOr(o.key, () => {
				const d = toValue(o.doctype)
				return d ? ['list', d, toValue(o.args) ?? {}] : null
			}),
		fetch: () => db.getDocList<T, K>(toValue(o.doctype) ?? '', toValue(o.args)),
	}
}

function countQuery<T>(o: DocCountOptions<T>): Query<number> {
	const { db } = useFrappe()
	return {
		key: () =>
			keyOr(o.key, () => {
				const d = toValue(o.doctype)
				return d ? ['count', d, toValue(o.filters) ?? []] : null
			}),
		fetch: () =>
			db.getCount<T>(
				toValue(o.doctype) ?? '',
				toValue(o.filters),
				toValue(o.debug) ?? false,
			),
	}
}

function prefetcher<T>(query: Query<T>) {
	const { preload } = useFrappe()
	return () => {
		const key = normalizeKey(query.key())
		if (key) preload(key, query.fetch)
	}
}

function countOptions<T>(args: any[]): DocCountOptions<T> {
	if (isOptions(args[0], 'doctype')) return args[0]
	const [doctype, filters, debug, key, options] = args
	return { ...options, doctype, filters, debug, key }
}

/**
 * Fetches one document. `name` set to `null` (or a `null` key) skips the
 * fetch; `undefined` fetches the doctype itself, for Single doctypes.
 *
 * @example
 * const { data } = useFrappeGetDoc<User>({ doctype: 'User', name: () => route.params.id as string })
 * useFrappeGetDoc<User>('User', () => route.params.id as string) // positional
 */
export function useFrappeGetDoc<T = any>(
	options: DocOptions<T>,
): SWRResponse<FrappeDoc<T>>
export function useFrappeGetDoc<T = any>(
	doctype: MaybeDoctype,
	name?: MaybeName,
	swrKey?: MaybeKey,
	options?: SWRConfiguration<FrappeDoc<T>>,
): SWRResponse<FrappeDoc<T>>
export function useFrappeGetDoc<T = any>(...args: any[]) {
	const options = readOptions<DocOptions<T>>(args, 'name')
	const query = docQuery(options)
	return useSWR(query.key, query.fetch, options)
}

export function useFrappePrefetchDoc<T = any>(
	options: DocOptions<T>,
): () => void
export function useFrappePrefetchDoc<T = any>(
	doctype: MaybeDoctype,
	name?: MaybeName,
	swrKey?: MaybeKey,
): () => void
export function useFrappePrefetchDoc<T = any>(...args: any[]) {
	return prefetcher(docQuery<T>(readOptions(args, 'name')))
}

/**
 * Fetches a list of documents. `args` may be a ref, reactive object or getter;
 * changing it refetches.
 *
 * @example
 * const { data } = useFrappeGetDocList<Todo>({ doctype: 'ToDo', args: () => ({ filters: [['status', '=', status.value]] }) })
 */
export function useFrappeGetDocList<T = any, K = FrappeDoc<T>>(
	options: DocListOptions<T, K>,
): SWRResponse<T[]>
export function useFrappeGetDocList<T = any, K = FrappeDoc<T>>(
	doctype: MaybeDoctype,
	args?: MaybeRefOrGetter<GetDocListArgs<K> | undefined>,
	swrKey?: MaybeKey,
	options?: SWRConfiguration<T[]>,
): SWRResponse<T[]>
export function useFrappeGetDocList<T = any, K = FrappeDoc<T>>(...args: any[]) {
	const options = readOptions<DocListOptions<T, K>>(args, 'args')
	const query = listQuery(options)
	return useSWR(query.key, query.fetch, options)
}

export function useFrappePrefetchDocList<T = any, K = FrappeDoc<T>>(
	options: DocListOptions<T, K>,
): () => void
export function useFrappePrefetchDocList<T = any, K = FrappeDoc<T>>(
	doctype: MaybeDoctype,
	args?: MaybeRefOrGetter<GetDocListArgs<K> | undefined>,
	swrKey?: MaybeKey,
): () => void
export function useFrappePrefetchDocList<T = any, K = FrappeDoc<T>>(
	...args: any[]
) {
	return prefetcher(listQuery<T, K>(readOptions(args, 'args')))
}

export function useFrappeGetDocCount<T = any>(
	options: DocCountOptions<T>,
): SWRResponse<number>
export function useFrappeGetDocCount<T = any>(
	doctype: MaybeDoctype,
	filters?: MaybeRefOrGetter<Filter<T>[] | undefined>,
	debug?: MaybeRefOrGetter<boolean>,
	swrKey?: MaybeKey,
	options?: SWRConfiguration<number>,
): SWRResponse<number>
export function useFrappeGetDocCount<T = any>(...args: any[]) {
	const options = countOptions<T>(args)
	const query = countQuery(options)
	return useSWR(query.key, query.fetch, options)
}

export function useFrappePrefetchDocCount<T = any>(
	options: DocCountOptions<T>,
): () => void
export function useFrappePrefetchDocCount<T = any>(
	doctype: MaybeDoctype,
	filters?: MaybeRefOrGetter<Filter<T>[] | undefined>,
	debug?: MaybeRefOrGetter<boolean>,
	swrKey?: MaybeKey,
): () => void
export function useFrappePrefetchDocCount<T = any>(...args: any[]) {
	return prefetcher(countQuery<T>(countOptions(args)))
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
	return {
		createDoc: run,
		loading,
		isLoading: loading,
		error,
		isCompleted,
		reset,
	}
}

export function useFrappeUpdateDoc<T = any>() {
	const { db } = useFrappe()
	const { run, loading, error, isCompleted, reset } = useAsyncAction(
		(doctype: string, docname: string | null, doc: Partial<T>) =>
			db.updateDoc<T>(doctype, docname, doc),
	)
	return {
		updateDoc: run,
		loading,
		isLoading: loading,
		error,
		isCompleted,
		reset,
	}
}

export function useFrappeDeleteDoc() {
	const { db } = useFrappe()
	const { run, loading, error, isCompleted, reset } = useAsyncAction(
		(doctype: string, docname?: string | null) =>
			db.deleteDoc(doctype, docname),
	)
	return {
		deleteDoc: run,
		loading,
		isLoading: loading,
		error,
		isCompleted,
		reset,
	}
}
