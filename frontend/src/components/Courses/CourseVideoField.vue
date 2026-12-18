<template>
	<div class="group relative">
		<VideoPreview
			v-if="videoLink"
			:video-link="videoLink"
			:fallback-image="image"
			class="overflow-hidden rounded-5"
		/>
		<CourseThumbnail
			v-else
			class="grid aspect-video w-full place-items-center rounded-5 border border-outline-gray-2"
			:image="image"
			:color="tint"
			:icon="icon"
			data-testid="course-thumbnail"
		/>
		<!-- Icons only, so they sit over the video without covering it; shown on
		     hover or focus. -->
		<div
			class="absolute end-2 top-2 flex items-center gap-1.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100"
		>
			<Button
				size="sm"
				icon="lucide-image"
				:label="__('Edit thumbnail')"
				:tooltip="__('Edit thumbnail')"
				data-testid="edit-thumbnail"
				@click="emit('edit-thumbnail')"
			/>
			<Button
				size="sm"
				:icon="videoLink ? 'lucide-video' : 'lucide-video-off'"
				:label="videoLabel"
				:tooltip="videoLabel"
				data-testid="video-button"
				@click="showDialog = true"
			/>
		</div>
		<VideoLinkDialog v-model:open="showDialog" v-model="videoLink" />
	</div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button } from 'frappe-ui'
import VideoPreview from '@/components/VideoPreview.vue'
import VideoLinkDialog from '@/components/InlineEdit/VideoLinkDialog.vue'
import CourseThumbnail from '@/components/Courses/CourseThumbnail.vue'

/**
 * The top of the course card while editing: the preview video, or the
 * thumbnail until there is one.
 */
defineProps<{
	image?: string | null
	tint?: string | null
	icon?: string | null
}>()
const emit = defineEmits<{ 'edit-thumbnail': [] }>()
const videoLink = defineModel<string | null | undefined>('videoLink')

const showDialog = ref<boolean>(false)
const videoLabel = computed(() =>
	videoLink.value ? __('Edit preview video') : __('Add preview video')
)
</script>
