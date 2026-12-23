<template>
	<div
		class="flex justify-between"
		:class="
			fillsPage
				? 'h-[3.25rem] items-center gap-3 px-1'
				: 'flex-col space-y-3 md:space-y-0 @2xl:flex-row md:items-end'
		"
	>
		<!-- In Zen mode a lesson with Lumi or a role-play keeps one slim bar over its strip. -->
		<span
			v-if="fillsPage"
			class="min-w-0 truncate text-sm text-ink-gray-6"
			data-testid="zen-course-title"
		>
			{{ lesson.course_title }}
		</span>
		<div v-if="!hidesTitle" class="flex min-w-0 flex-col">
			<LessonTitle
				:title="lesson.title"
				:icon="icon"
				:index="index"
				:total="total"
			/>

			<div
				v-if="zenModeEnabled"
				tabindex="0"
				class="relative flex items-center gap-x-2 text-sm text-ink-gray-7 group w-fit mt-2"
			>
				<span>{{ lesson.chapter_title }} - {{ lesson.course_title }}</span>
				<span class="lucide-info size-3" aria-hidden="true" />
				<span class="sr-only">{{ progressLabel }}</span>
				<div
					class="hidden group-hover:block group-focus-within:block [@media(hover:none)]:block [@media(hover:none)]:static [@media(hover:none)]:mt-0 rounded-4 bg-surface-gray-10 px-2 py-1 text-xs text-ink-base shadow-xl absolute start-0 top-full mt-2"
					aria-hidden="true"
				>
					{{ progressLabel }}
				</div>
			</div>
		</div>

		<!-- An AI course's lessons have Zen mode in the page header, as skills had. -->
		<div v-if="showTools" class="flex items-center gap-x-2 mt-2 md:mt-0">
			<Tooltip v-if="canZen" :text="__('Zen Mode')">
				<Button @click="emit('zen')" :label="__('Zen Mode')">
					<template #icon>
						<span class="lucide-focus size-4" />
					</template>
				</Button>
			</Tooltip>
			<Button
				v-if="showChaptersButton"
				variant="subtle"
				data-testid="show-chapters"
				@click="emit('chapters')"
			>
				<template #prefix>
					<span class="lucide-panel-right-open size-4" />
				</template>
				{{ __('Chapters') }}
			</Button>
		</div>

		<div
			v-if="zenModeEnabled"
			class="flex shrink-0 items-center gap-x-2"
			:class="fillsPage ? 'ms-auto' : 'mt-2 md:mt-0'"
		>
			<Button
				v-if="canUseDiscussions"
				@click="emit('discussions')"
				:label="__('Toggle discussions')"
			>
				<template #icon>
					<span class="lucide-message-circle-question size-4" />
				</template>
			</Button>
			<LessonNavButtons
				:hasPrev="!!lesson.prev"
				:hasNext="hasNextButton"
				:nextLocked="isNextLocked"
				:courseName="courseName"
				:courseQuery="courseQuery"
				@switch="(direction) => emit('switch', direction)"
			/>
		</div>
	</div>
</template>
<script setup lang="ts">
import { Button, Tooltip } from 'frappe-ui'
import type { LocationQueryRaw } from 'vue-router'
import LessonNavButtons from '@/components/LessonNavButtons.vue'
import LessonTitle from '@/components/LessonTitle.vue'

defineProps<{
	lesson: Record<string, any>
	icon?: string | null
	index: number
	total: number
	courseName: string
	courseQuery?: LocationQueryRaw
	fillsPage: boolean
	hidesTitle: boolean
	zenModeEnabled: boolean
	progressLabel: string
	/** Zen mode and Chapters buttons beside the title. */
	showTools: boolean
	canZen: boolean
	showChaptersButton: boolean
	canUseDiscussions: boolean
	hasNextButton: boolean
	isNextLocked: boolean
}>()
const emit = defineEmits<{
	(e: 'zen' | 'chapters' | 'discussions'): void
	(e: 'switch', direction: 'prev' | 'next'): void
}>()
</script>
