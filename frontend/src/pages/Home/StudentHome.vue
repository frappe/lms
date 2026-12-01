<template>
	<div>
		<!-- Gone with its margin when it has no evaluations or live classes. -->
		<div class="mt-10 space-y-10 empty:hidden">
			<UpcomingEvaluations :forHome="true" />
			<div v-if="myLiveClasses.data?.length">
				<h2 class="font-semibold text-md mb-3 text-ink-gray-9">
					{{ __('Upcoming Live Classes') }}
				</h2>
				<div class="grid grid-cols-1 @2xl:grid-cols-4 gap-5">
					<div
						v-for="cls in myLiveClasses.data"
						:key="cls.name"
						class="border rounded-5 hover:border-outline-gray-3 p-3"
					>
						<div class="font-semibold text-ink-gray-9 leading-5 mb-1">
							{{ cls.title }}
						</div>
						<div class="text-ink-gray-6 leading-5 mb-4">
							{{ cls.description }}
						</div>
						<LiveClassCard
							:cls="cls"
							class="space-y-4"
							ended-class="text-ink-amber-2"
						/>
					</div>
				</div>
			</div>
		</div>

		<CardGridSkeleton
			v-if="isPending(myCourses)"
			heading
			image
			:lines="4"
			footer
			class="mt-10"
		/>
		<div v-else-if="myCourses.data?.length" class="mt-10">
			<div class="flex items-center justify-between mb-3">
				<h2 class="font-semibold text-md text-ink-gray-9">
					{{
						myCourses.data[0].membership
							? __('My Courses')
							: __('Our Popular Courses')
					}}
				</h2>
				<router-link
					:to="{
						name: 'Courses',
					}"
				>
					<span class="flex items-center gap-x-1 text-ink-gray-6 text-xs">
						<span>
							{{ __('See all') }}
						</span>
						<span class="lucide-move-right size-3 rtl:rotate-180" />
					</span>
				</router-link>
			</div>
			<div
				class="grid grid-cols-1 @lg:grid-cols-2 @4xl:grid-cols-3 @6xl:grid-cols-4 gap-5"
			>
				<CourseCard
					v-for="course in myCourses.data"
					:key="course.name"
					:course="course"
					:to="{ name: 'CourseDetail', params: { courseName: course.name } }"
				/>
			</div>
		</div>

		<CardGridSkeleton
			v-if="isPending(myBatches)"
			heading
			:count="4"
			:lines="7"
			footer
			class="mt-10"
		/>
		<div v-else-if="myBatches.data?.length" class="mt-10">
			<div class="flex items-center justify-between mb-3">
				<h2 class="font-semibold text-md text-ink-gray-9">
					{{
						myBatches.data?.[0].is_student
							? __('My Batches')
							: __('Our Upcoming Batches')
					}}
				</h2>
				<router-link
					:to="{
						name: 'Batches',
					}"
				>
					<span class="flex items-center gap-x-1 text-ink-gray-6 text-xs">
						<span>
							{{ __('See all') }}
						</span>
						<span class="lucide-move-right size-3 rtl:rotate-180" />
					</span>
				</router-link>
			</div>
			<div
				class="grid grid-cols-1 @lg:grid-cols-2 @4xl:grid-cols-3 @6xl:grid-cols-4 gap-5"
			>
				<BatchCard
					v-for="batch in myBatches.data"
					:key="batch.name"
					:batch="batch"
					:to="{ name: 'BatchDetail', params: { batchName: batch.name } }"
				/>
			</div>
		</div>
	</div>
</template>
<script setup lang="ts">
import { inject, watch } from 'vue'
import { createResource } from 'frappe-ui'
import CourseCard from '@/components/CourseCard.vue'
import BatchCard from '@/pages/Batches/components/BatchCard.vue'
import UpcomingEvaluations from '@/components/UpcomingEvaluations.vue'
import LiveClassCard from '@/pages/Home/LiveClassCard.vue'
import CardGridSkeleton from '@/components/Skeletons/CardGridSkeleton.vue'
import { isPending } from '@/pages/Home/pending'

const user = inject<any>('$user')

const props = defineProps<{
	myLiveClasses: any
}>()

const myCourses = createResource({
	url: 'lms.lms.api.get_my_courses',
	auto: true,
})

const myBatches = createResource({
	url: 'lms.lms.api.get_my_batches',
	auto: true,
})

const emit = defineEmits<{ pending: [boolean] }>()

watch(
	() => isPending(myCourses) || isPending(myBatches),
	(pending) => emit('pending', pending),
	{ immediate: true }
)
</script>
