import { defineStore } from 'pinia'
import { getCookieUser } from './user'
import { forgetContinuePanelClosed } from '@/utils/continuePanel'
import { computed, reactive, ref } from 'vue'
import {
	clearPersisted,
	resetPermissions,
	useFrappe,
	useFrappeGetCall,
} from '@/data'

export const sessionStore = defineStore('lms-session', () => {
	const brand = reactive<{ name?: string; logo?: string; favicon?: string }>({})
	const { call } = useFrappe()

	// A first visit carries no user_id cookie at all, and is a guest too.
	const user = ref(getCookieUser())
	const isLoggedIn = computed(() => !!user.value)

	async function logout() {
		await call.post('logout')
		await clearPersisted()
		resetPermissions()
		user.value = null
		// A closed continue-your-course panel comes back on the next sign-in.
		forgetContinuePanelClosed()
		window.location.reload()
	}

	const brandingCall = useFrappeGetCall(
		'lms.lms.branding.get_branding',
		undefined,
		undefined,
		{
			persist: true,
			onSuccess({ message }) {
				brand.name = message.app_name
				brand.logo = message.app_logo
				brand.favicon =
					message.favicon?.file_url ||
					'/assets/lms/frontend/learning.svg'
			},
		}
	)
	const branding = reactive({
		data: computed(() => brandingCall.data.value?.message ?? null),
		isLoading: brandingCall.isLoading,
		mutate: brandingCall.mutate,
	})

	return {
		user,
		isLoggedIn,
		logout,
		brand,
		branding,
	}
})
