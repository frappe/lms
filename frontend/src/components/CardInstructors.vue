<template>
	<span
		v-if="instructors?.length"
		role="img"
		:aria-label="label"
		class="flex -space-x-1.5 rtl:space-x-reverse"
	>
		<UserAvatar
			v-for="instructor in instructors.slice(0, 3)"
			:key="instructor.username || instructor.full_name"
			:user="instructor"
			size="sm"
		/>
	</span>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import UserAvatar from '@/components/UserAvatar.vue'
import { joinLabels } from '@/utils/courseForm'
import type { CourseInstructorInfo } from '@/types'

/** A card's instructors: up to three avatars, all named for screen readers. */
const props = defineProps<{ instructors?: CourseInstructorInfo[] }>()

const label = computed(() =>
	__('By {0}').format(
		joinLabels((props.instructors || []).map((person) => person.full_name))
	)
)
</script>
