import {
	computed,
	onMounted,
	onUnmounted,
	reactive,
	type ComputedRef,
} from 'vue'

/** Tailwind's `sm`. The one place the phone/desktop cutoff is written down. */
export const MOBILE_BREAKPOINT = 640
/** Tailwind's `lg`: below it a side panel beside the content is too cramped. */
export const COMPACT_BREAKPOINT = 1024

export interface ScreenSize {
	width: number
	height: number
}

export function useScreenSize(): {
	size: ScreenSize
	isMobile: ComputedRef<boolean>
	isCompact: ComputedRef<boolean>
} {
	const size = reactive<ScreenSize>({
		width: window.innerWidth,
		height: window.innerHeight,
	})

	const isMobile = computed(() => size.width < MOBILE_BREAKPOINT)
	const isCompact = computed(() => size.width < COMPACT_BREAKPOINT)

	const onResize = (): void => {
		size.width = window.innerWidth
		size.height = window.innerHeight
	}

	onMounted(() => {
		window.addEventListener('resize', onResize)
	})

	onUnmounted(() => {
		window.removeEventListener('resize', onResize)
	})

	return {
		size,
		isMobile,
		isCompact,
	}
}
