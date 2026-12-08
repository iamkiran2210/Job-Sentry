<script lang="ts">
	import { Toaster as Sonner, type ToasterProps as SonnerProps } from "svelte-sonner";
	import Loader2Icon from '@lucide/svelte/icons/loader-2';
	import CircleCheckIcon from '@lucide/svelte/icons/circle-check';
	import OctagonXIcon from '@lucide/svelte/icons/octagon-x';
	import InfoIcon from '@lucide/svelte/icons/info';
	import TriangleAlertIcon from '@lucide/svelte/icons/triangle-alert';

	let { ...restProps }: SonnerProps = $props();
</script>

<Sonner
	theme="light"
	class="toaster group"
	style="--normal-bg: #ffffff; --normal-text: #172033; --normal-border: #e2e8f0;"
	toastOptions={{
		classes: {
			toast: "cn-toast",
			title: "cn-toast-title",
			description: "cn-toast-description",
			closeButton: "cn-toast-close",
		},
	}}
	{...restProps}
>
	{#snippet loadingIcon()}
		<Loader2Icon class="size-4 animate-spin text-blue-600" />
	{/snippet}
	{#snippet successIcon()}
		<CircleCheckIcon class="size-4 text-emerald-600" />
	{/snippet}
	{#snippet errorIcon()}
		<OctagonXIcon class="size-4 text-red-600" />
	{/snippet}
	{#snippet infoIcon()}
		<InfoIcon class="size-4 text-blue-600" />
	{/snippet}
	{#snippet warningIcon()}
		<TriangleAlertIcon class="size-4 text-yellow-500" />
	{/snippet}
</Sonner>
