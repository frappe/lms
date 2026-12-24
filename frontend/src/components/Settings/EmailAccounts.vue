<template>
	<div class="flex h-full min-h-0 flex-col p-8">
		<EmailAccounts
			doctype="Communication"
			v-model:dirty="dirty"
			@created="
				(service) => capture('email_account_created', { data: { service } })
			"
		/>
	</div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { EmailAccounts } from '@framework/ui/EmailAccounts'
import { useTelemetry } from '@framework/ui/telemetry/index'
import { useDirtyGuard } from '@/composables/useDirtyGuard'

const SIGN_IN_PARAMS = [
	'email_oauth',
	'email_oauth_mailbox',
	'email_oauth_provider',
]

const dirty = ref(false)
const { capture } = useTelemetry()
const route = useRoute()
const router = useRouter()

useDirtyGuard(() => dirty.value)

// The panel reads the sign-in result from the URL as it mounts and clears it
// behind the router's back; drop it from route.query too, or the next settings
// navigation, which carries the query, puts it back.
onMounted(() => {
	if (!SIGN_IN_PARAMS.some((param) => param in route.query)) return
	const query = { ...route.query }
	SIGN_IN_PARAMS.forEach((param) => delete query[param])
	router.replace({ query, hash: route.hash })
})
</script>
