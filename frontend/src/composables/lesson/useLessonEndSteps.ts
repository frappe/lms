import { computed, onBeforeUnmount, onMounted, watch } from 'vue'
import type { Ref } from 'vue'
import type { Socket } from 'socket.io-client'
import { useCourseEndSteps } from '@/composables/useCourseEndSteps'
import { completesByItsWork } from '@/utils/lessonKind'
import type { LessonProps, OutlineChapter } from './types'

interface EndStepSources {
	outlineLessons: () => NonNullable<OutlineChapter['lessons']>
	lessonProgress: Ref<number>
	user: { data?: { name?: string } | null }
	socket: Socket
}

/** An AI course closes with steps in the lesson sidebar; the last lesson points to one that waits. */
export function useLessonEndSteps(
	props: LessonProps,
	{ outlineLessons, lessonProgress, user, socket }: EndStepSources
) {
	const endSteps = useCourseEndSteps(() => props.courseName)
	const isAICourse = computed(() =>
		outlineLessons().some((row) => completesByItsWork(row.icon))
	)
	watch(
		[isAICourse, lessonProgress, () => user.data?.name],
		([ai, , member]) => {
			if (ai && member) endSteps.load()
		},
		{ immediate: true }
	)
	const endStepDue = computed(
		() => isAICourse.value && endSteps.stepsDue.value > 0
	)
	// Names every step that waits on the learner, so taking one never reads as the last.
	const endStepNotice = computed(() => {
		const passMark = endSteps.summary.value?.passing_score
		if (!endSteps.scoreShort.value)
			return __('One step left. Confirm you understand.')
		if (!endSteps.acknowledgementDue.value)
			return __('One step left. Score {0}% or more.').format(passMark)
		return __('Two steps left. Score {0}%, then confirm.').format(passMark)
	})

	// The page follows results, not the sidebar: on a phone the sidebar's sheet is closed.
	let stopFollowingResults: (() => void) | undefined
	onMounted(() => {
		stopFollowingResults = endSteps.followResults(
			socket,
			() => isAICourse.value && Boolean(user.data?.name)
		)
	})
	onBeforeUnmount(() => stopFollowingResults?.())

	return { endStepDue, endStepNotice }
}
