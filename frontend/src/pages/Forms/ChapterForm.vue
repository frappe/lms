<template>
	<FormShell
		:title="isEdit ? __('Edit Chapter') : __('Add Chapter')"
		size="lg"
		:loading="checkingAccess"
		:message="refusal"
		@close="close"
	>
		<template #default>
			<SkeletonOverlay :active="outline.isValidating && !outline.data">
				<template #skeleton>
					<FormSkeleton :fields="1" :switches="1" />
				</template>
				<div data-testid="chapter-fields" class="space-y-4 text-base">
					<FormControl
						:label="__('Title')"
						v-model="chapter.title"
						:required="true"
						autocomplete="off"
						autofocus
					/>
					<BooleanSwitch
						size="sm"
						:label="__('SCORM Package')"
						:description="
							__(
								'Enable this only if you want to upload a SCORM package as a chapter.'
							)
						"
						v-model="chapter.is_scorm_package"
					/>
					<div v-if="chapter.is_scorm_package">
						<ChunkedFileUploader
							v-if="!chapter.scorm_package"
							:fileTypes="['.zip']"
							:private="true"
							:upload="uploadZip"
							:validateFile="validateFile"
							@success="(file) => (chapter.scorm_package = file)"
							@failure="onUploadFailure"
						>
							<template v-slot="{ progress, uploading, openFileSelector }">
								<Button @click="openFileSelector" :loading="uploading">
									{{ uploadLabel(uploading, progress) }}
								</Button>
							</template>
						</ChunkedFileUploader>
						<div v-else class="flex items-center">
							<div class="border rounded-5 p-2 me-2 shrink-0">
								<span class="lucide-file-text h-5 w-5 text-ink-gray-7" />
							</div>
							<div class="flex min-w-0 flex-1 flex-col">
								<span
									class="truncate text-ink-gray-9"
									:title="chapter.scorm_package.file_name"
								>
									{{ chapter.scorm_package.file_name }}
								</span>
								<span
									v-if="chapter.scorm_package.file_size"
									class="text-sm text-ink-gray-4 mt-1"
								>
									{{ getFileSize(chapter.scorm_package.file_size) }}
								</span>
								<span
									v-if="scormStatus === 'Processing'"
									data-testid="scorm-status"
									class="text-sm text-ink-gray-6 mt-1"
								>
									{{ __('Processing… The chapter plays once this is done.') }}
								</span>
								<span
									v-else-if="scormStatus === 'Failed'"
									data-testid="scorm-status"
									class="text-sm text-ink-red-5 mt-1"
								>
									{{
										chapterDetail?.scorm_error ||
										__('This package could not be opened.')
									}}
								</span>
							</div>
							<button
								type="button"
								:aria-label="__('Remove file')"
								@click="() => (chapter.scorm_package = null)"
								class="-m-0.5 ms-3.5 size-6 shrink-0 cursor-pointer p-0.5"
							>
								<span
									class="lucide-x bg-surface-gray-3 rounded-5 w-5 h-5 p-1"
									aria-hidden="true"
								/>
							</button>
						</div>
					</div>
				</div>
			</SkeletonOverlay>
		</template>
		<template #actions>
			<HeaderButton
				data-testid="chapter-save"
				:label="isEdit ? __('Save') : __('Add')"
				variant="solid"
				:loading="saving"
				:disabled="isEdit && !chapterDetail"
				@click="saveChapter()"
			/>
		</template>
	</FormShell>
</template>
<script setup lang="ts">
import { Button, FormControl, toast } from 'frappe-ui'
import BooleanSwitch from '@/components/Controls/BooleanSwitch.vue'
import ChunkedFileUploader from '@/components/Controls/ChunkedFileUploader.vue'
import { computed, inject, reactive, watch } from 'vue'
import {
	useFrappeGetCall,
	useFrappePostCall,
	useFrappeCache,
	useFrappeMutation,
} from '@/data'
import type { FrappeError } from '@/data'
import { useRoute } from 'vue-router'
import { getFileSize } from '@/utils/'
import { resourceErrorMessage } from '@/utils/resource'
import { uploadZip } from '@/utils/zipUpload'
import { useTelemetry } from '@framework/ui/telemetry/index'
import { takeFormSource } from '@/composables/formTracking'
import FormShell from '@/components/FormShell.vue'
import FormSkeleton from '@/components/Skeletons/FormSkeleton.vue'
import SkeletonOverlay from '@/components/Skeletons/SkeletonOverlay.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import { useFormRoute } from '@/composables/useFormRoute'
import type { OutlineChapter, SessionUser } from '@/types'

const OUTLINE_METHOD =
	'lms.lms.doctype.course_chapter.course_chapter.get_course_outline'

// Both strings were translated before the modal became this page and lost their
// __() wrappers. In the script rather than the template because vue-tsc does not
// resolve the global __ against this file's setup bindings.
const uploadLabel = (uploading: boolean, progress: number): string =>
	uploading ? __('Uploading {0}%').format(progress) : __('Upload a ZIP file')

// The package's ZIP File, from build_outline. upsert_chapter keeps the chapter's
// package when the same File comes back, and makes a new package otherwise.
type ScormPackage = {
	name?: string
	file_name?: string
	file_size?: number
} | null

interface ChapterFields {
	title: string
	is_scorm_package: 0 | 1
	scorm_package: ScormPackage
}

const props = defineProps<{
	courseName: string
	chapterName: string
}>()

const route = useRoute()
const user = inject<SessionUser>('$user')!

// House style for a route that serves both create and edit
// (`/job-opening/:jobName/edit`, JobForm.vue:147-149).
const isEdit = computed(() => props.chapterName !== 'new')

// C2 — the course page keeps its active tab in route.hash as a tab KEY
// (`#editor`, `#settings`) and pushes on tab change
// (TabbedDetailPage.vue:142-162), and CourseEditor keeps the open lesson in
// route.query (CourseEditor.vue:129-136). Both have to travel back with us:
// closing to a hash-less CourseDetail would flip the parent to tab 0 behind the
// form, and a query-less one would lose the lesson being edited.
const parent = {
	name: 'CourseDetail',
	params: { courseName: props.courseName },
	hash: route.hash,
	query: { ...route.query },
}
const { close, saveAndReplace } = useFormRoute(parent)

// UX gate: upsert_chapter refuses on can_edit_course(), and can_edit is the same rule.
const courseDetails = useFrappeGetCall<{
	message: { can_edit?: boolean } | null
}>('lms.lms.catalog.course.get_course_details', () => ({
	course: props.courseName,
}))
const checkingAccess = computed(
	() => !courseDetails.data.value && !courseDetails.error.value
)
const canManageChapters = computed(() =>
	Boolean(user.data && courseDetails.data.value?.message?.can_edit)
)

const refusal = computed(() =>
	canManageChapters.value
		? null
		: __('You are not permitted to manage chapters.')
)

const chapter = reactive<ChapterFields>({
	title: '',
	is_scorm_package: 0,
	scorm_package: null,
})

// C4 — edit mode used to be seeded from an in-memory row the parent passed in,
// which is empty on a cold deep link. There is no single-chapter endpoint in
// the app, so the form fetches the course outline itself.
//
// The outline row, not the Course Chapter doc, is the right source: build_outline
// expands `scorm_package` into its File record, which the summary here and the re-save
// both need. Since the field moved to permlevel 1 a document fetch would return nothing
// to a role without that grant, and the outline answers off the same can_edit_course
// predicate upsert_chapter refuses this form's save on.
const outline = reactive(
	useFrappeGetCall<{ message: OutlineChapter[] | null }>(
		() => (isEdit.value ? OUTLINE_METHOD : null),
		() => ({ course: props.courseName, progress: false }),
		undefined,
		{ persist: true }
	)
)

const { capture } = useTelemetry()
// Read once, at mount: the opener sets it just before navigating here.
const formSource = takeFormSource()

const chapterDetail = computed<OutlineChapter | null>(() => {
	if (!isEdit.value) return null
	return (
		(outline.data?.message ?? []).find(
			(row) => row.name === props.chapterName
		) ?? null
	)
})

const toScormPackage = (value: unknown): ScormPackage =>
	value ? (value as ScormPackage) : null

// The stored package's extraction state, while the form still shows that package.
const scormStatus = computed(() =>
	chapterDetail.value?.scorm_package?.name === chapter.scorm_package?.name
		? chapterDetail.value?.scorm_status
		: null
)

watch(
	chapterDetail,
	(found) => {
		chapter.title = found?.title ?? ''
		chapter.is_scorm_package = (found?.is_scorm_package ?? 0) as 0 | 1
		chapter.scorm_package = toScormPackage(found?.scorm_package)
	},
	{ immediate: true }
)

const { call: upsertChapter, loading: saving } = useFrappePostCall(
	'lms.lms.lessons.editing.upsert_chapter'
)
const cache = useFrappeCache()

const validateChapter = (): string | undefined => {
	if (!chapter.title) {
		return __('Title is required')
	}
	if (chapter.is_scorm_package && !chapter.scorm_package) {
		return __('Please upload a SCORM package')
	}
	return undefined
}

const upsertChapterMutation = useFrappeMutation({
	run: upsertChapter,
	validate: () => validateChapter(),
})

const saveChapter = () => {
	if (!canManageChapters.value || saving.value) return
	// Edit mode before the outline lands would post a blank title over a real
	// chapter; the button is disabled for the same reason.
	if (isEdit.value && !chapterDetail.value) return
	// useFrappeMutation keeps a throw from onSuccess out of the error path, so a
	// saved chapter is never reported as a failed one.
	return upsertChapterMutation.run(
		{
			title: chapter.title,
			course: props.courseName,
			is_scorm_package: chapter.is_scorm_package,
			scorm_package: chapter.scorm_package,
			name: isEdit.value ? props.chapterName : undefined,
		},
		{
			onSuccess() {
				if (!isEdit.value) {
					capture('chapter_created', {
						course: props.courseName,
						source: formSource,
					})
				}
				// Stands in for the modal's `created`/`updated` emits: a route
				// component has no parent listening, so refresh the outlines the
				// page behind us holds. None on a deep link, where that page was
				// never mounted; correct, since it fetches on mount.
				cache.invalidate([OUTLINE_METHOD])
				toast.success(
					isEdit.value
						? __('Chapter updated successfully')
						: __('Chapter added successfully')
				)
				// replace, not push: the form entry is consumed, so Back reaches
				// the course rather than a stale form.
				saveAndReplace(parent)
			},
			onError(err: string | FrappeError) {
				toast.error(resourceErrorMessage(err))
			},
		}
	)
}

// The custom slot shows no error line, so a rejected zip has to be reported
// here. Validation fails with a string, an upload with an Error.
const onUploadFailure = (err: unknown) => {
	toast.error(
		err instanceof Error && err.message
			? err.message
			: resourceErrorMessage(err, __('Error Uploading File'))
	)
}

const validateFile = (file: File): string | undefined => {
	const extension = file.name.split('.').pop()?.toLowerCase()
	if (extension !== 'zip') {
		return __('Only zip files are allowed')
	}
	return undefined
}
</script>
