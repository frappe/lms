import { computed, onBeforeUnmount, onMounted, watch, watchEffect } from 'vue'
import type { Ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { lessonQuery, splitLessonNumber } from '@/data/queries/lessons'
import { prefetchQueries } from '@/directives/prefetch'
import { lessonNav } from '@/utils/lessonNav'
import { studentViewMode, studentViewQuery } from '@/composables/useStudentView'
import type { LessonPayload, LessonProps, OutlineChapter } from './types'

interface NavigationSources {
	lessonData: Ref<LessonPayload | undefined>
	outlineData: Ref<OutlineChapter[] | undefined>
	/** Called before leaving the lesson, to save the watch time. */
	beforeLeave: () => void
	/** Whether the page shows no Previous / Next under the content. */
	offersBlockNav: () => boolean
}

/**
 * Prev / Next between lessons. Every hop carries the student view flag, or
 * Prev / Next / the sidebar would drop the moderator back into their own
 * identity mid-course.
 */
export function useLessonNavigation(
	props: LessonProps,
	{ lessonData, outlineData, beforeLeave, offersBlockNav }: NavigationSources
) {
	const router = useRouter()
	const route = useRoute()
	const previewQuery = computed(() =>
		studentViewQuery(studentViewMode(route.query.studentView))
	)
	const courseRoute = computed(() => ({
		name: 'CourseDetail',
		params: { courseName: props.courseName },
		query: previewQuery.value,
	}))

	const breadcrumbs = computed(() => [
		{ label: __('Courses'), route: { name: 'Courses' } },
		{ label: lessonData.value?.course_title, route: courseRoute.value },
		{
			label: lessonData.value?.title,
			route: {
				name: 'Lesson',
				params: {
					courseName: props.courseName,
					chapterNumber: props.chapterNumber,
					lessonNumber: props.lessonNumber,
				},
				query: previewQuery.value,
			},
		},
	])

	const outlineLessons = computed(() =>
		(outlineData.value ?? []).flatMap((chapter) => chapter.lessons ?? [])
	)
	const lessonNumbers = computed(() =>
		outlineLessons.value.map((lesson) => lesson.number)
	)
	const currentIndex = computed(() =>
		lessonNumbers.value.indexOf(`${props.chapterNumber}-${props.lessonNumber}`)
	)
	const lessonTotal = computed(() => lessonNumbers.value.length)
	const lessonIndex = computed(() =>
		currentIndex.value >= 0 ? currentIndex.value + 1 : 0
	)
	const outlineReady = computed(() => Array.isArray(outlineData.value))
	const hasPrev = computed(() => currentIndex.value > 0)
	const hasNext = computed(
		() => currentIndex.value >= 0 && currentIndex.value < lessonTotal.value - 1
	)
	const isLastLesson = computed(
		() => outlineReady.value && lessonTotal.value > 0 && !hasNext.value
	)
	// A preview-locked lesson carries no content, so its kind comes from the outline.
	const lessonIcon = computed(
		() =>
			lessonData.value?.icon ?? outlineLessons.value[currentIndex.value]?.icon
	)
	const nextLessonLocked = computed(
		() => !!outlineLessons.value[currentIndex.value + 1]?.locked
	)
	// Next stays outline-independent until the outline resolves, and if it never
	// does: an errored outline would otherwise hide every forward affordance.
	const canGoNext = computed(() => {
		if (!outlineReady.value) return !!lessonData.value?.next
		return hasNext.value && !nextLessonLocked.value
	})
	// Sequential courses keep a locked Next in place, disabled, instead of hiding it.
	const isNextLocked = computed(
		() => outlineReady.value && hasNext.value && nextLessonLocked.value
	)
	const hasNextButton = computed(
		() => !!lessonData.value?.next && (canGoNext.value || isNextLocked.value)
	)

	// The header arrows of an AI lesson name the lesson they lead to.
	const prevTooltip = computed(() =>
		hasPrev.value
			? __('Previous: {0}').format(
					outlineLessons.value[currentIndex.value - 1]?.title || ''
				)
			: __('This is the first lesson')
	)
	const nextTooltip = computed(() => {
		if (isNextLocked.value)
			return __('Complete this lesson to move to the next')
		return hasNext.value
			? __('Next: {0}').format(
					outlineLessons.value[currentIndex.value + 1]?.title || ''
				)
			: __('This is the last lesson')
	})

	// The likeliest next clicks. Next waits for the outline to call it open, so a
	// locked copy of it is not what the cache holds once it unlocks.
	watch(
		[lessonData, () => outlineReady.value && canGoNext.value],
		([data, nextOpen]) => {
			const numbers = [data?.prev, nextOpen && data?.next].filter(
				Boolean
			) as string[]
			prefetchQueries(
				numbers.map((number) =>
					lessonQuery(
						props.courseName,
						...splitLessonNumber(number),
						studentViewMode(route.query.studentView)
					)
				)
			)
		}
	)

	const goToCourse = () => router.push(courseRoute.value)

	const goToLessonNumber = (
		number: string,
		{ replace = false }: { replace?: boolean } = {}
	): void => {
		beforeLeave()
		const [chapterNumber, lessonNumber] = number.split('-')
		const target = {
			name: 'Lesson',
			params: { courseName: props.courseName, chapterNumber, lessonNumber },
			query: previewQuery.value,
		}
		if (replace) router.replace(target)
		else router.push(target)
	}

	const goToCurrentLesson = () => {
		if (lessonData.value?.redirect_to)
			goToLessonNumber(lessonData.value.redirect_to, { replace: true })
	}

	const goPrev = () => {
		if (hasPrev.value)
			goToLessonNumber(lessonNumbers.value[currentIndex.value - 1])
	}

	const goNext = () => {
		// The pager is driven by the outline, so it needs the outline-derived index
		// too: canGoNext alone can be true before the outline resolves.
		if (canGoNext.value && hasNext.value)
			goToLessonNumber(lessonNumbers.value[currentIndex.value + 1])
	}

	const switchLesson = (direction: 'prev' | 'next'): void => {
		if (direction === 'next' && !canGoNext.value) return
		const target = lessonData.value?.[direction]
		if (target) goToLessonNumber(target.replace('.', '-'))
	}

	// An AI lesson's block is an app of its own: it asks for the next lesson, or a
	// lesson by its number from the Finish summary, through window events.
	const onBlockOpen = (event: Event) => {
		const number = (event as CustomEvent<string>).detail
		if (number) goToLessonNumber(number)
	}
	onMounted(() => {
		window.addEventListener('lms:lesson-next', goNext)
		window.addEventListener('lms:lesson-open', onBlockOpen)
	})
	onBeforeUnmount(() => {
		window.removeEventListener('lms:lesson-next', goNext)
		window.removeEventListener('lms:lesson-open', onBlockOpen)
		lessonNav.offered = false
	})

	// An AI lesson has no buttons under its content, so a quiz in it ends with its own.
	watchEffect(() => {
		Object.assign(lessonNav, {
			offered: offersBlockNav() && !!lessonTotal.value,
			hasPrev: !!lessonData.value?.prev,
			hasNext: hasNextButton.value,
			nextLocked: isNextLocked.value,
			courseName: props.courseName,
			courseQuery: previewQuery.value,
			go: switchLesson,
			toCourse: goToCourse,
		})
	})

	return {
		breadcrumbs,
		previewQuery,
		courseRoute,
		outlineLessons,
		lessonTotal,
		lessonIndex,
		lessonIcon,
		outlineReady,
		hasPrev,
		hasNext,
		isLastLesson,
		canGoNext,
		isNextLocked,
		hasNextButton,
		prevTooltip,
		nextTooltip,
		goToCourse,
		goToCurrentLesson,
		goPrev,
		goNext,
		switchLesson,
	}
}
