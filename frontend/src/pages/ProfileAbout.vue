<template>
	<div class="mt-7 mb-10">
		<h2 class="mb-3 text-lg-semibold text-ink-gray-9">
			{{ __('About') }}
		</h2>
		<div
			v-if="profile.data.bio"
			v-safe-html:bio="decodeEntities(profile.data.bio)"
			class="ProseMirror prose prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2 prose-sm max-w-none !whitespace-normal"
		></div>
		<div v-else class="text-ink-gray-7 text-sm italic">
			{{ __('No introduction') }}
		</div>
	</div>
	<div
		v-if="badgesLoading"
		class="mt-7 mb-10 motion-safe:animate-pulse"
		aria-hidden="true"
		data-testid="badges-skeleton"
	>
		<SkeletonText text="text-lg-semibold" width="w-32" class="mb-3" strong />
		<div class="grid grid-cols-2 @2xl:grid-cols-3 @4xl:grid-cols-5 gap-4">
			<div
				v-for="i in 5"
				:key="i"
				class="size-[80px] rounded-full bg-surface-gray-2"
			/>
		</div>
	</div>
	<div v-else-if="badgesError" class="mt-7 mb-10">
		<h2 class="mb-3 text-lg-semibold text-ink-gray-9">
			{{ __('Achievements') }}
		</h2>
		<LoadError :error="badgesError" compact @retry="badgesCall.mutate()" />
	</div>
	<div class="mt-7 mb-10" v-else-if="badges?.length">
		<h2 class="mb-3 text-lg-semibold text-ink-gray-9">
			{{ __('Achievements') }}
		</h2>
		<div class="grid grid-cols-2 @2xl:grid-cols-3 @4xl:grid-cols-5 gap-4">
			<div v-for="badge in badges" :key="badge.badge">
				<HoverCard :leave-delay="10">
					<template #trigger>
						<div class="relative">
							<img
								:src="safeUrl(badge.badge_image)"
								:alt="badge.badge"
								class="h-[80px]"
							/>
							<div
								v-if="badge.count > 1"
								class="flex items-end bg-surface-gray-2 p-2 text-xs-semibold rounded-full absolute end-0 bottom-0"
							>
								<span>
									<span class="lucide-x size-3" />
								</span>
								{{ badge.count }}
							</div>
						</div>
					</template>
					<template #default>
						<div class="w-[250px] text-base">
							<div class="bg-surface-gray-2 rounded-t-5 py-5">
								<img
									:src="safeUrl(badge.badge_image)"
									:alt="badge.badge"
									class="h-[200px] mx-auto"
								/>
							</div>
							<div class="p-5">
								<div class="text-3xl-semibold mb-2">
									{{ badge.badge }}
								</div>
								<div class="leading-5 mb-4">
									{{ badge.badge_description }}
								</div>
								<div class="flex flex-col">
									<span class="text-xs-medium text-ink-gray-7 mb-1">
										{{ __('Issued on') }}:
									</span>
									{{ dayjs(badge.issued_on).format('DD MMM YYYY') }}
								</div>
								<div
									v-if="user.data?.username == profile.data?.username"
									class="flex flex-col mt-4"
								>
									<span class="text-xs-medium text-ink-gray-7 mb-1">
										{{ __('Share on') }}:
									</span>
									<div class="flex items-center gap-x-2">
										<Button
											variant="outline"
											size="sm"
											@click="shareOnSocial(badge, 'LinkedIn')"
										>
											<template #prefix>
												<LinkedinIcon class="h-3 w-3 text-ink-gray-7" />
											</template>
											<span class="text-xs">
												{{ __('LinkedIn') }}
											</span>
										</Button>
										<Button
											variant="outline"
											size="sm"
											@click="shareOnSocial(badge, 'Twitter')"
										>
											<template #prefix>
												<Twitter class="h-3 w-3 text-ink-gray-7" />
											</template>
											<span class="text-xs">
												{{ __('Twitter') }}
											</span>
										</Button>
									</div>
								</div>
							</div>
						</div>
					</template>
				</HoverCard>
			</div>
		</div>
	</div>
</template>
<script setup>
import { computed, inject } from 'vue'
import { HoverCard, Button } from 'frappe-ui'
import { useFrappeGetCall } from '@/data'
import { LinkedinIcon, Twitter } from '@/utils/lucideIcons'
import { sessionStore } from '@/stores/session'
import { decodeEntities } from '@/utils'
import { getLmsRoute } from '@/utils/basePath'
import { safeUrl } from '@/utils/safeUrl'
import { openExternal } from '@/utils/openExternal'
import LoadError from '@/components/LoadError.vue'
import SkeletonText from '@/components/Skeletons/SkeletonText.vue'

const dayjs = inject('$dayjs')
const user = inject('$user')
const { branding } = sessionStore()

const props = defineProps({
	profile: {
		type: Object,
		required: true,
	},
})

const badgesCall = useFrappeGetCall('lms.lms.profile.get_badges', {
	username: props.profile.data.username,
})
const badgesLoading = badgesCall.isLoading
const badgesError = badgesCall.error

// One row per badge, with how many times it was earned.
const badges = computed(() => {
	const data = badgesCall.data.value?.message
	if (!data) return data
	const grouped = Object.groupBy(data, ({ badge }) => badge)
	return Object.values(grouped).map((rows) => ({
		...rows[0],
		count: rows.length,
	}))
})

const shareOnSocial = (badge, medium) => {
	let shareUrl
	const url = encodeURIComponent(
		`${window.location.origin}${getLmsRoute(
			`user/${props.profile.data?.username}`
		)}`
	)
	const summary = __(
		'I am happy to announce that I earned the {0} badge on {1} at {2}'
	).format(
		badge.badge,
		dayjs(badge.issued_on).format('DD MMM YYYY'),
		branding.data?.app_name
	)

	if (medium == 'LinkedIn')
		shareUrl = `https://www.linkedin.com/shareArticle?mini=true&url=${url}&text=${summary}`
	else if (medium == 'Twitter')
		shareUrl = `https://twitter.com/intent/tweet?text=${summary}&url=${url}`

	openExternal(shareUrl)
}
</script>
