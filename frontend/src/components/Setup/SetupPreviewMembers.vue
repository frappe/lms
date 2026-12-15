<template>
	<div
		class="absolute inset-0 z-20 flex items-center justify-center bg-black-overlay-200 p-10 dark:bg-black-overlay-700"
	>
		<div
			class="relative flex h-full max-h-[860px] w-full max-w-5xl overflow-hidden rounded-7 bg-surface-elevation-1 shadow-xl"
		>
			<Button
				class="absolute end-1 top-1 z-30"
				variant="ghost"
				:label="__('Close')"
			>
				<template #icon>
					<span class="lucide-x size-4 text-ink-gray-9" />
				</template>
			</Button>
			<nav
				class="flex w-[220px] shrink-0 flex-col gap-4 border-e border-outline-gray-1 bg-surface-sidebar p-2"
			>
				<div
					v-for="(group, index) in NAV"
					:key="index"
					class="flex flex-col gap-0.5"
				>
					<div
						v-if="!index"
						class="flex h-7 items-center px-2 text-xs-medium text-ink-gray-6"
					>
						{{ __('Settings') }}
					</div>
					<div
						v-else
						class="flex h-7 items-center px-2 motion-safe:animate-pulse"
					>
						<div class="h-3 w-24 rounded-4 bg-surface-gray-3" />
					</div>
					<template v-for="(width, row) in group" :key="row">
						<div
							v-if="width"
							class="flex h-7 items-center gap-2 px-2 motion-safe:animate-pulse"
						>
							<div class="size-4 rounded-4 bg-surface-gray-3" />
							<div class="h-3 rounded-4 bg-surface-gray-3" :class="width" />
						</div>
						<div
							v-else
							class="flex h-7 items-center gap-2 rounded-4 bg-surface-elevation-3 px-2 text-base text-ink-gray-7 shadow-sm"
						>
							<span class="lucide-user size-4 shrink-0 text-ink-gray-7" />
							<span class="text-p-sm text-ink-gray-7">{{ __('Users') }}</span>
						</div>
					</template>
				</div>
			</nav>
			<div class="min-w-0 flex-1">
				<SettingsList
					:title="__('Users')"
					:columns="columns"
					:rows="rows"
					:empty-name="__('Users')"
					searchable
					empty-icon="lucide-user"
				>
					<template #header-bottom>
						<Select model-value="All" class="w-40" :options="roleOptions()" />
					</template>
				</SettingsList>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import { Button, Select } from 'frappe-ui'
import { computed } from 'vue'
import SettingsList from '@/components/Layouts/settings/desktop/SettingsList.vue'
import {
	memberColumns,
	roleOptions,
} from '@/components/Settings/Members/members'
import type { SettingsListRow } from '@/types'

/**
 * Settings > Users on the invite question: the owner, then each person being
 * invited, as the list will show them. The rest of the dialog stays grey.
 */
const props = defineProps<{
	owner: { name: string; email: string }
	invitees: { email: string; role: string }[]
}>()

// Bar widths of the nav rows around Users, which is the empty slot. Users is first here,
// though not in the app, so the eye lands on it.
const NAV = [
	['', 'w-20', 'w-16'],
	['w-16', 'w-14'],
	['w-20', 'w-24', 'w-14', 'w-20'],
]
// What setup gives the owner (SETUP_ROLES in onboarding.py).
const OWNER_ROLES = ['Moderator', 'Course Creator']

const noop = () => {}
// The list as Settings > Users draws it, row menus included.
const columns = memberColumns({ profile: noop, remove: noop })

const rows = computed<SettingsListRow[]>(() => [
	{
		name: props.owner.email,
		full_name: props.owner.name,
		email: props.owner.email,
		roles: OWNER_ROLES,
	},
	...props.invitees.map(({ email, role }) => ({
		name: email,
		full_name: nameFrom(email),
		email,
		roles: [role],
	})),
])

// michelle.dsouza@example.com shows as Michelle Dsouza, as the person would once signed up.
function nameFrom(email: string) {
	return email
		.split('@')[0]
		.split(/[._-]+/)
		.filter(Boolean)
		.map((part) => part[0].toUpperCase() + part.slice(1))
		.join(' ')
}
</script>
