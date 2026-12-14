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
import { dialog, toast } from 'frappe-ui'
import { useFrappe, useFrappeQuery, useFrappeMutation } from '@/data'
import { OUTLINE_METHOD, courseOutlineQuery } from '@/data/queries/courses'
import type { FrappeError } from '@/data'
import { resourceErrorMessage } from '@/utils/resource'
import { computed, reactive, ref, toValue } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Draggable from 'vuedraggable'

import ChapterRow from '@/components/ChapterRow.vue'
import ListSkeleton from '@/components/Skeletons/ListSkeleton.vue'
import { studentViewMode } from '@/composables/useStudentView'
import { openFormRoute } from '@/composables/useFormRoute'
import type { OutlineChapter, OutlineLesson } from '@/types'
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

const outlineQuery = courseOutlineQuery(() => props.courseName, {
	progress: () => props.getProgress,
	studentView,
})
const outlineCall = useFrappeQuery(outlineQuery)
const outline = reactive({
	data: computed(
		() => (outlineCall.data.value?.message as OutlineChapter[]) ?? null
	),
	loading: outlineCall.isValidating,
})

const { call } = useFrappe()

const toastError = (err: FrappeError) =>
	toast.error(resourceErrorMessage(err, __('Error')))

const outlineChange = useFrappeMutation({
	run: ({ method, params }: { method: string; params: object }) =>
		call.post(`lms.lms.lessons.editing.${method}`, params),
	onSuccess() {
		outlineCall.mutate()
	},
})

// Only the title changes, so it shows at once; a failed save puts the old one back.
const chapterRename = useFrappeMutation({
	method: 'lms.lms.lessons.editing.upsert_chapter',
	// Other outline reads of this course (the lesson sidebar's) show the title too.
	refreshes: () => [[OUTLINE_METHOD, { course: props.courseName }]],
	optimistic: {
		key: () => toValue(outlineQuery.key),
		update: (old: { message: OutlineChapter[] } | undefined, vars) =>
			old && {
				message: old.message.map((chapter) =>
					chapter.name === vars.name
						? { ...chapter, title: vars.title }
						: chapter
				),
			},
	},
})

function changeOutline(
	method: string,
	params: Record<string, unknown>,
	done: string,
	handlers: {
		onSuccess?: () => void
		onError?: (err: FrappeError) => void
	} = {}
) {
	return outlineChange.run(
		{ method, params },
		{
			onSuccess() {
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
	chapterRename.run(
		{
			name: chapter.name,
			title,
			course: props.courseName,
			is_scorm_package: chapter.is_scorm_package ?? 0,
			scorm_package: chapter.scorm_package ?? null,
		},
		{
			onSuccess: () => toast.success(__('Chapter renamed successfully')),
			onError: toastError,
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
