<template>
<<<<<<< HEAD
	<SkeletonLoader
		v-if="!courseResource.doc"
		variant="form"
		class="flex-1 min-h-0"
	/>
	<div v-else class="grid grid-cols-1 flex-1 md:min-h-0 md:grid-cols-[70%,30%]">
		<div class="space-y-8 p-5 md:overflow-y-auto">
			<CourseDetailsSection />
			<CourseOverviewSection />
		</div>
		<aside
			class="border-t md:overflow-y-auto md:border-s md:border-t-0 md:px-3"
=======
	<SkeletonLoader v-if="!form.resource.doc" variant="form" class="flex-1" />
	<SettingsPage v-else>
		<SettingsGroup :title="__('Thumbnail')" icon="lucide-image">
			<CourseThumbnailPicker
				:image="form.resource.doc.image"
				:tint="form.resource.doc.card_gradient"
				:icon="form.resource.doc.icon"
				@update:image="(value) => setField('image', value)"
				@update:tint="(value) => setField('card_gradient', value)"
				@update:icon="(value) => setField('icon', value)"
			/>
		</SettingsGroup>

		<CoursePublishSettings />

		<PeopleGroup
			:modelValue="form.resource.doc.people ?? []"
			doctype="LMS Course"
			:name="form.resource.doc.name"
			:owner="form.resource.doc.owner"
			@update:modelValue="(rows) => setField('people', rows)"
		/>

		<SettingsGroup :title="__('Search and sharing')" icon="lucide-search">
			<SettingField
				v-model="form.meta.description"
				type="textarea"
				:label="__('Meta description')"
				:summary="
					__('About 150 characters. Leave empty to use the short introduction.')
				"
				@update:modelValue="form.markDirty()"
			/>
			<SettingField
				type="textarea"
				v-model="form.meta.keywords"
				:label="__('Meta keywords')"
				:summary="__('Comma separated keywords for search engines.')"
				@update:modelValue="form.markDirty()"
			/>
			<SettingRow
				:label="__('Meta preview')"
				:summary="
					__('Edit the meta description and course thumbnail to change this.')
				"
			>
				<SearchPreview
					:url="courseUrl"
					:title="form.resource.doc.title"
					:description="
						form.meta.description || form.resource.doc.short_introduction
					"
					:image="form.resource.doc.image"
				/>
			</SettingRow>
		</SettingsGroup>

		<SettingsGroup
			v-if="actions"
			:title="__('Manage')"
			icon="lucide-sliders-horizontal"
>>>>>>> 2b6c0bd (feat(people): manage owner and People roles in course and batch settings)
		>
			<CoursePublishSettings />
		</aside>
	</div>
</template>

<script setup lang="ts">
import { createResource, createDocumentResource, toast } from 'frappe-ui'
import type { FrappeResourceError } from 'frappe-ui'
import { reportAutosaveError, resourceErrorMessage } from '@/utils/resource'
import {
	computed,
	getCurrentInstance,
	inject,
	nextTick,
	onMounted,
	provide,
	reactive,
	ref,
	watch,
} from 'vue'
import { useDebounceFn } from '@vueuse/core'
import { useRouter } from 'vue-router'
import { getMetaInfo, updateMetaInfo } from '@/utils'
import { validateCourse } from '@/utils/courseForm'
import {
	useKeyboardShortcuts,
	saveShortcut,
} from '@/composables/useKeyboardShortcuts'
import { exportCourseAsZip } from '@/utils/exportCourse'
import SkeletonLoader from '@/components/SkeletonLoader.vue'
<<<<<<< HEAD
import CourseDetailsSection from '@/components/Courses/CourseDetailsSection.vue'
import CourseOverviewSection from '@/components/Courses/CourseOverviewSection.vue'
=======
import CourseThumbnailPicker from '@/components/InlineEdit/CourseThumbnailPicker.vue'
import PeopleGroup from '@/components/InlineEdit/PeopleGroup.vue'
import SettingAction from '@/components/InlineEdit/SettingAction.vue'
import SettingField from '@/components/InlineEdit/SettingField.vue'
import SettingsPage from '@/components/InlineEdit/SettingsPage.vue'
import SearchPreview from '@/components/InlineEdit/SearchPreview.vue'
import SettingRow from '@/components/InlineEdit/SettingRow.vue'
import SettingsGroup from '@/components/InlineEdit/SettingsGroup.vue'
>>>>>>> 2b6c0bd (feat(people): manage owner and People roles in course and batch settings)
import CoursePublishSettings from '@/pages/Courses/CoursePublishSettings.vue'
import type { LMSCourse } from '@/types/lms/LMSCourse'
import type { CourseInstructor } from '@/types/lms/CourseInstructor'
import type { RelatedCourses as RelatedCoursesRow } from '@/types/lms/RelatedCourses'
import type {
	CourseDetails,
	CourseFormContext,
	CourseFormMeta,
	Resource,
	SessionUser,
} from '@/types'

interface DialogAction {
	label: string
	theme?: string
	variant?: string
	onClick: (context: { close: () => void }) => void | Promise<unknown>
}
type DialogFn = (opts: {
	title: string
	message: string
	actions: DialogAction[]
}) => void

interface CourseMenuItem {
	label: string
	icon: string
	theme?: string
	onClick: () => void
}

const props = defineProps<{
	course: Resource<CourseDetails | null>
}>()

const user = inject<SessionUser>('$user')!
const router = useRouter()
const app = getCurrentInstance()!
const { $dialog } = app.appContext.config.globalProperties as {
	$dialog: DialogFn
}

const isDirty = ref<boolean>(false)
const instructors = ref<string[]>([])
const related_courses = ref<string[]>([])
const meta = reactive<CourseFormMeta>({ description: '', keywords: '' })

const courseResource = createDocumentResource({
	doctype: 'LMS Course',
	name: props.course.data?.name,
	auto: true,
}) as Resource<LMSCourse | null>

// Set while the form is being populated from a server fetch so the resulting
// field updates don't arm autosave (mirrors the lesson editor's load guard).
let applyingServerData = false

// Tracks the last validation error surfaced to the user so a repeated autosave
// attempt with the same unmet requirement doesn't re-toast on every keystroke.
let lastAutoSaveError: string | null = null

const validateForm = (): string | null =>
	validateCourse({
		doc: courseResource.doc ?? null,
		instructors: instructors.value,
	})

// Debounced so a burst of edits collapses into a single save shortly after the
// user pauses. When a mandatory field is empty or the price is invalid, the
// autosave can't succeed. Surface the reason once and keep the "Not Saved"
// badge (isDirty stays true) so the change isn't silently lost.
const autoSave = useDebounceFn((): void => {
	if (!isDirty.value) return
	const error = validateForm()
	if (error) {
		if (error !== lastAutoSaveError) {
			toast.error(error)
			lastAutoSaveError = error
		}
		return
	}
	lastAutoSaveError = null
	updateCourse({ silent: true })
}, 1000)

const markDirty = (): void => {
	if (applyingServerData) return
	isDirty.value = true
	autoSave()
}

const courseFormContext: CourseFormContext = {
	resource: courseResource,
	instructors,
	relatedCourses: related_courses,
	meta,
	markDirty,
}
provide<CourseFormContext>('courseForm', courseFormContext)

onMounted(() => {
	if (!user.data?.is_moderator && !user.data?.is_instructor) {
		router.push({ name: 'Courses' })
	}
})

useKeyboardShortcuts({ shortcuts: [saveShortcut(() => submitCourse())] })

watch(
	() => courseResource.doc,
	() => {
		// A failed/empty fetch still fires this watch; the body assumes a
		// loaded doc.
		if (!courseResource.doc) return
		applyingServerData = true
		getMetaInfo('courses', courseResource.doc?.name, meta)
		updateCourseData()
		checkPermission()
		nextTick(() => {
			applyingServerData = false
		})
	}
)

const updateCourseData = (): void => {
	const doc = courseResource.doc
	if (!doc) return
	Object.keys(doc).forEach((key) => {
		if (key === 'instructors') {
			instructors.value = []
			doc.instructors?.forEach((i: CourseInstructor) => {
				if (i.instructor) instructors.value.push(i.instructor)
			})
		} else if (key === 'related_courses') {
			related_courses.value = []
			doc.related_courses?.forEach((c: RelatedCoursesRow) => {
				if (c.course) related_courses.value.push(c.course)
			})
		}
	})
	const checkboxes: (keyof LMSCourse)[] = [
		'published',
		'upcoming',
		'disable_self_learning',
		'enforce_lesson_completion',
		'paid_course',
		'featured',
		'enable_certification',
		'paid_certificate',
	]
	for (const key of checkboxes) {
		;(doc as Record<string, unknown>)[key] = doc[key] ? true : false
	}
}

const submitCourse = (): void => {
	if (isSaving.value) return
	const error = validateForm()
	if (error) {
		toast.error(error)
		lastAutoSaveError = error
		return
	}
	lastAutoSaveError = null
	updateCourse()
}

const updateCourse = (opts: { silent?: boolean } = {}): void => {
	// Drop `modified` from the payload: this form does an intentional whole-doc
	// last-write-wins save, and sending a stale `modified` trips Frappe's
	// timestamp guard when the course was touched elsewhere (publish toggle,
	// lesson-editor autosave) since the form loaded.
	const docFields: Record<string, unknown> = { ...courseResource.doc }
	delete docFields.modified
	courseResource.setValue.submit(
		{
			...docFields,
			instructors: instructors.value.map((i) => ({ instructor: i })),
			related_courses: related_courses.value.map((c) => ({ course: c })),
		},
		{
			onSuccess() {
				updateMetaInfo('courses', courseResource.doc?.name, meta)
				if (!opts.silent) toast.success(__('Course updated successfully'))
				isDirty.value = false
				courseResource.reload()
				// Refresh the shared course resource so sibling tabs (Overview,
				// Dashboard) reflect the saved changes without a page reload.
				props.course.reload()
			},
			onError(err: FrappeResourceError) {
				reportAutosaveError(err, opts.silent)
			},
		}
	)
}

const deleteCourse = createResource({
	url: 'lms.lms.api.delete_course',
	makeParams() {
		return { course: courseResource.doc?.name }
	},
	onSuccess() {
		toast.success(__('Course deleted successfully'))
		// Land on the creator's "Created" courses. Pick another course to edit.
		router.push({ name: 'Courses', query: { tab: 'created' } })
	},
	onError(err: FrappeResourceError) {
		toast.error(resourceErrorMessage(err, __('Error')))
	},
}) as Resource<unknown>

const trashCourse = (): void => {
	$dialog({
		title: __('Delete Course'),
		message: __(
			'Deleting the course will also delete all its chapters and lessons. Are you sure you want to delete this course?'
		),
		actions: [
			{
				label: __('Delete'),
				theme: 'red',
				variant: 'solid',
				onClick({ close }) {
					return deleteCourse.submit().finally(close)
				},
			},
		],
	})
}

const courseMenu = computed<CourseMenuItem[]>(() => [
	{
		label: __('Export'),
		icon: 'lucide-download',
		onClick: () => exportCourseAsZip(courseResource.doc?.name),
	},
	{
		label: __('Delete'),
		icon: 'lucide-trash-2',
		theme: 'red',
		onClick: () => trashCourse(),
	},
])

const checkPermission = (): void => {
	if (user.data?.is_moderator) return
	const isInstructor = instructors.value?.some(
		(i: string) => i == user.data?.name
	)
	if (!isInstructor) router.push({ name: 'Courses' })
}

const isSaving = computed(() => courseResource.setValue.loading)

defineExpose({ isDirty, isSaving, submitCourse, trashCourse, courseMenu })
</script>
