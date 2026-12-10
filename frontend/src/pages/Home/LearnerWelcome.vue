<template>
	<div class="mx-auto flex max-w-[1080px] flex-col gap-8">
		<header>
			<h1 class="text-2xl-semibold text-ink-gray-9">
				{{ welcome(user.data?.full_name) }}
			</h1>
			<p class="mt-1.5 text-base text-ink-gray-6">
				{{
					hasAny
						? __('Pick something to start with.')
						: __(
								'Nothing to start yet. When someone shares a course with you, it shows up here.'
						  )
				}}
			</p>
		</header>

		<section
			v-if="courses.length"
			aria-labelledby="discover-courses"
			class="flex flex-col gap-3"
		>
			<h2 id="discover-courses" class="text-lg-semibold text-ink-gray-9">
				{{ __('Popular courses') }}
			</h2>
			<div class="grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
				<CourseCard
					v-for="course in courses"
					:key="course.name"
					:course="course"
					:to="{ name: 'CourseDetail', params: { courseName: course.name } }"
				/>
			</div>
		</section>

		<section
			v-if="batches.length"
			aria-labelledby="discover-batches"
			class="flex flex-col gap-3"
		>
			<h2 id="discover-batches" class="text-lg-semibold text-ink-gray-9">
				{{ __('Upcoming public batches') }}
			</h2>
			<div class="grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
				<BatchCard
					v-for="batch in batches"
					:key="batch.name"
					:batch="batch"
					:to="{ name: 'BatchDetail', params: { batchName: batch.name } }"
				/>
			</div>
		</section>
	</div>
</template>
<script setup lang="ts">
import { computed, inject } from 'vue'
import { createResource } from 'frappe-ui'
import CourseCard from '@/components/CourseCard.vue'
import BatchCard from '@/pages/Batches/components/BatchCard.vue'
import { welcome } from '@/pages/Home/greeting'

const user = inject<any>('$user')

const discover = createResource({
	url: 'lms.lms.home.learner.discover_home',
	method: 'GET',
	auto: true,
})

const courses = computed<any[]>(() => discover.data?.courses || [])
const batches = computed<any[]>(() => discover.data?.batches || [])

const hasAny = computed(
	() => !discover.fetched || courses.value.length + batches.value.length > 0
)
</script>
