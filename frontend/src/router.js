import { createRouter, createWebHistory } from 'vue-router'
import { useFrappe } from './data'
import { usersStore } from './stores/user'
import { sessionStore } from './stores/session'
import { useSettings } from './stores/settings'
import { getLmsBasePath, getLmsRoute } from './utils/basePath'
import { redirectToLogin } from './utils/login'
import { routes } from './routes'

// Run the fresh-site-admin setup check at most once per app load.
let setupChecked = false

// Learning's setup page, or the desk wizard while the site itself is not set up yet.
async function setupRoute(developerMode) {
	const { message: state } = await useFrappe().call.get(
		'lms.lms.onboarding.get_setup_state'
	)
	if (!state?.needs_setup) return null
	// A developer's own site skips the questions and the desk wizard, never the password.
	if (developerMode) return state.needs_password ? { name: 'Setup' } : null
	if (state.setup_url) {
		window.location.href = state.setup_url
		return false
	}
	return { name: 'Setup' }
}

let router = createRouter({
	history: createWebHistory(`/${getLmsBasePath()}`),
	routes,
})

export async function guardNavigation(to, from, next) {
	// Query- or hash-only navigations stay on the page already passed the checks
	// below. `from.name` must be set, or the initial navigation (from
	// START_LOCATION) to an unnamed route would skip the checks entirely.
	if (from.name && to.name === from.name && to.path === from.path) {
		return next()
	}

	const { userResource } = usersStore()
	let { isLoggedIn } = sessionStore()
	const { settings } = useSettings()

	try {
		if (isLoggedIn) {
			await userResource.whenLoaded()
		}
	} catch (error) {
		isLoggedIn = false
	}

	if (!isLoggedIn) {
		if (to.meta.requiresLogin) {
			redirectToLogin(getLmsRoute(to.fullPath))
			return next(false)
		}
		if (to.name == 'Home') router.push({ name: 'Courses' })

		await settings.whenLoaded()
		if (!settings.data.allow_guest_access) {
			redirectToLogin(getLmsRoute(to.fullPath))
			return next(false)
		}
	}

	if (to.name === 'Setup' && !userResource.data?.can_manage_settings) {
		return next({ name: 'Home' })
	}

	if (
		isLoggedIn &&
		!setupChecked &&
		to.name !== 'Setup' &&
		userResource.data?.can_manage_settings
	) {
		try {
			const target = await setupRoute(userResource.data?.developer_mode)
			setupChecked = true
			if (target === false) return next(false)
			if (target) return next(target)
		} catch (_) {
			// Fail open for this navigation; the next one asks again.
		}
	}

	return next()
}

router.beforeEach(guardNavigation)

export default router
