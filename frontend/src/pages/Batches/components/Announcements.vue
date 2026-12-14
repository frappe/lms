<template>
	<div class="mx-auto mt-5 flex w-[90%] flex-1 flex-col lg:w-[75%]">
		<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
		<CardGridSkeleton
			v-if="!announcements && communications.isValidating"
			heading
			:count="2"
			:lines="3"
			columns=""
			:empty="canAnnounce && !hasStudents"
		/>
		<h2
			v-if="announcements?.length"
			class="text-ink-gray-9 text-lg-semibold mb-5"
		>
			{{ __('Announcements') }}
		</h2>
		<ul v-if="announcements?.length" class="list-none">
			<li v-for="comm in announcements" :key="comm.name">
				<div class="mb-8">
					<div class="flex items-center justify-between mb-2">
						<div class="flex items-center">
							<Avatar :label="comm.sender_full_name" size="lg" />
							<div class="ms-2 text-ink-gray-7">
								{{ comm.sender_full_name }}
							</div>
						</div>
						<div class="text-sm">
							{{ timeAgo(comm.communication_date) }}
						</div>
					</div>
					<div
						class="prose prose-sm bg-surface-sidebar !min-w-full px-4 py-2 rounded-5"
						v-safe-html:rich="comm.content"
					></div>
				</div>
			</li>
		</ul>
		<EmptyStateLayout
			v-else-if="announcements && canAnnounce && !hasStudents"
			name="Announcements"
			icon="lucide-users"
			width="lg"
			:title="__('No one to announce to yet')"
			:description="
				__(
					'Announcements reach everyone enrolled in this batch. Enroll students first, then send them updates like a schedule change or a class reminder.'
				)
			"
		>
			<Button
				variant="subtle"
				:label="__('Enroll Students')"
				@click="enrollStudents"
			>
				<template #prefix>
					<span class="lucide-plus size-4" />
				</template>
			</Button>
		</EmptyStateLayout>
		<EmptyStateLayout
			v-else-if="announcements"
			name="Announcements"
			icon="lucide-mail"
			width="lg"
			:title="__('No announcements yet')"
			:description="
				canAnnounce
					? __(
							'Send everyone in this batch a message, like a schedule change or a reminder before a live class.'
					  )
					: __('Messages from your instructors about this batch show up here.')
			"
		>
			<Button
				v-if="canAnnounce"
				variant="subtle"
				:label="__('Make Announcement')"
				@click="
					openBatchForm(router, 'NewAnnouncement', batch.data.name, route.hash)
				"
			>
				<template #prefix>
					<span class="lucide-send size-4" />
				</template>
			</Button>
		</EmptyStateLayout>
	</div>
</template>
<script setup>
import { Avatar, Button } from 'frappe-ui'
import { computed, inject, reactive } from 'vue'
import { useFrappeGetCall } from '@/data'
import { useRoute, useRouter } from 'vue-router'
import { timeAgo } from '@/utils'
import EmptyStateLayout from '@/components/Layouts/EmptyStateLayout.vue'
import CardGridSkeleton from '@/components/Skeletons/CardGridSkeleton.vue'
import { useLoadingAnnouncement } from '@/utils/a11y'
import { openBatchForm } from '@/composables/useBatchForms'

const props = defineProps({
	batch: {
		type: Object,
		required: true,
	},
})

const user = inject('$user')
const router = useRouter()
const route = useRoute()

// Same people as the header's Make Announcement button.
const canAnnounce = computed(
	() =>
		!window.read_only_mode &&
		Boolean(user.data?.is_moderator || props.batch.data?.can_manage)
)

const hasStudents = computed(() => Boolean(props.batch.data?.student_count))

// Students are enrolled from the dashboard, so open the form over that tab.
function enrollStudents() {
	openBatchForm(router, 'NewBatchStudent', props.batch.data.name, '#dashboard')
}

const communications = reactive(
	useFrappeGetCall(
		'lms.lms.batches.announcements.get_announcements',
		() => ({ batch: props.batch.data?.name }),
		undefined,
		{ persist: true }
	)
)
const announcements = computed(() => communications.data?.message)

const loadingAnnouncement = useLoadingAnnouncement(
	() => !announcements.value && communications.isValidating,
	() => __('Announcements loaded')
)
</script>
<style>
.prose-sm p {
	margin: 0 0 0.5rem;
}
</style>
