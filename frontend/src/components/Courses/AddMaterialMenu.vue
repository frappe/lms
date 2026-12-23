<template>
	<!-- Several files at once: each uploads, then all are read in one go, one after another. -->
	<input
		ref="picker"
		type="file"
		multiple
		class="hidden"
		:accept="MATERIAL_TYPES.join(',')"
		data-testid="material-files"
		@change="onFiles"
	/>
	<Dropdown
		:options="[
			{
				label: __('Upload files'),
				icon: 'lucide-upload',
				onClick: () => picker?.click(),
			},
			{
				label: __('Add a link'),
				icon: 'lucide-link',
				onClick: () => (open = 'link'),
			},
			{
				label: __('Add a course'),
				icon: 'lucide-book-open',
				onClick: () => (open = 'course'),
			},
			{
				label: __('Find material for me'),
				icon: 'lucide-search',
				onClick: () => (open = 'find'),
			},
		]"
	>
		<Button
			variant="subtle"
			:class="buttonClass"
			:aria-label="__('Add material')"
			:loading="uploading || adding"
			:label="uploadLabel || label"
		>
			<template #prefix>
				<span class="lucide-plus size-4" aria-hidden="true" />
			</template>
		</Button>
	</Dropdown>
	<AddLinkDialog
		v-if="open === 'link'"
		:ensureCourse="ensureCourse"
		@added="changed"
		@close="open = null"
	/>
	<AddCourseDialog
		v-if="open === 'course'"
		:ensureCourse="ensureCourse"
		@added="changed"
		@close="open = null"
	/>
	<FindMaterialDialog
		v-if="open === 'find'"
		:ensureCourse="ensureCourse"
		@added="changed"
		@close="open = null"
	/>
</template>

<script setup lang="ts">
import {
	computed,
	onBeforeUnmount,
	onMounted,
	ref,
	useTemplateRef,
	watch,
} from 'vue'
import { Button, Dropdown, FileUploadHandler, toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import AddCourseDialog from '@/components/Courses/AddCourseDialog.vue'
import AddLinkDialog from '@/components/Courses/AddLinkDialog.vue'
import FindMaterialDialog from '@/components/Courses/FindMaterialDialog.vue'
import { MATERIAL_TYPES, type MaterialSource } from '@/utils/aiCourse'
import { BEFORE_COURSE_MOVE, type BeforeCourseMove } from '@/utils/courseRename'
import { resourceErrorMessage } from '@/utils/resource'

const { call } = useFrappe()

/** The ways to add material to a course built with AI: a file, a web page, another course, or
 * pages the AI finds on the web. */
const props = withDefaults(
	defineProps<{
		/** The course, made on the first thing that needs it. */
		ensureCourse: () => Promise<string>
		label?: string
		buttonClass?: string
	}>(),
	{ label: () => __('Add'), buttonClass: '' }
)
const emit = defineEmits<{ changed: [sources: MaterialSource[]] }>()

const open = ref<'link' | 'course' | 'find' | null>(null)
const adding = ref(false)

const changed = (sources: unknown[]) =>
	emit('changed', sources as MaterialSource[])

const addFiles = async (fileUrls: string[]) => {
	if (!fileUrls.length) return
	adding.value = true
	try {
		const course = await props.ensureCourse()
		const { message } = await call.post<{ message: MaterialSource[] }>(
			'lms.lms.ai.api.add_source',
			{ course, file_urls: fileUrls }
		)
		changed(message)
	} catch (err) {
		toast.error(resourceErrorMessage(err))
	} finally {
		adding.value = false
	}
}
const addFile = (fileUrl: string) => addFiles([fileUrl])

// Uploaded one at a time, so the button can say how far along it is. A file that fails is named
// and skipped; the rest are still read.
const picker = useTemplateRef<HTMLInputElement>('picker')
const uploading = ref(false)
const progress = ref({ done: 0, total: 0, percent: 0 })
const uploadLabel = computed(() => {
	if (!uploading.value) return ''
	const { done, total, percent } = progress.value
	return total > 1
		? __('Uploading {0} of {1}').format(done + 1, total)
		: __('Uploading {0}%').format(percent)
})
const onFiles = async (event: Event) => {
	const input = event.target as HTMLInputElement
	const picked = [...(input.files || [])]
	input.value = ''
	// A file of another type is named and left out before anything uploads; the rest still go.
	const fits = (file: File) =>
		MATERIAL_TYPES.some((type) => file.name.toLowerCase().endsWith(type))
	const skipped = picked.filter((file) => !fits(file))
	if (skipped.length)
		toast.error(
			__("Can't read {0}. Add a PDF, Word, text or Markdown file.").format(
				skipped.map((file) => file.name).join(', ')
			)
		)
	const files = picked.filter(fits)
	if (!files.length) return
	uploading.value = true
	progress.value = { done: 0, total: files.length, percent: 0 }
	const urls: string[] = []
	for (const file of files) {
		const uploader = new FileUploadHandler()
		uploader.on(
			'progress',
			({ uploaded, total }: { uploaded: number; total: number }) => {
				progress.value = {
					...progress.value,
					percent: total ? Math.round((uploaded / total) * 100) : 0,
				}
			}
		)
		try {
			const data = (await uploader.upload(file, { private: true })) as {
				file_url: string
			}
			urls.push(data.file_url)
		} catch {
			toast.error(__("Couldn't upload {0}. Try it again.").format(file.name))
		}
		progress.value = { ...progress.value, done: progress.value.done + 1 }
	}
	uploading.value = false
	await addFiles(urls)
}

// Files still uploading or being added keep the page from moving to a renamed course until they
// are in: the add follows the old name to the new one.
const busy = computed(() => uploading.value || adding.value)
const onBeforeMove = (event: Event) => {
	if (!busy.value) return
	;(event as BeforeCourseMove).detail.wait(
		new Promise<void>((resolve) => {
			const stop = watch(busy, (now) => {
				if (now) return
				stop()
				resolve()
			})
		})
	)
}
onMounted(() => window.addEventListener(BEFORE_COURSE_MOVE, onBeforeMove))
onBeforeUnmount(() =>
	window.removeEventListener(BEFORE_COURSE_MOVE, onBeforeMove)
)

defineExpose({ addFile })
</script>
