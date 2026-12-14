import { computed, ref } from 'vue'
import type {
	AuthCredentials,
	AuthResponse,
} from 'frappe-js-sdk/lib/auth/types'
import { useFrappe } from '../context'
import { clearPersisted } from '../cache/persist'
import { useSWR } from '../cache/useSWR'
import type { SWRConfiguration } from '../types'
import { readUserCookie } from './utils'

/**
 * The logged-in user plus login/logout. With token auth the user is always
 * fetched; with cookies only when the `user_id` cookie names a user.
 */
export function useFrappeAuth(options?: SWRConfiguration<string | null>) {
	const { url, auth, tokenParams, cache } = useFrappe()
	const useToken = Boolean(tokenParams?.useToken)
	const userID = ref<string | null | undefined>(
		useToken ? null : readUserCookie(),
	)

	const getUserCookie = () => {
		userID.value = readUserCookie()
	}

	const {
		data: currentUser,
		error,
		isLoading,
		isValidating,
		mutate: updateCurrentUser,
	} = useSWR<string | null>(
		() =>
			useToken || userID.value
				? `${url}/api/method/frappe.auth.get_logged_user`
				: null,
		() => auth.getLoggedInUser(),
		{
			onError: () => {
				userID.value = null
			},
			shouldRetryOnError: false,
			revalidateOnFocus: false,
			...options,
		},
	)

	const login = async (credentials: AuthCredentials): Promise<AuthResponse> => {
		const response = await auth.loginWithUsernamePassword(credentials)
		getUserCookie()
		return response
	}

	const logout = async () => {
		await auth.logout()
		await clearPersisted()
		await updateCurrentUser(null, { revalidate: false })
		userID.value = null
		// The next user on this tab must not see this one's data.
		cache.clear()
	}

	return {
		currentUser,
		isLoading: computed(() => userID.value === undefined || isLoading.value),
		isValidating,
		error,
		login,
		logout,
		updateCurrentUser,
		getUserCookie,
	}
}
