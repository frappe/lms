import { defineStore } from 'pinia'
import { computed, reactive, ref } from 'vue'
import { until } from '@vueuse/core'
import { useFrappeGetCall } from '@/data'
import type { SWRResponse } from '@/data'

export const useSettings = defineStore('settings', () => {
	const isSettingsOpen = ref(false)
	const isCommandPaletteOpen = ref(false)
	const activeTab = ref<string | null>(null)
	// The field a caller opened settings for. The tab it lives on takes it,
	// clears it, and has SettingsFields scroll to it and flash it.
	const focusField = ref<string | null>(null)

	// Settings is the desktop dialog and has no route of its own, so it is
	// mounted only inside the desktop sidebar's UserDropdown. On a phone nothing
	// is listening to isSettingsOpen at all, and callers need to know that rather
	// than flip a flag into the void. Settings.vue owns this.
	const isSettingsMounted = ref(false)

	const settingsCall = useFrappeGetCall(
		'lms.lms.doctype.lms_settings.lms_settings.get_public_settings',
		undefined,
		undefined,
		{ persist: true }
	)
	const settings = reactive({
		data: computed(() => settingsCall.data.value?.message ?? null),
		isLoading: settingsCall.isLoading,
		mutate: settingsCall.mutate,
		/** Resolves with the settings once the fetch in flight answers. */
		async whenLoaded() {
			await until(settingsCall.isValidating).toBe(false)
			if (settingsCall.error.value) throw settingsCall.error.value
			return settings.data
		},
	})

	// Waits for an answer, not for isValidating: a key that has just turned on
	// fetches on the next tick, so isValidating is still false right after.
	const answered = (call: SWRResponse<unknown>) =>
		until(
			() =>
				call.data.value !== undefined || call.error.value !== undefined
		).toBe(true)

	// Fetched on first ask only: a phone never shows the sidebar.
	const sidebarWanted = ref(false)
	const sidebarCall = useFrappeGetCall(
		() =>
			sidebarWanted.value ? 'lms.lms.sidebar.get_sidebar_settings' : null,
		undefined,
		undefined,
		{ persist: true }
	)
	const sidebarSettings = reactive({
		data: computed(() => sidebarCall.data.value?.message ?? null),
		isLoading: sidebarCall.isLoading,
	})

	async function loadSidebarSettings(force = false) {
		const asked = sidebarWanted.value
		sidebarWanted.value = true
		if (force && asked) await sidebarCall.mutate()
		else await answered(sidebarCall)
		return sidebarSettings.data
	}

	const programsWanted = ref(false)
	const programsCall = useFrappeGetCall(() =>
		programsWanted.value
			? 'lms.lms.doctype.lms_program.lms_program.get_programs'
			: null
	)
	const programs = reactive({
		data: computed(() => programsCall.data.value?.message ?? null),
	})

	/** Fetches the programs, again on every call after the first. */
	async function loadPrograms() {
		const asked = programsWanted.value
		programsWanted.value = true
		if (asked) await programsCall.mutate()
		else await answered(programsCall)
		return programs.data
	}

	return {
		activeTab,
		focusField,
		isSettingsOpen,
		isSettingsMounted,
		isCommandPaletteOpen,
		programs,
		loadPrograms,
		settings,
		sidebarSettings,
		loadSidebarSettings,
	}
})
