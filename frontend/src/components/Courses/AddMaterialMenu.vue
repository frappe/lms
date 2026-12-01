<template>
	<FileUploader
		:fileTypes="MATERIAL_TYPES"
		:private="true"
		@success="(file: { file_url: string }) => addFile(file.file_url)"
	>
		<template #default="{ openFileSelector, uploading, progress }">
			<Dropdown
				:options="[
					{
						label: __('Upload a file'),
						icon: 'lucide-upload',
						onClick: openFileSelector,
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
					:label="uploading ? __('Uploading {0}%').format(progress) : label"
				>
					<template #prefix>
						<span class="lucide-plus size-4" aria-hidden="true" />
					</template>
				</Button>
			</Dropdown>
		</template>
	</FileUploader>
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
import { ref } from 'vue'
import { Button, call, Dropdown, FileUploader, toast } from 'frappe-ui'
import AddCourseDialog from '@/components/Courses/AddCourseDialog.vue'
import AddLinkDialog from '@/components/Courses/AddLinkDialog.vue'
import FindMaterialDialog from '@/components/Courses/FindMaterialDialog.vue'
import { MATERIAL_TYPES, type MaterialSource } from '@/utils/aiCourse'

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

const addFile = async (fileUrl: string) => {
	adding.value = true
	try {
		const course = await props.ensureCourse()
		changed(
			await call('lms.lms.ai.api.add_source', { course, file_url: fileUrl })
		)
	} catch (err) {
		toast.error((err as Error).message)
	} finally {
		adding.value = false
	}
}

defineExpose({ addFile })
</script>
