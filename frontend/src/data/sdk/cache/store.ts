import { hashKey, matchesKey, type QueryKey } from './keys'

/** A fetch dropped because its key is no longer the one on screen; not shown as an error. */
export class SupersededError extends Error {}

export interface CacheEntry<T = unknown> {
	key: QueryKey
	data?: T
	error?: unknown
	updatedAt: number
	isFetching: boolean
	stale: boolean
}

interface Entry<T = unknown> extends CacheEntry<T> {
	promise?: Promise<T>
	// Bumped by invalidate and setData, so an older response is dropped.
	generation: number
	promiseGeneration?: number
}

interface Subscriber {
	listener: () => void
	refetch?: () => Promise<unknown>
}

type MatchOptions = { exact?: boolean }

export type Updater<T> = T | ((old: T | undefined) => T)

export interface QueryCache {
	get<T>(key: QueryKey): CacheEntry<T> | undefined
	fetch<T>(
		key: QueryKey,
		fetcher: () => Promise<T>,
		options?: { force?: boolean; dedupingInterval?: number },
	): Promise<T>
	/** `seed` fills an empty entry without dropping a running fetch. */
	setData<T>(
		key: QueryKey,
		data: Updater<T>,
		options?: { seed?: boolean },
	): void
	invalidate(prefix: QueryKey, options?: MatchOptions): Promise<void>
	remove(prefix: QueryKey, options?: MatchOptions): void
	clear(): void
	subscribe(
		key: QueryKey,
		listener: () => void,
		refetch?: () => Promise<unknown>,
	): () => void
	find(prefix: QueryKey, options?: MatchOptions): CacheEntry[]
}

/** Entries by hashed key; dedupes fetches and refetches what is on screen. */
export function createQueryCache(): QueryCache {
	const entries = new Map<string, Entry<any>>()
	const watchers = new Map<string, Set<Subscriber>>()
	const notify = (hash: string) =>
		watchers.get(hash)?.forEach((sub) => sub.listener())

	function ensure<T>(key: QueryKey): Entry<T> {
		const hash = hashKey(key)
		if (!entries.has(hash)) {
			entries.set(hash, {
				key,
				updatedAt: 0,
				isFetching: false,
				stale: true,
				generation: 0,
			})
		}
		return entries.get(hash)!
	}

	const matching = (prefix: QueryKey, options: MatchOptions = {}) =>
		[...entries].filter(([, entry]) =>
			matchesKey(entry.key, prefix, options.exact),
		)

	function start<T>(entry: Entry<T>, hash: string, fetcher: () => Promise<T>) {
		const generation = entry.generation
		const isCurrent = () =>
			entry.generation === generation && entries.get(hash) === entry
		const promise = fetcher().then(
			(data) => {
				if (isCurrent()) {
					Object.assign(entry, { data, error: undefined, stale: false })
					entry.updatedAt = Date.now()
				}
				return data
			},
			(error) => {
				if (isCurrent() && !(error instanceof SupersededError))
					entry.error = error
				throw error
			},
		)
		Object.assign(entry, {
			promise,
			promiseGeneration: generation,
			isFetching: true,
		})
		notify(hash)
		const settle = () => {
			if (entry.promise !== promise) return
			Object.assign(entry, { promise: undefined, isFetching: false })
			notify(hash)
		}
		promise.then(settle, settle)
		return promise
	}

	const cache: QueryCache = {
		get: (key) => entries.get(hashKey(key)),
		fetch(key, fetcher, options = {}) {
			const entry = ensure<any>(key)
			if (entry.promise && entry.promiseGeneration === entry.generation) {
				return entry.promise
			}
			// Invalidated mid-flight: wait for the old response, then fetch again.
			if (entry.promise) {
				return entry.promise
					.catch(() => undefined)
					.then(() => cache.fetch(key, fetcher, options))
			}
			const age = Date.now() - entry.updatedAt
			const fresh = !entry.stale && age < (options.dedupingInterval ?? 0)
			if (fresh && !options.force) return Promise.resolve(entry.data)
			return start(entry, hashKey(key), fetcher)
		},
		setData(key, data, options = {}) {
			const entry = ensure<any>(key)
			if (options.seed && entry.data !== undefined) return
			entry.data = typeof data === 'function' ? (data as any)(entry.data) : data
			entry.error = undefined
			if (!options.seed) {
				Object.assign(entry, { updatedAt: Date.now(), stale: false })
				entry.generation++
			}
			notify(hashKey(key))
		},
		async invalidate(prefix, options) {
			const refetches = matching(prefix, options).flatMap(([hash, entry]) => {
				entry.stale = true
				entry.generation++
				return [...(watchers.get(hash) ?? [])].map((sub) => sub.refetch?.())
			})
			await Promise.all(refetches)
		},
		remove(prefix, options) {
			for (const [hash] of matching(prefix, options)) {
				entries.delete(hash)
				notify(hash)
			}
		},
		clear() {
			entries.clear()
			watchers.forEach((_, hash) => notify(hash))
		},
		subscribe(key, listener, refetch) {
			ensure(key)
			const hash = hashKey(key)
			const subs = watchers.get(hash) ?? new Set()
			const sub = { listener, refetch }
			watchers.set(hash, subs.add(sub))
			return () => {
				subs.delete(sub)
				if (!subs.size) watchers.delete(hash)
			}
		},
		find: (prefix, options) =>
			matching(prefix, options).map(([, entry]) => entry),
	}
	return cache
}
