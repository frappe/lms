import { defineStore } from 'pinia'
import { computed, reactive } from 'vue'
import { until } from '@vueuse/core'
import { useFrappeGetCall } from '@/data'
import type { FrappeError } from '@/data'
import type { SessionUser } from '@/types'

type UserInfo = NonNullable<SessionUser['data']>

const USER_INFO = 'lms.lms.users.session.get_user_info'

/** The signed-in user the `user_id` cookie names; null for a guest. */
export function getCookieUser(): string | null {
	const cookies = new URLSearchParams(document.cookie.split('; ').join('&'))
	const user = cookies.get('user_id')
	return user && user !== 'Guest' ? user : null
}

export const usersStore = defineStore('lms-users', () => {
	// get_user_info is not open to guests, so a guest never asks.
	const info = useFrappeGetCall<{ message: UserInfo }>(
		() => (getCookieUser() ? USER_INFO : null),
		undefined,
		undefined,
		{
			onError(error: FrappeError) {
				if (error?.exc_type === 'AuthenticationError') {
					window.location.href = '/login'
				}
			},
		}
	)

	const userResource = reactive({
		data: computed(() => info.data.value?.message ?? null),
		isLoading: info.isLoading,
		error: info.error,
		mutate: info.mutate,
		/** Resolves once the user has loaded; rejects if loading failed. */
		async whenLoaded(): Promise<UserInfo | null> {
			await until(info.isValidating).toBe(false)
			if (info.error.value) throw info.error.value
			return userResource.data
		},
	})

	return { userResource }
})
