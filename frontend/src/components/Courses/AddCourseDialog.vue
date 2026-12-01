<template>
	<FormShell :title="__('Add a course')" size="lg" @close="emit('close')">
		<template #default>
			<div class="flex flex-col gap-2">
				<Link
					v-model="course"
					doctype="LMS Course"
					:label="__('Course')"
					:required="true"
					variant="outline"
				/>
				<p class="text-p-sm text-ink-gray-6">
					{{
						__(
							'Lumi reads every lesson and teaches from it, and keeps up as it changes.'
						)
					}}
				</p>
				<ErrorMessage :message="addCourse.error" />
			</div>
		</template>
		<template #actions>
			<HeaderButton
				:label="__('Add')"
				variant="solid"
				:disabled="!course"
				:loading="addCourse.loading"
				@click="add(course)"
			/>
		</template>
	</FormShell>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { createResource, ErrorMessage } from 'frappe-ui'
import Link from '@/components/Controls/Link.vue'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'

const props = defineProps<{
	/** The course, made on the first thing that needs it. */
	ensureCourse: () => Promise<string>
}>()
const emit = defineEmits<{ close: []; added: [sources: unknown[]] }>()

const course = ref('')

const addCourse = createResource({
	url: 'lms.lms.ai.api.add_course',
	onSuccess: (sources: unknown[]) => {
		emit('added', sources)
		emit('close')
	},
})

const add = (source: string) =>
	props
		.ensureCourse()
		.then((course) => addCourse.submit({ course, source_course: source }))
</script>
