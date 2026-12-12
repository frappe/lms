<template>
	<div class="p-3 h-full">
		<ListSkeleton
			v-if="outline.loading && !outline.data"
			icon
			:rows="skeletonRows"
		/>
		<Draggable
			v-else
			:list="outline.data"
			:disabled="!allowEdit || chapterRenaming"
			item-key="name"
			group="chapters"
			v-bind="outlineDragOptions"
			@end="updateChapterOrder"
		>
			<template #item="{ element: chapter }">
				<div class="chapter-item">
					<ChapterRow
						:chapter="chapter"
						:courseName="courseName"
						:allowEdit="allowEdit"
						:inlineSelect="inlineSelect"
						:editorLinks="editorLinks"
						:selectedLessonNumber="selectedLessonNumber"
						:withProgress="getProgress"
						@select-lesson="(payload) => emit('select-lesson', payload)"
						@edit-chapter="openChapterForm"
						@rename-chapter="renameChapter"
						@renaming-change="(v) => (chapterRenaming = v)"
						@delete-chapter="trashChapter"
						@delete-lesson="
							({ lesson, chapter: chapterName }) =>
								trashLesson(lesson, chapterName)
						"
						@move-lesson="updateOutline"
						@create-lesson="({ chapter }) => emit('add-lesson', { chapter })"
					/>
				</div>
			</template>
		</Draggable>
	</div>
</template>

<script setup lang="ts">
import { createResource, dialog, toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import type { FrappeError } from '@/data'
import { resourceErrorMessage, submitResource } from '@/utils/resource'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Draggable from 'vuedraggable'

import ChapterRow from '@/components/ChapterRow.vue'
import ListSkeleton from '@/components/Skeletons/ListSkeleton.vue'
import { studentViewMode } from '@/composables/useStudentView'
import { openFormRoute } from '@/composables/useFormRoute'
import type { OutlineChapter, OutlineLesson, Resource } from '@/types'
import { outlineDragOptions } from '@/utils/courseOutline'

interface DraggableEvent {
	item: { __draggable_context: { element: OutlineChapter | OutlineLesson } }
	from: { dataset: { chapter: string } }
	to: { dataset: { chapter: string } }
	newIndex: number
}

const router = useRouter()
const route = useRoute()
// True while a ChapterRow is in inline-rename mode; locks chapter drag.
const chapterRenaming = ref<boolean>(false)

const emit = defineEmits<{
	'select-lesson': [{ chapterNumber: string; lessonNumber: string }]
	// Keyed delete signals so the parent can match the open lesson precisely. The
	// name is carried per emit (no shared slot), so concurrent deletes can't name
	// the wrong doc and an unrelated reload can't consume the signal.
	'lesson-deleted': [{ lesson: string }]
	'chapter-deleted': [{ chapter: string }]
	// The parent opens a draft lesson; nothing is created until it has a title.
	'add-lesson': [{ chapter: OutlineChapter }]
}>()

const props = withDefaults(
	defineProps<{
		courseName: string
		allowEdit?: boolean
		getProgress?: boolean
		inlineSelect?: boolean
		editorLinks?: boolean
		selectedLessonNumber?: string
		/** Rows to hold while the outline loads: chapters plus the open one's lessons. */
		skeletonRows?: number
	}>(),
	{
		allowEdit: false,
		getProgress: false,
		inlineSelect: false,
		editorLinks: false,
		selectedLessonNumber: '',
		skeletonRows: 8,
	}
)

defineExpose({ openChapterForm })

const studentView = computed(() => studentViewMode(route.query.studentView))

// shortcut: stays a frappe-ui resource, one instance with CourseEditor's and the one ChapterForm reloads, until those move to the SDK.
const outline = createResource({
	url: 'lms.lms.doctype.course_chapter.course_chapter.get_course_outline',
	method: 'GET',
	// The editors reload ['course_outline', name]; only a student view gets its own.
	cache: studentView.value
		? ['course_outline', props.courseName, studentView.value]
		: ['course_outline', props.courseName],
	makeParams() {
		return {
			course: props.courseName,
			progress: props.getProgress,
			student_view: studentView.value,
		}
	},
	auto: Boolean(props.courseName),
}) as Resource<OutlineChapter[] | null>

watch([() => props.courseName, () => props.getProgress, studentView], () => {
	if (props.courseName) outline.reload()
})

const { call } = useFrappe()

const toastError = (err: FrappeError) =>
	toast.error(resourceErrorMessage(err, __('Error')))

function changeOutline(
	method: string,
	params: Record<string, unknown>,
	done: string,
	handlers: {
		onSuccess?: () => void
		onError?: (err: FrappeError) => void
	} = {}
) {
	return submitResource(
		() => call.post(`lms.lms.lessons.editing.${method}`, params),
		{
			onSuccess() {
				outline.reload()
				toast.success(done)
				handlers.onSuccess?.()
			},
			onError: handlers.onError,
		}
	)
}

function renameChapter({
	chapter,
	title,
}: {
	chapter: OutlineChapter
	title: string
}) {
	changeOutline(
		'upsert_chapter',
		{
			name: chapter.name,
			title,
			course: props.courseName,
			is_scorm_package: chapter.is_scorm_package ?? 0,
			scorm_package: chapter.scorm_package ?? null,
		},
		__('Chapter renamed successfully'),
		{
			onError(err) {
				outline.reload()
				toastError(err)
			},
		}
	)
}

function trashLesson(lessonName: string, chapterName: string) {
	dialog.confirm({
		title: __('Delete this lesson?'),
		message: __(
			'Deleting this lesson will permanently remove it from the course. This action cannot be undone. Are you sure you want to continue?'
		),
		actions: [
			{
				label: __('Delete'),
				theme: 'red',
				variant: 'solid',
				onClick({ close }) {
					// onSuccess closes over this lessonName, so the editor is told exactly
					// which lesson went, even on concurrent deletes.
					changeOutline(
						'delete_lesson',
						{ lesson: lessonName, chapter: chapterName },
						__('Lesson deleted successfully'),
						{
							onSuccess: () => emit('lesson-deleted', { lesson: lessonName }),
							onError: toastError,
						}
					)
					close()
				},
			},
		],
	})
}

function trashChapter(chapterName: string) {
	dialog.confirm({
		title: __('Delete this chapter?'),
		message: __(
			'Deleting this chapter will also delete all its lessons and permanently remove it from the course. This action cannot be undone. Are you sure you want to continue?'
		),
		actions: [
			{
				label: __('Delete'),
				theme: 'red',
				variant: 'solid',
				onClick({ close }) {
					changeOutline(
						'delete_chapter',
						{ chapter: chapterName },
						__('Chapter deleted successfully'),
						{
							onSuccess: () =>
								emit('chapter-deleted', { chapter: chapterName }),
							onError: toastError,
						}
					)
					close()
				},
			},
		],
	})
}

// openFormRoute, not a bare router.push: it stamps the history entry so the
// form's own back/Escape pops that one entry instead of replacing to the parent
// and leaving a duplicate behind.
//
// route.hash and route.query travel with it because CourseDetail reads its
// active tab off the hash and CourseEditor reads the open lesson off the query
// (design doc C2). Dropping either would reset the page behind the open form.
function openChapterForm(chapter: OutlineChapter | null = null) {
	openFormRoute(router, {
		name: 'ChapterForm',
		params: {
			courseName: props.courseName,
			chapterName: chapter?.name ?? 'new',
		},
		hash: route.hash,
		query: { ...route.query },
	})
}

function updateOutline(e: DraggableEvent) {
	changeOutline(
		'update_lesson_index',
		{
			lesson: e.item.__draggable_context.element.name,
			sourceChapter: e.from.dataset.chapter,
			targetChapter: e.to.dataset.chapter,
			idx: e.newIndex,
		},
		__('Lesson moved successfully')
	)
}

function updateChapterOrder(e: DraggableEvent) {
	changeOutline(
		'update_chapter_index',
		{
			chapter: e.item.__draggable_context.element.name,
			course: props.courseName,
			idx: e.newIndex,
		},
		__('Chapter moved successfully')
	)
}
</script>
