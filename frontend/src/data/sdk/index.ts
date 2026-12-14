// frappe-vue-sdk, copied here for now. It moves to the framework's UI package
// (`@framework/ui`, apps/frappe/ui) once it settles; import it through `@/data`.
export {
	FrappeVue,
	FrappeContextKey,
	createFrappe,
	provideFrappe,
	useFrappe,
} from './context'
export { useSWR } from './cache/useSWR'
export { clearPersisted } from './cache/persist'
export { useSWRConfig } from './cache'
export type { QueryKey } from './cache/keys'
export { getAuthorizationHeader } from './token'
export { getSocketURL } from './socket'
export { useFrappeAuth } from './composables/auth'
export {
	useFrappeGetDoc,
	useFrappePrefetchDoc,
	useFrappeGetDocList,
	useFrappePrefetchDocList,
	useFrappeGetDocCount,
	useFrappePrefetchDocCount,
	useFrappeCreateDoc,
	useFrappeUpdateDoc,
	useFrappeDeleteDoc,
} from './composables/db'
export {
	useFrappeGetCall,
	useFrappePrefetchCall,
	useFrappePostCall,
	useFrappePutCall,
	useFrappeDeleteCall,
} from './composables/call'
export { useFrappeMutation, type MutationOptions } from './composables/mutation'
export {
	useFrappeInfiniteCall,
	type InfiniteOptions,
} from './composables/infinite'
export {
	frappeQuery,
	useFrappeQuery,
	prefetch,
	useFrappeCache,
	type FrappeQueryOptions,
} from './composables/query'
export {
	useFrappeFileUpload,
	type FrappeFileUploadResponse,
} from './composables/file'
export { useSearch, type SearchResult } from './composables/search'
export {
	useFrappeEventListener,
	useFrappeDocumentEventListener,
	useFrappeDocTypeEventListener,
	type ViewerEventData,
	type DocumentUpdateEventData,
	type DocTypeListUpdateEventData,
	joinRoom,
} from './composables/realtime'
export {
	getRequestURL,
	getDocListQueryString,
	encodeQueryData,
} from './composables/utils'
export type {
	FrappeConfig,
	FrappeError,
	FrappeVueOptions,
	GlobalMutator,
	Key,
	KeyedMutator,
	MutatorOptions,
	SWRConfiguration,
	SWRResponse,
	TokenGetter,
	TokenParams,
} from './types'
export type {
	Filter,
	FrappeDoc,
	GetDocListArgs,
} from 'frappe-js-sdk/lib/db/types'
export type { FileArgs } from 'frappe-js-sdk/lib/file/types'
export type {
	AuthCredentials,
	AuthResponse,
	OTPCredentials,
	UserPassCredentials,
} from 'frappe-js-sdk/lib/auth/types'
