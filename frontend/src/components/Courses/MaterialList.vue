<template>
	<div>
		<ul v-if="sources.length" class="space-y-1">
			<li
				v-for="source in sources"
				:key="source.title"
				class="flex items-center gap-3 py-1.5"
			>
				<span
					class="flex size-8 shrink-0 items-center justify-center rounded-6 bg-surface-amber-2"
					aria-hidden="true"
				>
					<span :class="sourceIcon(source)" class="size-4 text-ink-amber-6" />
				</span>
				<div class="min-w-0 flex-1">
					<div class="truncate text-p-base text-ink-gray-9">
						{{ source.title }}
					</div>
					<div
						class="truncate text-p-sm"
						:class="
							source.status === 'Failed' ? 'text-ink-red-6' : 'text-ink-gray-6'
						"
					>
						{{ sourceDetail(source) }}
					</div>
				</div>
				<LoadingIndicator
					v-if="source.status === 'Reading'"
					class="size-3.5 shrink-0 text-ink-gray-6"
				/>
				<Button
					variant="ghost"
					:aria-label="__('Remove {0}').format(source.title)"
					:loading="removing === source.title"
					@click="remove(source.title)"
				>
					<template #icon>
						<span class="lucide-x size-4 text-ink-gray-6" />
					</template>
				</Button>
			</li>
		</ul>
		<FileUploader
			v-if="showAdd"
			:fileTypes="MATERIAL_TYPES"
			:private="true"
			@success="(file) => add(file.file_url)"
		>
			<template #default="{ openFileSelector, uploading, progress }">
				<Button
					variant="ghost"
					class="-ms-2 mt-1"
					:loading="adding"
					:label="
						uploading
							? __('Uploading {0}%').format(progress)
							: sources.length
							? __('Add more')
							: __('Add material')
					"
					@click="openFileSelector"
				>
					<template #prefix>
						<span class="lucide-plus size-4 text-ink-gray-7" />
					</template>
				</Button>
			</template>
		</FileUploader>
	</div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { Button, call, FileUploader, LoadingIndicator, toast } from 'frappe-ui'
import {
	MATERIAL_TYPES,
	sourceDetail,
	sourceIcon,
	type MaterialSource,
} from '@/utils/aiCourse'

const props = withDefaults(
	defineProps<{
		sources: MaterialSource[]
		/** Creates the course on the first file, when there is none yet. */
		ensureCourse: () => Promise<string>
		showAdd?: boolean
	}>(),
	{ showAdd: true }
)
const emit = defineEmits<{ changed: [sources: MaterialSource[]] }>()

const adding = ref(false)
const removing = ref<string | null>(null)

const add = async (fileUrl: string) => {
	adding.value = true
	try {
		const course = await props.ensureCourse()
		emit(
			'changed',
			await call('lms.lms.ai.api.add_source', { course, file_url: fileUrl })
		)
	} catch (err) {
		toast.error((err as Error).message)
	} finally {
		adding.value = false
	}
}

const remove = async (document: string) => {
	removing.value = document
	try {
		const course = await props.ensureCourse()
		emit(
			'changed',
			await call('lms.lms.ai.api.remove_source', { course, document })
		)
	} catch (err) {
		toast.error((err as Error).message)
	} finally {
		removing.value = null
	}
}

defineExpose({ add })
</script>
