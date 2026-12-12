import type { UnwrapNestedRefs } from 'vue'
import type { FrappeError, SWRResponse } from '@/data'
import type { SessionUser } from '@/types'

type UserInfo = NonNullable<SessionUser['data']>

export declare function getCookieUser(): string | null

export declare function usersStore(): {
	userResource: UnwrapNestedRefs<
		Omit<SWRResponse<{ message: UserInfo }>, 'data' | 'isValidating'>
	> & {
		data: UserInfo | null
		error: FrappeError | undefined
		whenLoaded(): Promise<UserInfo | null>
	}
}
