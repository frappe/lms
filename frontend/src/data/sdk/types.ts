import type { ComputedRef, MaybeRefOrGetter } from 'vue'
import type {
	FrappeAuth,
	FrappeCall,
	FrappeDB,
	FrappeFileUpload,
} from './client'
import type { Transport } from './transport'
import type { Socket } from 'socket.io-client'
import type { KeyInput, QueryKey } from './cache/keys'
import type { QueryCache } from './cache/store'

/** `message` is the first of `messages`, the readable server messages. */
export interface FrappeError {
	httpStatus: number
	httpStatusText: string
	/** The first of `messages`, the readable server messages. */
	message: string
	exception: string
	exc?: string
	exc_type?: string
	_server_messages?: string
	messages?: string[]
	status?: number
}

type Value = string | number | boolean | Date | null
type SingleValueFilterOperator =
	'=' | '>' | '<' | '>=' | '<=' | '<>' | 'like' | '!=' | 'Timespan'
type MultiValueFilterOperator = 'in' | 'not in' | 'between'
type FilterVar<T> = keyof T | (string & Record<never, never>)
type SingleValueFilter<T> = [FilterVar<T>, SingleValueFilterOperator, Value]
type MultiValueFilter<T> = [FilterVar<T>, MultiValueFilterOperator, Value[]]

export type Filter<T = FrappeDoc<{}>> =
	SingleValueFilter<T> | MultiValueFilter<T>

export type FrappeDoc<T> = T & {
	owner: string
	/** ISO date and time. */
	creation: string
	modified: string
	modified_by: string
	idx: number
	/** 0 - Saved, 1 - Submitted, 2 - Cancelled */
	docstatus: 0 | 1 | 2
	parent?: any
	parentfield?: any
	parenttype?: any
	name: string
}

export interface GetDocListArgs<T = any> {
	fields?: (keyof T | '*')[]
	/** Combined with AND. */
	filters?: Filter<T>[]
	/** Combined with OR. */
	orFilters?: Filter<T>[]
	limit_start?: number
	limit?: number
	orderBy?: {
		field: keyof T | (string & Record<never, never>)
		order?: 'asc' | 'desc'
	}
	groupBy?: keyof T | (string & Record<never, never>)
	asDict?: boolean
}

export interface FileArgs<T> {
	isPrivate?: boolean
	folder?: string
	file_url?: string
	doctype?: string
	docname?: string
	fieldname?: string
	/** Extra form fields sent with the file. */
	otherData?: T
}

export interface UserPassCredentials {
	username: string
	password: string
	device?: string
}

export interface OTPCredentials {
	otp: string
	tmp_id: string
	device?: string
}

export type AuthCredentials = UserPassCredentials | OTPCredentials

export interface AuthResponse {
	message?: string
	home_page?: string
	full_name?: string
	tmp_id?: string
	verification?: any
	exc_type?: string
}

export type TokenGetter = () => string | Promise<string>

export interface TokenParams {
	/** Send `Authorization: <type> <token>` on every request instead of relying on cookies. */
	useToken: boolean
	/** Called before every request (and every socket connect), so a refreshed token is picked up. */
	token?: TokenGetter
	type: 'Bearer' | 'token'
}

/** An array (`['course', name]`) or, in the old style, a string. */
export type Key = KeyInput

export type MaybeKey = MaybeRefOrGetter<Key>

export interface SWRConfiguration<Data = any> {
	refreshInterval?: number
	dedupingInterval?: number
	revalidateOnFocus?: boolean
	revalidateOnReconnect?: boolean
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
	/** `false` skips the fetch, as a null key does. */
	enabled?: MaybeRefOrGetter<boolean>
	onSuccess?: (data: Data, key: QueryKey) => void
	onError?: (err: any, key: QueryKey) => void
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

export type KeyMatcher = Key | ((key: QueryKey) => boolean)

export type GlobalMutator = <Data = any>(
	key: KeyMatcher,
	data?: MutatorData<Data>,
	opts?: MutatorOptions,
) => Promise<Data | undefined>

export interface SWRResponse<Data, Err = FrappeError> {
	data: ComputedRef<Data | undefined>
	error: ComputedRef<Err | undefined>
	/** No data yet and a fetch is running. */
	isLoading: ComputedRef<boolean>
	isFetching: ComputedRef<boolean>
	/** Same as `isFetching`, for SWR callers. */
	isValidating: ComputedRef<boolean>
	/** Fetches again, past the deduping interval. */
	refresh: () => Promise<void>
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
	/** Shows a failed save that has no `onError` of its own, e.g. as a toast. */
	onError?: (error: FrappeError) => void
}

export interface FrappeConfig {
	url: string
	tokenParams?: TokenParams
	siteName?: string
	transport: Transport
	auth: FrappeAuth
	db: FrappeDB
	call: FrappeCall
	file: FrappeFileUpload
	socket?: Socket
	enableSocket: boolean
	socketPort?: string
	swrConfig: SWRConfiguration
	cache: QueryCache
	mutate: GlobalMutator
	preload: <Data>(key: QueryKey, fetcher: () => Promise<Data>) => Promise<void>
	onError?: (error: FrappeError) => void
}

/**
 * Method path → `{ params, result }`. Empty here; an app fills it by declaration
 * merging (LMS: the generated `src/data/methods.d.ts`). Other paths stay `any`.
 */
export interface FrappeMethods {}

export type MethodPath = keyof FrappeMethods & string

type MethodEntry<M> = M extends MethodPath ? FrappeMethods[M] : never

export type MethodParams<M> =
	MethodEntry<M> extends { params: infer P } ? P : never

/** The response body, as `call.get` and `call.post` return it. */
export type MethodResponse<M> =
	MethodEntry<M> extends { result: infer R } ? { message: R } : never

/** Each param may be a ref or getter, unwrapped one level down when the call runs. */
export type RefParams<P> = { [K in keyof P]: MaybeRefOrGetter<P[K]> }

/** A literal path the app has types for is checked by the typed overload, not the `any` one. */
export type UntypedMethod<M> = M & (M extends MethodPath ? never : M)
