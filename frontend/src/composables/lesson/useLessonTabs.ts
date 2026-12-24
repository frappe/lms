import { computed, nextTick, reactive, ref, watch } from 'vue'
import type { Ref } from 'vue'
import { useFrappeGetCall } from '@/data'
import { highlightText } from '@/utils'
import { completesByItsWork } from '@/utils/lessonKind'
import type { Note, Notes as NotesResource } from '@/types'
import type { LessonPayload } from './types'

interface TabSources {
	lessonData: Ref<LessonPayload | undefined>
	user: { data?: unknown }
	isAdmin: Ref<boolean>
	zenModeEnabled: Ref<boolean>
}

/** The Notes and Community tabs under a lesson, and the notes they read. */
export function useLessonTabs({
	lessonData,
	user,
	isAdmin,
	zenModeEnabled,
}: TabSources) {
	const allowDiscussions = ref(false)
	const hasQuiz = ref(false)
	const currentTab = ref<string | undefined>(undefined)
	// The LessonTabs panel, which scrolls itself into view.
	const discussionsContainer = ref<{
		scrollIntoView: (options: ScrollIntoViewOptions) => void
	} | null>(null)

	// A lesson of an AI course is a conversation or an exercise in itself: no discussions, no notes.
	const isSelfContained = computed(() =>
		completesByItsWork(lessonData.value?.icon)
	)
	// The learners of this course and the people who run it, as can_participate
	// allows: previewing a lesson is not joining its community.
	const canUseDiscussions = computed(
		() =>
			!isSelfContained.value &&
			Boolean(lessonData.value?.membership || isAdmin.value)
	)
	const showDiscussions = computed(
		() => allowDiscussions.value && canUseDiscussions.value
	)
	// Notes belong to an enrolment: a learner previewing a lesson has none to keep.
	const canReadNotes = computed(
		() => !isSelfContained.value && Boolean(lessonData.value?.membership)
	)
	const canCreateNotes = computed(() => Boolean(lessonData.value?.membership))

	// The lesson whose notes are shown, set by updateNotes once the learner may read them.
	const notesLesson = ref<string | null>(null)
	const notesCall = useFrappeGetCall<{ message: Note[] }>(
		() =>
			notesLesson.value
				? 'lms.lms.doctype.lms_lesson_note.lms_lesson_note.get_notes'
				: null,
		() => ({ lesson: notesLesson.value }),
		undefined,
		{
			onSuccess({ message }) {
				message.forEach((note) => setTimeout(() => highlightText(note), 500))
			},
		}
	)
	// The shape Notes and InlineLessonMenu read.
	const notes: NotesResource = reactive({
		data: computed(() => notesCall.data.value?.message ?? null),
		reload: () => notesCall.mutate(),
	})

	const updateNotes = () => {
		if (!user.data || !canReadNotes.value) return
		const name = lessonData.value?.name ?? null
		if (notesLesson.value === name) notesCall.mutate()
		else notesLesson.value = name
	}

	// Discussions stay off beside a quiz and in Zen mode.
	const checkIfDiscussionsAllowed = () => {
		hasQuiz.value = false
		if (lessonData.value?.content) {
			try {
				hasQuiz.value = Boolean(
					JSON.parse(lessonData.value.content)?.blocks?.some(
						(block: { type: string }) => block.type === 'quiz'
					)
				)
			} catch {
				// legacy markdown lessons
			}
		}
		allowDiscussions.value = !hasQuiz.value && !zenModeEnabled.value
	}

	const syncWithZenMode = () => {
		allowDiscussions.value = !zenModeEnabled.value && !hasQuiz.value
	}

	const showDiscussionsInZenMode = () => {
		if (allowDiscussions.value) {
			allowDiscussions.value = false
			return
		}
		allowDiscussions.value = true
		currentTab.value = 'Community'
		nextTick(() =>
			discussionsContainer.value?.scrollIntoView({
				behavior: 'smooth',
				block: 'center',
				inline: 'nearest',
			})
		)
	}

	// Built from the current lesson, not pushed on each change: a page opened
	// straight on a quiz lesson never flips allowDiscussions, so pushed tabs never
	// appeared, and tabs pushed on an earlier lesson stayed after moving on.
	const tabs = computed(() => [
		// Notes need an enrolment (see canReadNotes); admins don't keep them.
		...(!isAdmin.value && canReadNotes.value
			? [{ label: __('Notes'), value: 'Notes' }]
			: []),
		...(showDiscussions.value
			? [{ label: __('Community'), value: 'Community' }]
			: []),
	])

	watch(
		tabs,
		(options) => {
			if (!options.some((tab) => tab.value === currentTab.value))
				currentTab.value = options[0]?.value
		},
		{ immediate: true }
	)

	return {
		allowDiscussions,
		canUseDiscussions,
		canCreateNotes,
		currentTab,
		discussionsContainer,
		notes,
		tabs,
		showDiscussions,
		updateNotes,
		checkIfDiscussionsAllowed,
		syncWithZenMode,
		showDiscussionsInZenMode,
	}
}
