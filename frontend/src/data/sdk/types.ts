import type { ComputedRef, MaybeRefOrGetter } from 'vue'
import type { FrappeApp, FrappeAuth, FrappeCall } from 'frappe-js-sdk'
import type { FrappeDB } from 'frappe-js-sdk/lib/db'
import type { FrappeFileUpload } from 'frappe-js-sdk/lib/file'
import type { Error as FrappeJsError } from 'frappe-js-sdk/lib/frappe_app/types'
import type { Socket } from 'socket.io-client'
import type { SWRCache } from './swr/cache'

/** `message` is the first of `messages`, the readable server messages. */
export interface FrappeError extends FrappeJsError {
	messages?: string[]
	status?: number
}

export type TokenGetter = () => string | Promise<string>

export interface TokenParams {
	/** Send `Authorization: <type> <token>` on every request instead of relying on cookies. */
	useToken: boolean
	/** Called before every request (and every socket connect), so a refreshed token is picked up. */
	token?: TokenGetter
	type: 'Bearer' | 'token'
}

export type Key = string | null | undefined

export type MaybeKey = MaybeRefOrGetter<Key>

export interface SWRConfiguration<Data = any> {
	refreshInterval?: number
	dedupingInterval?: number
	ttl?: number
	revalidateOnFocus?: boolean
	revalidateOnReconnect?: boolean
	revalidateDebounce?: number
	shouldRetryOnError?: boolean | ((err: any) => boolean)
	errorRetryInterval?: number
	errorRetryCount?: number
	/** Keep returning the previous key's data while the new key loads. */
	keepPreviousData?: boolean
	/**
	 * Keep the last data in IndexedDB and show it while the next page load
	 * fetches, as frappe-ui's `cache` option does. Not for private data on a
	 * shared device.
	 */
	persist?: boolean
	isOnline?: () => boolean
	isDocumentVisible?: () => boolean
	onSuccess?: (data: Data, key: string) => void
	onError?: (err: any, key: string) => void
}

export interface MutatorOptions {
	/** Re-run the fetcher after writing the data. Defaults to true. */
	revalidate?: boolean
}

export type MutatorData<Data> =
	Data | Promise<Data> | ((current: Data | undefined) => Data | Promise<Data>)

export type KeyedMutator<Data> = (
	data?: MutatorData<Data>,
	opts?: MutatorOptions,
) => Promise<Data | undefined>

export type KeyMatcher = string | ((key: string) => boolean)

export type GlobalMutator = <Data = any>(
	key: KeyMatcher,
	data?: MutatorData<Data>,
	opts?: MutatorOptions,
) => Promise<Data | undefined>

export interface SWRResponse<Data, Err = FrappeError> {
	data: ComputedRef<Data | undefined>
	error: ComputedRef<Err | undefined>
	isLoading: ComputedRef<boolean>
	isValidating: ComputedRef<boolean>
	mutate: KeyedMutator<Data>
}

export interface FrappeVueOptions {
	/** URL of the Frappe site. Leave empty when the app is served by the site itself. */
	url?: string
	tokenParams?: TokenParams
	/** Port the socket.io server listens on. Only needed in development. */
	socketPort?: string
	/** Frappe site name; the socket namespace. Defaults to the hostname of `url`. */
	siteName?: string
	/** Defaults to true. */
	enableSocket?: boolean
	/** An open socket to reuse instead of opening a second connection. Its owner disconnects it. */
	socket?: Socket
	/** Defaults for every SWR-backed composable. */
	swrConfig?: SWRConfiguration
	customHeaders?: Record<string, string>
}

export interface FrappeConfig {
	url: string
	tokenParams?: TokenParams
	siteName?: string
	app: FrappeApp
	auth: FrappeAuth
	db: FrappeDB
	call: FrappeCall
	file: FrappeFileUpload
	socket?: Socket
	enableSocket: boolean
	socketPort?: string
	swrConfig: SWRConfiguration
	cache: SWRCache
	mutate: GlobalMutator
	preload: <Data>(key: string, fetcher: () => Promise<Data>) => void
}
