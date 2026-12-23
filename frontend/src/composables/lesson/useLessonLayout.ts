import { computed } from 'vue'
import type { Ref } from 'vue'
import { completesByItsWork } from '@/utils/lessonKind'
import type { LessonPayload } from './types'

/** How the lesson fills the page: an AI lesson is laid out as a skill's step was. */
export function useLessonLayout(
	lessonData: Ref<LessonPayload | undefined>,
	zenModeEnabled: Ref<boolean>
) {
	const icon = computed(() => lessonData.value?.icon)
	const isAILesson = computed(() => completesByItsWork(icon.value))
	// Lumi and a role-play fill the page under their own strip.
	const fillsPage = computed(() =>
		['icon-lumi', 'icon-roleplay'].includes(icon.value)
	)
	// Finish says how it went in its own heading.
	const hidesTitle = computed(
		() => fillsPage.value || icon.value === 'icon-finish'
	)
	// A scenario or the Finish reads in one narrow column. A check is a quiz,
	// as wide as a quiz in any other lesson.
	const narrowColumn = computed(
		() =>
			isAILesson.value &&
			!fillsPage.value &&
			icon.value !== 'icon-check' &&
			!zenModeEnabled.value
	)
	// In Zen mode the bar over a lesson that fills the page is all that sits above it, so the
	// lesson takes the rest of the screen and its message box stays in view.
	const zenFillStyle = computed(() =>
		zenModeEnabled.value && fillsPage.value
			? { '--sticky-stack-h': '3.25rem' }
			: undefined
	)
	return { isAILesson, fillsPage, hidesTitle, narrowColumn, zenFillStyle }
}
