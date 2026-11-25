<template>
	<div
		class="flex h-full flex-col items-center justify-center gap-5 bg-surface-gray-3 p-10"
	>
		<div
			inert
			aria-hidden="true"
			class="w-full max-w-[860px] select-none overflow-hidden rounded-8 border border-outline-gray-2 bg-surface-base shadow-2xl [zoom:0.7]"
		>
			<div
				class="flex items-center gap-3 border-b border-outline-gray-1 bg-surface-gray-1 px-4 py-3"
			>
				<div class="flex gap-1.5">
					<span
						v-for="dot in 3"
						:key="dot"
						class="size-3 rounded-full bg-surface-gray-3"
					/>
<<<<<<< HEAD
=======
				</template>
			</div>
			<div class="mt-auto flex flex-col gap-1 px-2 pb-2">
				<SidebarCollapseButton />
			</div>
		</Sidebar>
		<div class="flex min-w-0 flex-1 flex-col overflow-hidden">
			<SetupPreviewSwap>
				<div
					:key="view + usage + Boolean(landing)"
					class="flex min-h-0 flex-1 flex-col"
					:class="[
						ACTIVE_TAB_ON_ITSELF,
						!handingOver && 'app-columns',
						staffUpdated && 'staff-updated',
					]"
				>
					<ListPage
						v-if="view === 'Courses'"
						:breadcrumbs="[{ label: __('Courses') }]"
						:title="__('All Courses')"
						:rows="landing?.rows || courses"
						:total-count="(landing?.rows || courses).length"
						:loading="false"
						:empty-name="__('Courses')"
						empty-icon="lucide-book-open"
					>
						<template #actions>
							<Popover
								:open="menuShown"
								trigger="manual"
								align="end"
								:portal-to="root || undefined"
								:auto-focus="false"
								:dismissible="false"
							>
								<template #trigger>
									<Button
										variant="subtle"
										class="ring-outline-gray-4 transition-[box-shadow,transform,background-color] duration-150"
										:class="[
											importOpen && 'ring-2',
											pressing && 'scale-95 !bg-surface-gray-4',
										]"
									>
										{{ __('Import') }}
									</Button>
								</template>
								<div class="flex flex-col gap-0.5 p-1.5">
									<ItemListRow
										v-for="option in importOptions"
										:key="option.label"
										:active="option.active"
										class="transition-colors duration-500"
									>
										<template #prefix>
											<span
												:class="option.icon"
												class="size-4 shrink-0 text-ink-gray-6"
											/>
										</template>
										{{ option.label }}
									</ItemListRow>
								</div>
							</Popover>
							<Button
								variant="solid"
								class="ring-outline-gray-4 transition-shadow duration-300"
								:class="fromScratch && 'ring-2'"
							>
								<template #prefix>
									<span class="lucide-plus size-4" />
								</template>
								{{ __('New Course') }}
							</Button>
						</template>
						<template #filters>
							<TabButtons
								:options="courseTabs"
								:model-value="'live'"
								class="!w-fit shrink-0"
							/>
							<FormControl
								:placeholder="__('Search')"
								:aria-label="__('Search')"
								type="text"
							>
								<template #prefix>
									<span class="lucide-search size-4 text-ink-gray-5" />
								</template>
							</FormControl>
							<ToggleFilter
								:modelValue="goal === CERTIFICATE && !landing"
								:label="__('Certification')"
								:mobileLabel="__('Certification available')"
							/>
						</template>
						<template #card="{ row }">
							<div class="relative h-full" data-preview-cursor="card">
								<CourseCard :course="row" />
								<Badge v-if="examples" v-bind="EXAMPLE_BADGE" />
							</div>
						</template>
					</ListPage>
					<ListPage
						v-else
						:breadcrumbs="[{ label: __('Batches') }]"
						:title="__('Active Batches')"
						:rows="landing?.rows || [batch]"
						:total-count="(landing?.rows || [batch]).length"
						:loading="false"
						:empty-name="__('Batches')"
						empty-icon="lucide-users"
					>
						<template #actions>
							<Button variant="subtle">{{ __('Import') }}</Button>
							<Button variant="solid">
								<template #prefix>
									<span class="lucide-plus size-4" />
								</template>
								{{ __('New Batch') }}
							</Button>
						</template>
						<template #filters>
							<TabButtons
								:options="batchTabs"
								:model-value="'active'"
								class="!w-fit shrink-0"
							/>
							<FormControl
								:placeholder="__('Search')"
								:aria-label="__('Search')"
								type="text"
							>
								<template #prefix>
									<span class="lucide-search size-4 text-ink-gray-5" />
								</template>
							</FormControl>
						</template>
						<template #card="{ row }">
							<div class="relative h-full" data-preview-cursor="card">
								<BatchCard :batch="row" />
								<Badge v-if="examples" v-bind="EXAMPLE_BADGE" />
							</div>
						</template>
					</ListPage>
>>>>>>> 7588429 (fix(setup): preview cards match the app's width and the page size pill sits on its tab)
				</div>
				<div
					class="mx-auto w-80 truncate rounded-6 border border-outline-gray-1 bg-surface-base px-3 py-1 text-center text-sm text-ink-gray-6"
				>
					{{ address }}
				</div>
			</div>

			<div class="flex h-[560px]">
				<nav
					class="flex w-52 shrink-0 flex-col border-e border-outline-gray-1 bg-surface-sidebar p-2 text-base text-ink-gray-7"
				>
					<div
						class="flex items-center gap-2 px-2 pb-3 pt-1.5 font-semibold text-ink-gray-9"
					>
						<LMSLogo class="size-7" />
						<div class="min-w-0 flex-1 leading-tight">
							<div class="truncate">{{ __('Learning') }}</div>
							<div class="truncate text-sm font-normal text-ink-gray-6">
								{{ userName || __('Your site') }}
							</div>
						</div>
						<span class="lucide-chevron-down size-4 text-ink-gray-5" />
					</div>
					<div
						v-for="link in topLinks"
						:key="link.label"
						class="flex items-center gap-2 rounded-4 px-2 py-1.5"
						:class="link.active && 'bg-surface-base text-ink-gray-9 shadow-sm'"
					>
						<span :class="link.icon" class="size-4" />
						{{ link.label }}
					</div>
					<div class="px-2 pb-1 pt-4 text-sm text-ink-gray-6">
						{{ __('Learn') }}
					</div>
					<div
						v-for="link in learnLinks"
						:key="link.label"
						class="flex items-center gap-2 rounded-4 px-2 py-1.5"
					>
						<span :class="link.icon" class="size-4" />
						{{ link.label }}
					</div>
				</nav>

				<div class="flex min-w-0 flex-1 flex-col gap-6 p-7">
					<div class="flex items-end justify-between">
						<div>
							<div class="text-2xl-semibold text-ink-gray-9">
								{{ greeting }}
							</div>
							<div class="mt-1 text-base text-ink-gray-6">
								{{ __('Ten minutes today keeps you on track.') }}
							</div>
						</div>
						<Badge theme="amber" size="lg" label="4">
							<template #prefix>
								<span class="lucide-flame size-4" />
							</template>
						</Badge>
					</div>

					<div
						class="flex items-center gap-5 rounded-7 border border-outline-gray-2 p-5"
					>
						<div
							class="flex h-20 w-32 shrink-0 items-center justify-center rounded-6 bg-surface-green-1"
						>
							<span class="lucide-shield-check size-9 text-ink-green-6" />
						</div>
						<div class="min-w-0 flex-1">
							<div class="text-sm font-medium text-ink-green-6">
								{{ __('Pick up where you left off') }}
							</div>
							<div class="mt-1 text-lg-semibold text-ink-gray-9">
								{{ __('Onboarding for new hires') }}
							</div>
							<div class="mt-3 flex items-center gap-3">
								<Progress :value="60" size="sm" class="w-40 shrink-0" />
								<span class="whitespace-nowrap text-sm text-ink-gray-6">
									{{ __('3 of 5 done') }}
								</span>
							</div>
						</div>
						<Button variant="solid" :label="__('Continue')" />
					</div>

					<div class="flex items-start gap-5">
						<div class="min-w-0 flex-[1.6]">
							<div class="mb-2.5 text-base font-semibold text-ink-gray-9">
								{{ __('Your learning') }}
							</div>
							<div
								class="divide-y divide-outline-gray-1 rounded-7 border border-outline-gray-2"
							>
								<div
									v-for="item in items"
									:key="item.title"
									class="flex items-center gap-3 px-4 py-3"
								>
									<Badge
										:label="item.kind"
										:theme="item.theme"
										class="w-16 justify-center"
									/>
									<div class="min-w-0">
										<div class="truncate text-base font-medium text-ink-gray-9">
											{{ item.title }}
										</div>
										<div class="mt-0.5 truncate text-sm text-ink-gray-6">
											{{ item.meta }}
										</div>
									</div>
								</div>
							</div>
						</div>

						<div class="min-w-0 flex-1">
							<div class="mb-2.5 text-base font-semibold text-ink-gray-9">
								{{ __('Upcoming Live Classes') }}
							</div>
							<div
								class="flex flex-col gap-3 rounded-7 border border-outline-gray-2 p-3 text-base text-ink-gray-7"
							>
								<div>
									<div class="font-semibold text-ink-gray-9">
										{{ __('Meet your mentor') }}
									</div>
									<div class="mt-1 text-sm text-ink-gray-6">
										{{ __('Bring your questions from week one.') }}
									</div>
								</div>
								<div class="flex items-center gap-2">
									<span class="lucide-calendar size-4" />
									{{ __('Tuesday') }}
								</div>
								<div class="flex items-center gap-2">
									<span class="lucide-clock size-4" />
									{{ __('11:00 AM') }}
								</div>
								<Button :label="__('Join')">
									<template #prefix>
										<span class="lucide-video size-4" />
									</template>
								</Button>
							</div>
						</div>
					</div>
				</div>
			</div>
		</div>
		<p class="max-w-sm text-center text-p-sm text-ink-gray-7">
			{{
				__(
					'This is the home page your learners will see. It shows what to continue and what is coming up.'
				)
			}}
		</p>
	</div>
</template>

<script setup>
import { Badge, Button, Progress } from 'frappe-ui'
import { computed, inject } from 'vue'
import LMSLogo from '@/components/Icons/LMSLogo.vue'

const user = inject('$user')

const address = `${window.location.host}/lms`

const userName = computed(() =>
	user.data?.name === 'Administrator' ? '' : user.data?.full_name || ''
)

const greeting = computed(() => {
	const hour = new Date().getHours()
	const hello =
		hour < 12
			? __('Good morning')
			: hour < 17
			? __('Good afternoon')
			: __('Good evening')
	const name = userName.value.trim().split(/\s+/)[0]
	return name ? __('{0}, {1}', [hello, name]) : hello
})

const topLinks = [
	{ label: __('Home'), icon: 'lucide-home', active: true },
	{ label: __('Search'), icon: 'lucide-search' },
	{ label: __('Notifications'), icon: 'lucide-bell' },
]

const learnLinks = [
	{ label: __('Courses'), icon: 'lucide-book-open' },
	{ label: __('Programs'), icon: 'lucide-route' },
	{ label: __('Batches'), icon: 'lucide-users' },
	{ label: __('Certifications'), icon: 'lucide-graduation-cap' },
	{ label: __('Jobs'), icon: 'lucide-briefcase' },
]

const items = [
	{
		kind: __('Course'),
		theme: 'blue',
		title: __('Onboarding for new hires'),
		meta: __('3 of 5 done, 4 min left'),
	},
	{
		kind: __('Course'),
		theme: 'blue',
		title: __('Customer support basics'),
		meta: __('Chapter 2 of 6'),
	},
	{
		kind: __('Batch'),
		theme: 'amber',
		title: __('New manager programme'),
		meta: __('Next live class Tuesday'),
	},
]
</script>
<<<<<<< HEAD
=======

<style scoped>
/* The list's columns follow the browser width, which is the whole screen here, not the
   preview. Cards take the width the app gives them on this screen: the screen less the
   224px sidebar and the list's padding and gaps, over the app's three or four columns. */
.app-columns :deep(.grid.gap-5) {
	grid-template-columns: repeat(auto-fill, calc((100vw - 304px) / 3));
}
@media (min-width: 1536px) {
	.app-columns :deep(.grid.gap-5) {
		grid-template-columns: repeat(auto-fill, calc((100vw - 324px) / 4));
	}
}

/* The app's menus open in one quick fade. The preview's Import menu opens slower, growing
   from the button it drops from, so it reads as a click beside the question. */
@media (prefers-reduced-motion: no-preference) {
	.preview-app :deep([data-slot='content'][data-state='open']) {
		transform-origin: var(--reka-popover-content-transform-origin);
		animation: preview-menu-open 380ms cubic-bezier(0.16, 1, 0.3, 1);
	}

	/* A price shows up on the card when the goal is a paid course: it pops in inside a gray
	   border that fades, so the change is seen. The card's price is its only bold line in the
	   footer. An outline, not a border, so nothing around it moves. */
	.preview-app :deep(.gap-x-2 > .font-semibold) {
		border-radius: 0.375rem;
		outline: 1px solid transparent;
		outline-offset: 0.25rem;
		animation: preview-price-in 1800ms cubic-bezier(0.16, 1, 0.3, 1) backwards;
	}
}

@media (prefers-reduced-motion: no-preference) {
	/* An outline, not margin, padding or a border: the batch card spaces this row with its own
	   margin, and changing it made the row jump while lit. */
	.staff-updated :deep(.flex.avatar-group) {
		border-radius: 0.375rem;
		outline: 1px solid transparent;
		outline-offset: 0.25rem;
		animation: preview-staff-in 1800ms cubic-bezier(0.16, 1, 0.3, 1);
	}
}

@keyframes preview-staff-in {
	0% {
		transform: scale(0.94);
		outline-color: var(--outline-gray-4);
	}
	25% {
		transform: scale(1.05);
	}
	40% {
		transform: scale(1);
	}
	70% {
		outline-color: var(--outline-gray-4);
	}
	100% {
		outline-color: transparent;
	}
}

@keyframes preview-menu-open {
	from {
		opacity: 0;
		transform: translateY(-8px) scale(0.94);
	}
}

@keyframes preview-price-in {
	0% {
		opacity: 0;
		transform: scale(0.6);
		outline-color: var(--outline-gray-4);
	}
	25% {
		opacity: 1;
		transform: scale(1.12);
	}
	40% {
		transform: scale(1);
	}
	70% {
		outline-color: var(--outline-gray-4);
	}
	100% {
		outline-color: transparent;
	}
}
</style>
>>>>>>> 7588429 (fix(setup): preview cards match the app's width and the page size pill sits on its tab)
