import { reactive } from 'vue'
import type { LocationQueryRaw } from 'vue-router'

type Direction = 'prev' | 'next'

/**
 * The open lesson's Previous and Next, for a block that ends with its own. A block is its own
 * Vue app, so it reads this instead of an inject. `offered` is set only while the lesson page
 * shows no buttons under its content, so a block never repeats them.
 */
export const lessonNav = reactive({
	offered: false,
	hasPrev: false,
	hasNext: false,
	nextLocked: false,
	courseName: '',
	courseQuery: undefined as LocationQueryRaw | undefined,
	go: (_direction: Direction): void => {},
	toCourse: (): void => {},
})
