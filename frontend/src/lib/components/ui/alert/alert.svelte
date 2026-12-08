<script lang="ts" module>
	import { type VariantProps, tv } from "tailwind-variants";

	export const alertVariants = tv({
		base: "grid gap-0.5 rounded-lg border px-2.5 py-2 text-left text-sm has-data-[slot=alert-action]:relative has-data-[slot=alert-action]:pr-18 has-[>svg]:grid-cols-[auto_1fr] has-[>svg]:gap-x-2 *:[svg]:row-span-2 *:[svg]:translate-y-0.5 *:[svg]:text-current *:[svg:not([class*='size-'])]:size-4 group/alert relative w-full",
		variants: {
			variant: {
				default: "bg-white text-slate-900 border-blue-200 border-l-4 border-l-blue-600 *:data-[slot=alert-title]:text-blue-700 *:data-[slot=alert-description]:text-slate-600 *:[svg]:text-blue-600",
				info: "bg-white text-slate-900 border-blue-200 border-l-4 border-l-blue-600 *:data-[slot=alert-title]:text-blue-700 *:data-[slot=alert-description]:text-slate-600 *:[svg]:text-blue-600",
				warning: "bg-white text-slate-900 border-yellow-300 border-l-4 border-l-yellow-500 *:data-[slot=alert-title]:text-yellow-700 *:data-[slot=alert-description]:text-slate-600 *:[svg]:text-yellow-600",
				destructive: "bg-white text-slate-900 border-red-200 border-l-4 border-l-red-600 *:data-[slot=alert-title]:text-red-700 *:data-[slot=alert-description]:text-slate-600 *:[svg]:text-red-600",
			},
		},
		defaultVariants: {
			variant: "default",
		},
	});

	export type AlertVariant = VariantProps<typeof alertVariants>["variant"];
</script>

<script lang="ts">
	import { cn, type WithElementRef } from "$lib/utils.js";
	import type { HTMLAttributes } from "svelte/elements";

	let {
		ref = $bindable(null),
		class: className,
		variant = "default",
		children,
		...restProps
	}: WithElementRef<HTMLAttributes<HTMLDivElement>> & {
		variant?: AlertVariant;
	} = $props();
</script>

<div
	bind:this={ref}
	data-slot="alert"
	role="alert"
	class={cn(alertVariants({ variant }), className)}
	{...restProps}
>
	{@render children?.()}
</div>
