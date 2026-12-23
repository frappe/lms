<template>
	<article
		v-if="course.title"
		v-prefetch="coursePageQueries"
		class="relative isolate flex h-full flex-col rounded-6 border border-outline-gray-2 bg-surface-base p-2 transition hover:border-outline-gray-3 hover:shadow-sm"
	>
		<CourseThumbnail
			class="relative flex h-40 shrink-0 items-center justify-center rounded-4"
			:image="course.image ? encodeURI(course.image) : null"
			:color="course.card_gradient"
			:icon="course.icon"
		>
			<!-- Learners meet Lumi in it: say so on the card, as for a featured course. -->
			<span
				v-if="course.built_with_ai"
				class="absolute start-2 top-2 flex items-center gap-1 rounded-full bg-surface-base px-2 py-0.5 text-p-xs text-ink-gray-8 shadow-sm"
			>
				<span
					class="lucide-sparkles size-3 text-ink-gray-6"
					aria-hidden="true"
				/>
				{{ __('With Lumi') }}
			</span>
			<span
				v-if="course.featured"
				class="absolute end-2 top-2 flex items-center gap-1 rounded-full bg-surface-base px-2 py-0.5 text-p-xs text-ink-gray-8 shadow-sm"
			>
				<span class="lucide-award size-3 text-ink-gray-6" aria-hidden="true" />
				{{ __('Featured') }}
			</span>
		</CourseThumbnail>

		<div class="flex flex-1 flex-col gap-1.5 px-2 pb-1.5 pt-3">
			<!-- With no category or status to show, the title moves up and the instructors sit beside it. -->
			<div class="flex items-start justify-between gap-2">
				<h3
					class="line-clamp-2 text-base-semibold leading-snug text-ink-gray-9"
				>
					<CardLink :to="to" :external="external">{{ course.title }}</CardLink>
				</h3>
				<CardInstructors
					v-if="!hasTopLine"
					class="shrink-0"
					:instructors="course.instructors"
				/>
			</div>
			<p
				v-if="course.short_introduction"
				class="line-clamp-2 text-p-sm text-ink-gray-6"
			>
				{{ course.short_introduction }}
			</p>

			<!-- First visually, after the title in reading and tab order. -->
			<div
				v-if="hasTopLine"
				class="order-first flex min-h-6 items-center justify-between gap-2"
			>
				<span
					class="flex min-w-0 items-center gap-1.5 text-2xs-medium uppercase tracking-wide text-ink-gray-6"
				>
					<Badge
						v-if="isDraft"
						theme="amber"
						size="sm"
						:label="__('Draft')"
						class="normal-case tracking-normal"
					/>
					<Badge
						v-if="course.example"
						theme="gray"
						size="sm"
						:label="__('Example')"
						class="normal-case tracking-normal"
					/>
					<span v-if="course.category" class="truncate">
						{{ course.category }}
					</span>
				</span>
				<CardInstructors :instructors="course.instructors" />
			</div>

			<div
				v-if="hasFooter"
				class="mt-auto flex items-center gap-4 pt-3 text-p-sm text-ink-gray-6"
			>
				<template v-if="progress !== null">
					<ProgressBar
						class="flex-1"
						:progress="progress"
						:label="__('Course progress')"
					/>
					<span class="tabular-nums">{{ Math.ceil(progress) }}%</span>
				</template>
				<template v-else>
					<span v-if="hasRating" class="flex items-center gap-1">
						<span class="lucide-star size-4" aria-hidden="true" />
						<span aria-hidden="true">{{ formatRating(course.rating) }}</span>
						<span class="sr-only">
							{{ __('Rated {0} out of 5').format(formatRating(course.rating)) }}
						</span>
					</span>
					<span v-if="hasCertificate" class="flex min-w-0 items-center gap-1">
						<span class="lucide-circle-check size-4" aria-hidden="true" />
						<span class="truncate">{{ __('Certificate') }}</span>
					</span>
					<!-- Only a price is worth showing; a course with none is free. -->
					<span
						v-if="course.paid_course"
						class="ms-auto shrink-0 text-sm-semibold text-ink-gray-9"
					>
						{{ course.price }}
					</span>
				</template>
			</div>
		</div>
	</article>
</template>
<script setup>
import { Badge } from 'frappe-ui'
import { computed } from 'vue'
import { sessionStore } from '@/stores/session'
import { formatRating } from '@/utils'
import CardLink from '@/components/CardLink.vue'
import { courseDetailsQuery, courseOutlineQuery } from '@/data/queries/courses'
import { vPrefetch } from '@/directives/prefetch'
import CourseThumbnail from '@/components/Courses/CourseThumbnail.vue'
import ProgressBar from '@/components/ProgressBar.vue'
import CardInstructors from '@/components/CardInstructors.vue'

const { user } = sessionStore()

const props = defineProps({
	course: {
		type: Object,
		default: null,
	},
	to: {
		type: [Object, String],
		default: null,
	},
	external: {
		type: Boolean,
		default: false,
	},
})

const progress = computed(() =>
	user && props.course.membership ? props.course.membership.progress || 0 : null
)

// What the course page reads first, the outline with progress as it will ask.
const coursePageQueries = computed(() =>
	props.to?.name === 'CourseDetail'
		? [
				courseDetailsQuery(props.course.name),
				courseOutlineQuery(props.course.name, {
					progress: Boolean(props.course.membership),
				}),
		  ]
		: null
)

const hasRating = computed(() => Number(props.course.rating) > 0)

const hasCertificate = computed(() =>
	Boolean(props.course.enable_certification || props.course.paid_certificate)
)
// Nothing to show at the foot of a free course with no rating or certificate: no empty row.
const hasFooter = computed(
	() =>
		progress.value !== null ||
		hasRating.value ||
		hasCertificate.value ||
		Boolean(props.course.paid_course)
)

// Draft, Example and the category share the card's top line.
const hasTopLine = computed(() =>
	Boolean(props.course.category || isDraft.value || props.course.example)
)

const isDraft = computed(
	() => 'published' in props.course && !props.course.published
)
</script>
