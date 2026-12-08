<template>
	<section v-if="editable || cards.length || (isPending && expected)">
		<div class="mb-4 flex items-baseline justify-between gap-4">
			<h2 class="text-3xl-semibold text-ink-gray-9">{{ __('Courses') }}</h2>
			<span v-if="cards.length" class="text-p-base text-ink-gray-6">
				{{ courseCount }}
			</span>
			<SkeletonText
				v-else-if="isPending && expected"
				text="text-p-base"
				width="w-16"
				class="w-16 motion-safe:animate-pulse"
				aria-hidden="true"
			/>
		</div>
		<ListSkeleton v-if="isPending" :rows="expected || 1" icon bordered />
		<OverviewEmptyTile
			v-else-if="!cards.length"
			icon="lucide-book-open"
			:title="__('No courses yet')"
			:description="__('Learners see the courses you add here, in this order.')"
		>
			<Button variant="subtle" @click="openPicker">
				<template #prefix>
					<span class="lucide-plus size-4" />
				</template>
				{{ __('Add course') }}
			</Button>
		</OverviewEmptyTile>
		<div v-else class="rounded-5 border border-outline-gray-2 p-2">
			<router-link
				v-for="course in cards"
				:key="course.name"
				:to="{ name: 'CourseDetail', params: { courseName: course.name } }"
				class="group/row flex items-center gap-3 rounded-3 px-2 py-2 hover:bg-surface-gray-1"
			>
				<CourseThumbnail
					class="grid size-10 shrink-0 place-items-center rounded-3"
					:image="course.image"
					:color="course.card_gradient"
					:icon="course.icon"
					icon-class="size-4"
				/>
				<div class="min-w-0 flex-1">
					<div class="truncate text-p-base-medium text-ink-gray-9">
						{{ course.title }}
					</div>
					<div class="text-p-sm text-ink-gray-6">
						{{ __('{0} lessons').format(course.lessons || 0) }}
					</div>
				</div>
				<template v-if="course.membership && !hideProgress">
					<ProgressBar
						:progress="Math.round(course.membership.progress || 0)"
						class="!w-24"
					/>
					<span class="w-9 text-end text-p-sm tabular-nums text-ink-gray-6">
						{{ Math.round(course.membership.progress || 0) }}%
					</span>
				</template>
				<Button
					v-if="editable"
					variant="ghost"
					size="sm"
					:label="__('Remove {0}').format(course.title)"
					class="opacity-0 focus:opacity-100 group-hover/row:opacity-100"
					@click.prevent="removeCourse(course)"
				>
					<template #icon>
						<span class="lucide-x size-4" />
					</template>
				</Button>
			</router-link>
			<div v-if="editable" class="px-1 pt-1">
				<Button variant="ghost" @click="openPicker">
					<template #prefix>
						<span class="lucide-plus size-4" />
					</template>
					{{ __('Add course') }}
				</Button>
			</div>
		</div>
		<PickerDialog
			v-if="editable"
			v-model:open="pickerOpen"
			:title="__('Add courses')"
			:items="picker.items.value"
			:categories="picker.categories.value"
			@add="addCourses"
		/>
	</section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Button, call, createResource, toast } from 'frappe-ui'
import { useCoursePickerItems } from '@/composables/useCoursePickerItems'
import PickerDialog from '@/components/InlineEdit/PickerDialog.vue'
import ProgressBar from '@/components/ProgressBar.vue'
import OverviewEmptyTile from '@/pages/Batches/components/overview/OverviewEmptyTile.vue'
import ListSkeleton from '@/components/Skeletons/ListSkeleton.vue'
import SkeletonText from '@/components/Skeletons/SkeletonText.vue'
import CourseThumbnail from '@/components/Courses/CourseThumbnail.vue'
import type { StudentViewMode } from '@/composables/useStudentView'
import { injectBatchForm } from '@/pages/Batches/composables/useBatchForm'
import type { LMSBatch } from '@/types/lms/LMSBatch'

interface BatchCourseCard {
	name: string
	title: string
	image?: string
	card_gradient?: string
	lessons?: number
	batch_course: string
	membership?: { progress?: number } | null
}

/** The batch's courses; editors add and remove them in place. */
const props = defineProps<{
	batchName?: string
	editable?: boolean
	/** The editing view shows no progress. */
	hideProgress?: boolean
	/** The server then answers as a learner in that mode. */
	studentView?: StudentViewMode | null
	/** The batch's category; courses in it are suggested first. */
	category?: string | null
	/** How many courses the batch has, so the skeleton matches the list. */
	expected?: number
}>()

/** A new batch's courses, kept here until the batch is first saved. */
const draft = defineModel<string[]>('draft')
/** How many courses the list shows, for the enrol card's facts. */
const count = defineModel<number>('count')

const pickerOpen = ref<boolean>(false)

const courses = createResource({
	url: 'lms.lms.doctype.lms_batch.lms_batch.get_batch_courses',
	method: 'GET',
	makeParams: () => ({
		batch: props.batchName,
		student_view: props.studentView ?? null,
	}),
})

watch(
	[() => props.batchName, () => props.studentView],
	([name]) => {
		if (!name) return
		// A slow response for the previous batch would overwrite this one.
		courses.abort()
		courses.reload()
	},
	{ immediate: true }
)

const picker = useCoursePickerItems(
	() => selectedCourses.value,
	() => props.category
)

// A draft lists its courses from the picker's rows: they have no batch yet.
if (draft.value) picker.load()

const isPending = computed<boolean>(
	() =>
		!draft.value && Boolean(props.batchName) && !courses.data && !courses.error
)

const cards = computed<BatchCourseCard[]>(() => {
	if (!draft.value) return courses.data || []
	return draft.value
		.map((name) => picker.byName.value[name])
		.filter(Boolean)
		.map(
			(course) =>
				// Nobody has progress in a batch that does not exist yet.
				({
					...course,
					batch_course: course.name,
					membership: null,
				} as BatchCourseCard)
		)
})

watch(
	() => cards.value.length,
	(length) => (count.value = length),
	{ immediate: true }
)

const courseCount = computed(() => {
	const count = cards.value.length
	return count === 1 ? __('1 course') : __('{0} courses').format(count)
})

const selectedCourses = computed<string[]>(() =>
	cards.value.map((course) => course.name)
)

const errorMessage = (error: { messages?: string[] }, fallback: string) =>
	error.messages?.[0] || fallback

const form = injectBatchForm()

/** Resolves to the batch, whose People now have the course's Graders. */
function insertCourse(course: string): Promise<LMSBatch> {
	return call('frappe.client.insert', {
		doc: {
			doctype: 'Batch Course',
			course,
			parent: props.batchName,
			parenttype: 'LMS Batch',
			parentfield: 'courses',
		},
	})
}

async function addCourses(names: string[]): Promise<void> {
	if (draft.value) {
		draft.value = [...draft.value, ...names]
		return
	}
	// One at a time: each insert appends a row to the same batch.
	try {
		for (const name of names) {
			const batch = await insertCourse(name)
			form?.addPeople?.(batch.people)
		}
	} catch (error) {
		toast.error(
			errorMessage(
				error as { messages?: string[] },
				__('Could not add the course')
			)
		)
	}
	pickerOpen.value = false
	courses.reload()
}

function openPicker(): void {
	pickerOpen.value = true
	picker.load()
}

function removeCourse(course: BatchCourseCard): void {
	if (draft.value) {
		draft.value = draft.value.filter((name) => name !== course.name)
		return
	}
	call('frappe.client.delete', {
		doctype: 'Batch Course',
		name: course.batch_course,
	})
		.then(() => {
			toast.success(__('Course removed from batch'))
			courses.reload()
		})
		.catch((error: { messages?: string[] }) => {
			toast.error(errorMessage(error, __('Could not remove the course')))
		})
}
</script>
