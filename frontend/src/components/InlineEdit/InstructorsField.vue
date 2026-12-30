<template>
	<MultiLink
		ref="picker"
		v-model="instructors"
		doctype="User"
		:url="SEARCH_PEOPLE"
		:searchParams="{ doctype, role: 'Editor' }"
		:transform="toPersonOptions"
		:extraOptions="knownSelected"
		:placeholder="__('Add instructors')"
		:aria-label="triggerName"
		variant="ghost"
		v-bind="$attrs"
		class="rounded-4"
		:class="missingRing(missing)"
		:onCreate="openMemberModal"
	>
		<template #prefix>
			<div
				v-if="instructors.length"
				class="flex -space-x-1.5 rtl:space-x-reverse"
			>
				<Avatar
					v-for="person in visibleAvatars"
					:key="person.value"
					:image="person.image"
					:label="person.label"
					size="sm"
				/>
			</div>
			<span v-else class="lucide-user-plus size-4 text-ink-gray-5" />
		</template>
		<template #summary>
			<span :class="instructors.length ? 'text-ink-gray-7' : 'text-ink-gray-6'">
				{{ summary }}
			</span>
		</template>
		<template #item-prefix="{ item }">
			<Avatar :image="item.image" :label="item.label" size="sm" />
		</template>
		<template #item-label="{ item }">
			<div class="flex min-w-0 justify-between gap-2">
				<div class="truncate">{{ item.label }}</div>
				<div class="truncate text-p-xs text-ink-gray-6">
					{{ item.description }}
				</div>
			</div>
		</template>
	</MultiLink>
	<NewMemberModal
		v-model="showMemberModal"
		:defaultRoles="['course_creator']"
		@created="onMemberCreated"
	/>
</template>

<script setup lang="ts">
import { Avatar } from 'frappe-ui'
import { useFrappe } from '@/data'
import { computed, ref, useTemplateRef, watch } from 'vue'
import MultiLink from '@/components/Controls/MultiLink.vue'
import NewMemberModal from '@/components/Modals/NewMemberModal.vue'
import { missingRing } from '@/components/InlineEdit/fieldClasses'
import { summarisePeople } from '@/utils/peopleSummary'
import {
	SEARCH_PEOPLE,
	toPersonOptions,
	type PeopleDoctype,
	type PersonOption,
} from '@/utils/people'

/** Instructors as avatars and a name summary, picked in place. */
defineOptions({ inheritAttrs: false })
const props = defineProps<{ doctype: PeopleDoctype; missing?: boolean }>()
const instructors = defineModel<string[]>({ required: true })

const MAX_VISIBLE_AVATARS = 3

const picker = useTemplateRef<{ reload: () => void }>('picker')
const showMemberModal = ref(false)
const known = ref(new Map<string, PersonOption>())

// Saved instructors arrive as bare user ids; look up their names and avatars.
const { call } = useFrappe()
// A failed lookup leaves the ids shown as they are.
const lookUp = (): Promise<void> =>
	call
		.post<{ message: Record<string, unknown>[] }>(SEARCH_PEOPLE, {
			doctype: props.doctype,
			role: 'Editor',
			names: JSON.stringify(instructors.value),
		})
		.then(({ message }) => {
			const next = new Map(known.value)
			for (const option of toPersonOptions(message)) {
				if (option.value) next.set(option.value, option)
			}
			known.value = next
		})
		.catch(() => undefined)

watch(
	instructors,
	(ids) => {
		if (ids.some((id) => !known.value.has(id))) lookUp()
	},
	{ immediate: true }
)

const describe = (id: string): PersonOption =>
	known.value.get(id) ?? { label: id, value: id, image: '' }

const knownSelected = computed(() =>
	instructors.value.filter((id) => known.value.has(id)).map(describe)
)
const visibleAvatars = computed(() =>
	instructors.value.slice(0, MAX_VISIBLE_AVATARS).map(describe)
)
const summary = computed(() =>
	instructors.value.length
		? summarisePeople(instructors.value.map((id) => describe(id).label))
		: __('Add instructors')
)
// An aria-label replaces the visible text, so it has to carry who is picked
const triggerName = computed(() =>
	instructors.value.length
		? `${__('Instructors')}: ${summary.value}`
		: summary.value
)

function openMemberModal(close: () => void): void {
	close()
	showMemberModal.value = true
}

function onMemberCreated(user: { name: string }): void {
	instructors.value = [...instructors.value, user.name]
	picker.value?.reload()
}
</script>
