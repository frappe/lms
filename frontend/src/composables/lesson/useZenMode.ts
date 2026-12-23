import { onBeforeUnmount, onMounted, ref } from 'vue'
import type { Ref } from 'vue'

type VendorFullscreen = HTMLElement & { webkitRequestFullscreen?: () => void }

/** Zen mode is fullscreen on the lesson container. */
export function useZenMode(
	container: Ref<HTMLElement | null>,
	onChange: () => void
) {
	const zenModeEnabled = ref(false)

	const syncWithFullscreen = () => {
		zenModeEnabled.value = Boolean(document.fullscreenElement)
		onChange()
	}

	const goFullScreen = (): void => {
		const element = container.value as VendorFullscreen | null
		if (element?.requestFullscreen) element.requestFullscreen()
		else element?.webkitRequestFullscreen?.()
	}

	onMounted(() =>
		document.addEventListener('fullscreenchange', syncWithFullscreen)
	)
	onBeforeUnmount(() =>
		document.removeEventListener('fullscreenchange', syncWithFullscreen)
	)

	return { zenModeEnabled, goFullScreen }
}
