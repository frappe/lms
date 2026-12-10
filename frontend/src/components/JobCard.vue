<template>
	<div
		class="flex flex-col border rounded-5 p-3 h-full hover:border-outline-gray-3"
	>
		<div class="flex gap-x-4 mb-4">
			<!-- Words wrap whole. Only a word longer than the card breaks, so a title never ends on
			     one stray letter. -->
			<div class="flex min-w-0 flex-1 flex-col space-y-2 break-words">
				<div class="text-lg-semibold text-ink-gray-9">
					{{ job.company_name }}
				</div>
				<span class="font-medium text-ink-gray-7 leading-5">
					{{ job.job_title }}
				</span>
				<div class="flex items-center gap-x-1 text-sm text-ink-gray-7">
					<span class="lucide-map-pin size-3" />
					<span>
						{{ job.location }}{{ job.country ? `, ${__(job.country)}` : '' }}
					</span>
				</div>
				<div
					v-if="job.applicants"
					class="flex items-center gap-x-1 text-sm text-ink-gray-7"
				>
					<span class="lucide-user size-3" />
					<span>
						{{
							job.applicants > 1
								? __('{0} applicants').format(job.applicants)
								: __('1 applicant')
						}}
					</span>
				</div>
			</div>
		</div>
		<div class="flex gap-x-2 items-center mt-auto">
			<Badge>
				{{ __(job.type) }}
			</Badge>
			<Badge v-if="job.work_mode">
				{{ __(job.work_mode) }}
			</Badge>
			<Badge>
				{{ serverTime(job.creation).fromNow() }}
			</Badge>
		</div>
	</div>
</template>
<script setup>
import { Badge } from 'frappe-ui'
import { serverTime } from '@/utils/dayjs'

const props = defineProps({
	job: {
		type: Object,
		default: null,
	},
})
</script>
<style>
.description {
	display: -webkit-box;
	-webkit-line-clamp: 2;
	-webkit-box-orient: vertical;
	text-overflow: ellipsis;
	width: 100%;
	overflow: hidden;
	margin-top: auto;
	line-height: 1.5;
}
</style>
