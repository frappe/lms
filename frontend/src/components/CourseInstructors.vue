<template>
	<div class="flex items-center">
		<span
			class="h-6 me-1"
			:class="{ 'avatar-group overlap': instructors.length > 1 }"
		>
			<template v-for="instructor in instructors" :key="instructor.username">
				<InstructorHoverCard
					v-if="instructors.length > MAX_NAMED"
					:instructor="instructor"
				>
					<UserAvatar :user="instructor" />
				</InstructorHoverCard>
				<UserAvatar v-else :user="instructor" />
			</template>
		</span>
		<!-- z-[1] lifts the links over a card's full-card link and keeps them
		     under the sticky page header (z-10) when a lesson scrolls. -->
		<div class="text-ink-gray-7">
			<template
				v-for="(instructor, index) in named"
				:key="instructor.username || index"
			>
				<template v-if="index">
					{{ index === named.length - 1 && !others ? ` ${__('and')} ` : ', ' }}
				</template>
				<InstructorHoverCard v-if="isSignedIn" :instructor="instructor">
					<component
						:is="instructor.username ? 'router-link' : 'span'"
						v-bind="linkProps(instructor)"
						class="underline decoration-dotted underline-offset-4"
					>
						{{ displayName(instructor) }}
					</component>
				</InstructorHoverCard>
				<component
					v-else
					:is="instructor.username ? 'router-link' : 'span'"
					v-bind="linkProps(instructor)"
				>
					{{ displayName(instructor) }}
				</component>
			</template>
			<template v-if="others">
				{{ ` ${__('and {0} others').format(others)}` }}
			</template>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, inject } from 'vue'
import InstructorHoverCard from '@/components/InstructorHoverCard.vue'
import UserAvatar from '@/components/UserAvatar.vue'
import type { CourseInstructorInfo, SessionUser } from '@/types'

/**
 * Avatars, then up to three instructors by name; more collapse to "and N others".
 * Signed-in users get each named instructor's card on hover.
 */
const props = defineProps<{ instructors: CourseInstructorInfo[] }>()

const user = inject<SessionUser | undefined>('$user', undefined)

const isSignedIn = computed(() => Boolean(user?.data?.name))

const MAX_NAMED = 3

const named = computed(() =>
	props.instructors.length > MAX_NAMED
		? props.instructors.slice(0, 1)
		: props.instructors
)

const others = computed(() =>
	props.instructors.length > MAX_NAMED ? props.instructors.length - 1 : 0
)

const displayName = (instructor: CourseInstructorInfo): string =>
	props.instructors.length === 1
		? instructor.full_name || ''
		: instructor.first_name || instructor.full_name || ''

const linkProps = (instructor: CourseInstructorInfo) =>
	instructor.username
		? {
				to: { name: 'Profile', params: { username: instructor.username } },
				class: 'relative z-[1] text-ink-gray-7 hover:text-ink-gray-9',
		  }
		: {}
</script>
<style>
.avatar-group {
	display: inline-flex;
	align-items: center;
}

.avatar-group .avatar {
	transition: margin 0.1s ease-in-out;
}

.avatar-group.overlap .avatar + .avatar {
	margin-inline-start: calc(-8px);
}
</style>
