import { defineStore } from 'pinia'
import { ref } from 'vue'
import { createResource } from 'frappe-ui'

export const useSettings = defineStore('settings', () => {
	const isSettingsOpen = ref(false)
	const isCommandPaletteOpen = ref(false)
	const activeTab = ref(null)
	// The field a caller opened settings for. The tab it lives on takes it,
	// clears it, and has SettingsFields scroll to it and flash it.
	const focusField = ref(null)

	// Settings is the desktop dialog and has no route of its own, so it is
	// mounted only inside the desktop sidebar's UserDropdown. On a phone nothing
	// is listening to isSettingsOpen at all, and callers need to know that rather
	// than flip a flag into the void. Settings.vue owns this.
	const isSettingsMounted = ref(false)

	const settings = createResource({
		url: 'lms.lms.doctype.lms_settings.lms_settings.get_public_settings',
		method: 'GET',
		auto: true,
		cache: 'LMS Settings',
	})

	const sidebarSettings = createResource({
		url: 'lms.lms.sidebar.get_sidebar_settings',
		method: 'GET',
		cache: 'Sidebar Settings',
		auto: false,
	})

	function loadSidebarSettings(force = false) {
		if (force) return sidebarSettings.reload()
		if (sidebarSettings.data) return Promise.resolve(sidebarSettings.data)
		if (sidebarSettings.loading) return sidebarSettings.promise
		return sidebarSettings.reload()
	}

	const programs = createResource({
		url: 'lms.lms.doctype.lms_program.lms_program.get_programs',
		method: 'GET',
		auto: false,
	})

	return {
		activeTab,
		focusField,
		isSettingsOpen,
		isSettingsMounted,
		isCommandPaletteOpen,
		programs,
		settings,
		sidebarSettings,
		loadSidebarSettings,
	}
})
