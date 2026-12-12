<template>
	<div class="w-full p-5 sm:px-12 sm:py-10">
		<div
			v-if="isHomeLoading"
			class="flex flex-1 items-center justify-center py-20"
		>
			<LoadingIndicator class="size-5 text-ink-gray-5" />
		</div>
		<AdminHome
			v-else-if="isAdmin && currentTab === 'instructor'"
			:liveClasses="adminLiveClasses"
			:evals="adminEvals"
		/>
		<StudentHome
			v-else-if="currentTab === 'student'"
			:myLiveClasses="myLiveClasses"
			:streakInfo="streakInfo"
			:evalCount="evalCount"
			@streak="showStreakModal = true"
		/>
	</div>
	<Streak v-model="showStreakModal" :streakInfo="streakInfo" />
</template>
<script setup lang="ts">
import { computed, inject, onMounted, reactive, ref } from 'vue'
import { LoadingIndicator, usePageMeta } from 'frappe-ui'
import { useFrappe, useFrappeGetCall } from '@/data'
import { sessionStore } from '@/stores/session'
import StudentHome from '@/pages/Home/StudentHome.vue'
import AdminHome from '@/pages/Home/AdminHome.vue'
import Streak from '@/pages/Home/Streak.vue'

const user = inject<any>('$user')
const { brand } = sessionStore()
const evalCount = ref(0)
const currentTab = ref<'student' | 'instructor'>('student')
const showStreakModal = ref(false)

const { call } = useFrappe()

const fetchEvalCount = () => {
	call
		.post<{ message: unknown[] }>(
			'lms.lms.doctype.lms_certificate_request.lms_certificate_request.get_upcoming_evaluations'
		)
		.then(({ message }) => {
			evalCount.value = message.length
		})
		.catch(() => {
			evalCount.value = 0
		})
}

// The same people the server counts as running Learning (LEARNING_ADMIN_ROLES), plus
// instructors and evaluators, who get the instructor view of home.
const isAdmin = computed(() => {
	return (
		user.data?.is_system_manager ||
		user.data?.is_moderator ||
		user.data?.is_instructor ||
		user.data?.is_evaluator
	)
})

const isHomeLoading = computed(() => {
	if (isAdmin.value) {
		return adminLiveClasses.isLoading || adminEvals.isLoading
	}
	return myLiveClasses.isLoading
})

onMounted(() => {
	if (isAdmin.value) {
		currentTab.value = 'instructor'
	} else {
		currentTab.value = 'student'
		fetchEvalCount()
	}
})

// The children and Streak read these as `{ data }`. Which ones load is decided once, at setup.
const homeRead = (method: string, wanted: boolean) => {
	const read = useFrappeGetCall<{ message: any }>(wanted ? method : null)
	return reactive({
		data: computed(() => read.data.value?.message),
		isLoading: read.isLoading,
	})
}

const myLiveClasses = homeRead(
	'lms.lms.home.lists.get_my_live_classes',
	!isAdmin.value
)
const adminLiveClasses = homeRead(
	'lms.lms.home.lists.get_admin_live_classes',
	isAdmin.value
)
const adminEvals = homeRead('lms.lms.home.lists.get_admin_evals', isAdmin.value)
const streakInfo = homeRead('lms.lms.profile.get_streak_info', true)

usePageMeta(() => {
	return {
		title: __('Home'),
		icon: brand.favicon,
	}
})
</script>
