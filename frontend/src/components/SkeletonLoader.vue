<template>
	<div
		v-if="variant === 'cards'"
		class="grid grid-cols-1 gap-5 @2xl:grid-cols-2 @4xl:grid-cols-3 @6xl:grid-cols-4"
	>
		<CardSkeleton v-for="i in count" :key="i" :lines="3" footer />
	</div>
	<div
		v-else-if="variant === 'form'"
		class="grid h-full grid-cols-1 @2xl:grid-cols-[70%,30%]"
	>
		<FormSkeleton :fields="8" :columns="2" class="p-5" />
		<FormSkeleton
			:fields="0"
			:switches="5"
			class="border-t p-5 md:border-s md:border-t-0 md:px-3"
		/>
	</div>
	<div v-else class="motion-safe:animate-pulse" aria-hidden="true">
		<div v-if="variant === 'course-page'" class="p-5">
			<div
				class="flex w-full flex-col items-start justify-between gap-x-8 gap-y-8 @2xl:flex-row"
			>
				<div class="w-full min-w-0 space-y-10 md:w-2/3">
					<section class="space-y-4">
						<div class="h-7 w-2/3 rounded-4 bg-surface-gray-3" />
						<div class="flex flex-wrap items-center gap-x-3 gap-y-2">
							<div class="h-5 w-24 rounded-4 bg-surface-gray-2" />
							<div class="h-5 w-20 rounded-4 bg-surface-gray-2" />
							<div class="h-5 w-28 rounded-4 bg-surface-gray-2" />
						</div>
						<div class="flex flex-wrap gap-2">
							<div class="h-6 w-16 rounded-4 bg-surface-gray-2" />
							<div class="h-6 w-20 rounded-4 bg-surface-gray-2" />
						</div>
						<div class="space-y-2">
							<div class="h-6 w-full rounded-4 bg-surface-gray-2" />
							<div class="h-6 w-5/6 rounded-4 bg-surface-gray-2" />
						</div>
						<div
							class="h-80 w-full max-w-sm rounded-5 bg-surface-gray-3 md:hidden"
						/>
					</section>

					<section>
						<div class="mb-4 flex items-baseline justify-between gap-4">
							<div class="h-6 w-48 rounded-4 bg-surface-gray-3" />
							<div class="h-4 w-24 rounded-4 bg-surface-gray-2" />
						</div>
						<div class="rounded-5 border p-2">
							<div v-for="i in 6" :key="i" class="flex h-9 items-center px-2">
								<div class="h-5 w-2/3 rounded-4 bg-surface-gray-2" />
							</div>
						</div>
					</section>

					<section class="space-y-3">
						<div class="h-6 w-56 rounded-4 bg-surface-gray-3" />
						<div
							v-for="i in 3"
							:key="i"
							class="h-4 rounded-4 bg-surface-gray-2"
							:class="i === 3 ? 'w-2/3' : 'w-full'"
						/>
					</section>
				</div>

				<aside class="hidden w-80 shrink-0 flex-col space-y-6 md:flex">
					<div class="h-80 w-full rounded-5 bg-surface-gray-3" />
					<div class="h-40 w-full rounded-5 bg-surface-gray-2" />
				</aside>
			</div>
		</div>

		<div v-else-if="variant === 'header'" class="header-frame justify-between">
			<div class="flex min-w-0 flex-1 items-center gap-2">
				<div class="size-4 shrink-0 rounded-4 bg-surface-gray-2 sm:hidden" />
				<div
					class="h-4 w-40 max-w-full rounded-4 bg-surface-gray-3 sm:hidden"
				/>
				<div class="hidden h-7 items-center gap-2 sm:flex">
					<div class="h-4 w-16 rounded-4 bg-surface-gray-2" />
					<div class="h-4 w-1 rounded-4 bg-surface-gray-2" />
					<div class="h-4 w-40 rounded-4 bg-surface-gray-3" />
				</div>
			</div>
			<div class="flex shrink-0 items-center gap-2">
				<div class="size-9 rounded-4 bg-surface-gray-2 sm:hidden" />
				<div class="size-9 rounded-4 bg-surface-gray-2 sm:hidden" />
				<div class="hidden h-7 w-20 rounded-4 bg-surface-gray-2 sm:block" />
				<div class="hidden h-7 w-24 rounded-4 bg-surface-gray-3 sm:block" />
			</div>
		</div>

		<div v-else-if="variant === 'editor-content'" class="py-6 sm:py-10">
			<div class="space-y-6 px-4 sm:mx-10 sm:px-20">
				<div
					class="h-9 w-40 rounded-full bg-surface-gray-2 sm:h-7 sm:w-56 sm:rounded-4"
				/>
				<div class="h-7 w-2/3 rounded-4 bg-surface-gray-3" />
				<div class="space-y-3">
					<div
						v-for="i in 5"
						:key="i"
						class="h-4 rounded-4 bg-surface-gray-2"
						:class="i === 5 ? 'w-2/3' : 'w-full'"
					/>
				</div>
			</div>
		</div>

		<div v-else-if="variant === 'list'">
			<div class="mb-2 hidden h-8 rounded-4 bg-surface-gray-2 sm:block" />
			<div
				v-for="i in count"
				:key="i"
				class="border-b border-outline-gray-1 py-3 last:border-b-0 sm:flex sm:h-10 sm:items-center sm:gap-4 sm:border-b-0 sm:px-2 sm:py-0"
			>
				<div class="h-5 w-2/3 rounded-4 bg-surface-gray-2 sm:h-4 sm:w-1/3" />
				<div
					class="mt-1.5 h-4 w-1/3 rounded-4 bg-surface-gray-2 sm:mt-0 sm:w-1/4"
				/>
				<div class="hidden h-4 w-1/5 rounded-4 bg-surface-gray-2 sm:block" />
			</div>
		</div>

		<div v-else class="space-y-2">
			<div
				v-for="i in lines"
				:key="i"
				class="h-4 rounded-4 bg-surface-gray-2"
				:class="i === lines ? 'w-2/3' : 'w-full'"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import CardSkeleton from '@/components/Skeletons/CardSkeleton.vue'
import FormSkeleton from '@/components/Skeletons/FormSkeleton.vue'

/**
 * Page-level placeholders shaped like the content they stand in for.
 *
 *   course-page     pages/Courses/CourseOverview.vue, Batches/BatchOverview.vue
 *   form            a 70/30 form page: fields beside a column of switches
 *   header          components/Layouts/pages/PageHeader.vue, via .header-frame
 *   editor-content  pages/LessonForm.vue
 *   list            components/ResponsiveListView.vue
 *   cards           the #card slot of a grid ListPage with no #card-skeleton
 *
 * `header` wears .header-frame rather than restating it, so its height follows
 * the real header.
 *
 * Guard call sites on the absence of data (`!course.data`), never on a bare
 * `loading`: a background refetch re-raises `loading` and would remount the
 * skeleton over content, destroying focus inside it (WCAG 2.4.3). The page, not
 * the skeleton, announces the fetch (`useLoadingAnnouncement` in utils/a11y.ts).
 */
withDefaults(
	defineProps<{
		variant?:
			| 'course-page'
			| 'form'
			| 'header'
			| 'editor-content'
			| 'list'
			| 'cards'
			| 'lines'
		count?: number
		lines?: number
	}>(),
	{
		variant: 'lines',
		count: 5,
		lines: 3,
	}
)
</script>
