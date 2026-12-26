import { useMutation, useQueryClient } from "@tanstack/react-query";
import { apiUrl } from "@/lib/api-base";

/** What the open and favorite routes need. `link` is a resrec:/// or ressession:/// URI. */
export interface LinkInfo {
	link: string;
	name?: string | null;
	owner_name?: string | null;
	thumbnail_url?: string | null;
}

export interface LiveSession {
	sessionId: string;
	name?: string;
	activeUsers?: number;
	maxUsers?: number;
	accessLevel?: string;
	hostUsername?: string;
	thumbnailUrl?: string | null;
	correspondingWorldId?: { recordId?: string; ownerId?: string } | null;
}

/** Names carry Resonite rich-text tags (<color=...>, <size=...>). */
export function plainName(name: string | null | undefined): string {
	return (name ?? "").replace(/<[^>]*>/g, "").trim();
}

export function sessionLink(s: LiveSession): LinkInfo {
	return {
		link: `ressession:///${s.sessionId}`,
		name: plainName(s.name) || s.sessionId,
		owner_name: s.hostUsername,
		thumbnail_url: s.thumbnailUrl,
	};
}

export async function requestJson<T>(
	path: string,
	init?: RequestInit,
): Promise<T> {
	const r = await fetch(apiUrl(path), init);
	const data = await r.json().catch(() => null);
	if (!r.ok) {
		const detail = data?.detail;
		throw new Error(
			typeof detail === "string" ? detail : `Request failed (${r.status})`,
		);
	}
	return data as T;
}

export function postJson<T>(path: string, body: unknown): Promise<T> {
	return requestJson<T>(path, {
		method: "POST",
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify(body),
	});
}

/** Hand a world or session link to Resonite on the PC that runs the backend. */
export function useOpenLink() {
	const queryClient = useQueryClient();
	return useMutation({
		mutationFn: (info: LinkInfo) =>
			postJson<{ message: string }>("/api/worlds/open", info),
		onSuccess: () =>
			queryClient.invalidateQueries({ queryKey: ["worlds-history"] }),
	});
}
