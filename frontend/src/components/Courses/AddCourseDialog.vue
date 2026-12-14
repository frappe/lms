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
import { reactive, ref } from 'vue'
import { ErrorMessage } from 'frappe-ui'
import { useFrappePostCall } from '@/data'
import Link from '@/components/Controls/Link.vue'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'

const props = defineProps<{
	/** The course, made on the first thing that needs it. */
	ensureCourse: () => Promise<string>
}>()
const emit = defineEmits<{ close: []; added: [sources: unknown[]] }>()

const course = ref('')

const addCourse = reactive(
	useFrappePostCall<{ message: unknown[] }>('lms.lms.ai.api.add_course')
)

// A failure shows in the ErrorMessage, from `addCourse.error`.
const add = (source: string) =>
	props.ensureCourse().then((course) =>
		addCourse.call({ course, source_course: source }).then(
			({ message }) => {
				emit('added', message)
				emit('close')
			},
			() => undefined
		)
	)
</script>
