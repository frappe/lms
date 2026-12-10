import { defineStore } from 'pinia'
import { createResource } from 'frappe-ui'

export const usersStore = defineStore('lms-users', () => {
	let userResource = createResource({
		url: 'lms.lms.users.session.get_user_info',
		method: 'GET',
		onError(error) {
			if (error && error.exc_type === 'AuthenticationError') {
				window.location.href = '/login'
			}
		},
	})

	// The people a discussion may mention; reloaded per lesson or batch, so no
	// shared cache key.
	const allUsers = createResource({
		url: 'lms.lms.discussions.threads.get_mentionable_people',
		method: 'GET',
	})

	return {
		userResource,
		allUsers,
	}
})
