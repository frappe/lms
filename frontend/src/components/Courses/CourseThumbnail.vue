<template>
	<div
		class="overflow-hidden"
		:class="
			image
				? 'bg-surface-gray-2'
				: hasCourseIcon(icon)
				? courseTint(color)
				: courseGradient(color)
		"
	>
		<img
			v-if="image"
			:src="safeUrl(image)"
			alt=""
			class="size-full object-cover"
		/>
		<span
			v-else-if="hasCourseIcon(icon)"
			class="stroke-[1.5]"
			:class="[courseIcon(icon), iconClass]"
			aria-hidden="true"
		/>
		<slot />
	</div>
</template>

<script setup lang="ts">
import { courseIcon, hasCourseIcon } from '@/utils/courseIcons'
import { courseGradient, courseTint } from '@/utils/courseTints'
import { safeUrl } from '@/utils/safeUrl'

/** A course's image, else its colour and icon, else a wash of its colour. */
withDefaults(
	defineProps<{
		image?: string | null
		color?: string | null
		icon?: string | null
		iconClass?: string
	}>(),
	{ iconClass: 'size-10' }
)
</script>
