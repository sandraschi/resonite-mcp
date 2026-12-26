import {
	keepPreviousData,
	useMutation,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import {
	ChevronLeft,
	ChevronRight,
	Compass,
	ImageIcon,
	Loader2,
	Play,
	Search,
	Star,
	Users,
} from "lucide-react";
import { useMemo, useState } from "react";
import { cn } from "@/common/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
	type LinkInfo,
	type LiveSession,
	postJson,
	requestJson,
	sessionLink,
	useOpenLink,
} from "@/lib/worlds";

type Tab = "wonderful" | "catalog" | "favorites" | "history";

interface WorldEntry {
	kind: "world" | "session";
	uri: string;
	web_url: string;
	name: string;
	owner_name?: string | null;
	thumbnail_url?: string | null;
	/** Catalog only */
	visits?: number;
	tags?: string[];
	/** Wonderful only */
	category?: string;
	why?: string;
	source?: string | null;
	/** Favorites and history only */
	at?: string;
}

interface CatalogPage {
	worlds: WorldEntry[];
	page: number;
	has_more: boolean;
}

interface WonderfulList {
	checked_on: string;
	worlds: WorldEntry[];
	unavailable: number;
}

const CATEGORIES: [string, string][] = [
	["all", "All"],
	["house", "Houses"],
	["architecture", "Architecture"],
	["art", "Art"],
	["nature", "Nature"],
	["cafe", "Cafes & bars"],
];

const TABS: { id: Tab; label: string }[] = [
	{ id: "wonderful", label: "Wonderful Worlds" },
	{ id: "catalog", label: "Catalog" },
	{ id: "favorites", label: "Favorites" },
	{ id: "history", label: "History" },
];

const toLink = (w: WorldEntry): LinkInfo => ({
	link: w.uri,
	name: w.name,
	owner_name: w.owner_name,
	thumbnail_url: w.thumbnail_url,
});

export function Worlds() {
	const queryClient = useQueryClient();
	const [tab, setTab] = useState<Tab>("wonderful");
	const [category, setCategory] = useState("all");
	const [draft, setDraft] = useState("");
	const [query, setQuery] = useState("");
	const [sort, setSort] = useState("visits");
	const [featured, setFeatured] = useState(false);
	const [page, setPage] = useState(1);
	const [link, setLink] = useState("");

	const catalog = useQuery({
		queryKey: ["worlds", query, sort, featured, page],
		queryFn: () =>
			requestJson<CatalogPage>(
				`/api/worlds?${new URLSearchParams({
					q: query,
					sort,
					featured: String(featured),
					page: String(page),
				})}`,
			),
		enabled: tab === "catalog",
		placeholderData: keepPreviousData,
	});
	const wonderful = useQuery({
		queryKey: ["worlds-wonderful"],
		queryFn: () => requestJson<WonderfulList>("/api/worlds/wonderful"),
		enabled: tab === "wonderful",
		staleTime: 3_600_000,
	});
	const favorites = useQuery({
		queryKey: ["worlds-favorites"],
		queryFn: () =>
			requestJson<{ entries: WorldEntry[] }>("/api/worlds/favorites"),
	});
	const history = useQuery({
		queryKey: ["worlds-history"],
		queryFn: () =>
			requestJson<{ entries: WorldEntry[] }>("/api/worlds/history"),
		enabled: tab === "history",
	});
	const sessions = useQuery({
		queryKey: ["sessions"],
		queryFn: () => requestJson<LiveSession[]>("/api/sessions"),
		refetchInterval: 30_000,
	});

	// Busiest running session per world, so a world with people in it can be joined directly.
	const live = useMemo(() => {
		const byWorld = new Map<string, LiveSession>();
		const list = Array.isArray(sessions.data) ? sessions.data : [];
		for (const s of list) {
			const w = s.correspondingWorldId;
			if (!w?.recordId || !w.ownerId) continue;
			const key = `resrec:///${w.ownerId}/${w.recordId}`;
			const best = byWorld.get(key);
			if (!best || (s.activeUsers ?? 0) > (best.activeUsers ?? 0))
				byWorld.set(key, s);
		}
		return byWorld;
	}, [sessions.data]);

	const favoriteUris = new Set(favorites.data?.entries.map((f) => f.uri));

	const open = useOpenLink();
	const toggleFavorite = useMutation({
		mutationFn: (w: WorldEntry) =>
			favoriteUris.has(w.uri)
				? requestJson(
						`/api/worlds/favorites?link=${encodeURIComponent(w.uri)}`,
						{ method: "DELETE" },
					)
				: postJson("/api/worlds/favorites", toLink(w)),
		onSettled: () =>
			queryClient.invalidateQueries({ queryKey: ["worlds-favorites"] }),
	});
	const clearHistory = useMutation({
		mutationFn: () => requestJson("/api/worlds/history", { method: "DELETE" }),
		onSettled: () =>
			queryClient.invalidateQueries({ queryKey: ["worlds-history"] }),
	});

	const active = { wonderful, catalog, favorites, history }[tab];
	const items: WorldEntry[] =
		(tab === "wonderful"
			? wonderful.data?.worlds.filter(
					(w) => category === "all" || w.category === category,
				)
			: tab === "catalog"
				? catalog.data?.worlds
				: (tab === "favorites" ? favorites : history).data?.entries) ?? [];
	const actionError =
		open.error ?? toggleFavorite.error ?? clearHistory.error ?? null;

	const emptyText = {
		wonderful: "None of these worlds is available right now.",
		catalog: "No world has all of these tags. Try fewer or other words.",
		favorites: "No favorites yet. Use the star on a world to keep it here.",
		history: "Nothing opened from this app yet.",
	}[tab];

	return (
		<div className="space-y-6">
			<div className="flex items-center gap-4">
				<div className="p-3 bg-indigo-500/10 border border-indigo-500/20 rounded-xl">
					<Compass className="w-7 h-7 text-indigo-400" aria-hidden="true" />
				</div>
				<div>
					<h2 className="text-2xl font-bold text-foreground">Worlds</h2>
					<p className="text-sm text-muted-foreground">
						Find published worlds, open them or join people already there.
						Opening starts Resonite if it is not running.
					</p>
				</div>
			</div>

			<form
				className="flex gap-2"
				onSubmit={(e) => {
					e.preventDefault();
					if (link.trim()) open.mutate({ link });
				}}
			>
				<Input
					value={link}
					onChange={(e) => setLink(e.target.value)}
					aria-label="World or session link"
					placeholder="Paste a resrec:///, ressession:/// or go.resonite.com link"
				/>
				<Button type="submit" disabled={!link.trim() || open.isPending}>
					Open link
				</Button>
			</form>

			{actionError ? (
				<p role="alert" className="text-sm text-rose-400">
					{actionError.message}
				</p>
			) : (
				open.data && (
					<p role="status" className="text-sm text-amber-300">
						{open.data.message}
					</p>
				)
			)}

			<div className="flex items-center gap-2 border-b border-border/50">
				{TABS.map((t) => (
					<button
						key={t.id}
						type="button"
						aria-pressed={tab === t.id}
						onClick={() => setTab(t.id)}
						className={cn(
							"px-4 py-2 text-sm font-semibold border-b-2 -mb-px transition-colors",
							tab === t.id
								? "border-indigo-500 text-foreground"
								: "border-transparent text-muted-foreground hover:text-foreground",
						)}
					>
						{t.label}
						{t.id === "favorites" && favorites.data
							? ` (${favorites.data.entries.length})`
							: ""}
					</button>
				))}
				{tab === "history" && items.length > 0 && (
					<Button
						variant="ghost"
						size="sm"
						className="ml-auto"
						onClick={() => clearHistory.mutate()}
					>
						Clear history
					</Button>
				)}
			</div>

			{tab === "wonderful" && (
				<div className="space-y-3">
					<p className="text-xs text-muted-foreground">
						Hand-picked from Resonite's featured worlds, contest results and
						thumbnails{wonderful.data && ` on ${wonderful.data.checked_on}`}.
						Nobody has walked through them for this list, so expect the odd dud.
						{(wonderful.data?.unavailable ?? 0) > 0 &&
							` ${wonderful.data?.unavailable} no longer available.`}
					</p>
					<div className="flex flex-wrap gap-2">
						{CATEGORIES.map(([id, label]) => (
							<Button
								key={id}
								size="sm"
								variant={category === id ? "default" : "outline"}
								aria-pressed={category === id}
								onClick={() => setCategory(id)}
							>
								{label}
							</Button>
						))}
					</div>
				</div>
			)}
			{tab === "catalog" && (
				<form
					className="flex flex-col md:flex-row gap-3 md:items-center"
					onSubmit={(e) => {
						e.preventDefault();
						setPage(1);
						setQuery(draft.trim());
					}}
				>
					<Input
						type="search"
						value={draft}
						onChange={(e) => setDraft(e.target.value)}
						aria-label="Search worlds by tag"
						placeholder="Whole words, e.g. game maze"
						className="flex-1"
					/>
					<select
						value={sort}
						onChange={(e) => {
							setPage(1);
							setSort(e.target.value);
						}}
						aria-label="Sort worlds"
						className="bg-background border border-border rounded-md h-10 px-3 text-sm text-foreground"
					>
						<option value="visits">Most visited</option>
						<option value="newest">Newest</option>
						<option value="updated">Recently updated</option>
						<option value="random">Random</option>
					</select>
					<label className="flex items-center gap-2 text-sm text-foreground">
						<input
							type="checkbox"
							checked={featured}
							onChange={(e) => {
								setPage(1);
								setFeatured(e.target.checked);
							}}
						/>
						Featured only
					</label>
					<Button type="submit">
						<Search className="h-4 w-4 mr-2" aria-hidden="true" />
						Search
					</Button>
				</form>
			)}
			{tab === "history" && (
				<p className="text-xs text-muted-foreground">
					Only what you opened through this app. Resonite does not share its own
					visit history.
				</p>
			)}

			{active.isError ? (
				<p role="alert" className="text-sm text-rose-400">
					Could not load this list: {active.error.message}
				</p>
			) : active.isPending ? (
				<Loader2
					className="w-8 h-8 animate-spin text-indigo-500 mx-auto my-16"
					aria-label="Loading"
				/>
			) : items.length === 0 ? (
				<p className="text-sm text-muted-foreground text-center py-16">
					{emptyText}
				</p>
			) : (
				<div
					className={cn(
						"grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 transition-opacity",
						active.isPlaceholderData && "opacity-50",
					)}
				>
					{items.map((w) => {
						const session = live.get(w.uri);
						const starred = favoriteUris.has(w.uri);
						return (
							<div
								key={`${w.uri}-${w.at ?? ""}`}
								className="rounded-xl border border-border bg-card/40 overflow-hidden flex flex-col"
							>
								<div className="relative aspect-video bg-slate-900 flex items-center justify-center">
									<ImageIcon
										className="w-8 h-8 text-slate-700"
										aria-hidden="true"
									/>
									{w.thumbnail_url && (
										<img
											src={w.thumbnail_url}
											alt=""
											loading="lazy"
											onError={(e) => {
												e.currentTarget.style.display = "none";
											}}
											className="absolute inset-0 w-full h-full object-cover"
										/>
									)}
									{w.kind === "world" && (
										<button
											type="button"
											onClick={() => toggleFavorite.mutate(w)}
											disabled={!favorites.data || toggleFavorite.isPending}
											aria-pressed={starred}
											aria-label={`Favorite ${w.name}`}
											title={starred ? "Remove favorite" : "Add favorite"}
											className="absolute top-2 right-2 p-2 rounded-lg bg-black/60"
										>
											<Star
												className={cn(
													"w-4 h-4",
													starred
														? "text-amber-400 fill-amber-400"
														: "text-white",
												)}
											/>
										</button>
									)}
								</div>
								<div className="p-3 flex flex-col gap-2 flex-1">
									<div className="flex-1 min-w-0">
										<h3
											className="text-sm font-bold text-foreground line-clamp-2"
											title={w.name}
										>
											{w.name}
										</h3>
										<p className="text-xs text-muted-foreground mt-1">
											{[
												w.owner_name,
												w.visits !== undefined &&
													`${w.visits.toLocaleString("en-US")} visits`,
												w.kind === "session" && "session",
												w.at && new Date(w.at).toLocaleString(),
											]
												.filter(Boolean)
												.join(" · ")}
										</p>
										{w.why && (
											<p className="text-xs text-foreground/80 mt-2">
												{w.why}
												{w.source && (
													<>
														{" "}
														<a
															href={w.source}
															target="_blank"
															rel="noreferrer"
															className="text-indigo-400 hover:underline"
														>
															Source
														</a>
													</>
												)}
											</p>
										)}
									</div>
									<div className="flex gap-2">
										<Button
											size="sm"
											variant={session ? "outline" : "default"}
											className="flex-1"
											disabled={open.isPending}
											onClick={() => open.mutate(toLink(w))}
											title={
												w.kind === "world"
													? "Start your own session of this world"
													: "Join this session again, if it still runs"
											}
										>
											<Play className="w-3.5 h-3.5 mr-1.5" aria-hidden="true" />
											{w.kind === "world" ? "Open" : "Rejoin"}
										</Button>
										{session && (
											<Button
												size="sm"
												className="flex-1"
												disabled={open.isPending}
												onClick={() => open.mutate(sessionLink(session))}
												title={`Join the busiest session, hosted by ${session.hostUsername ?? "unknown"} (${session.accessLevel ?? "access unknown"})`}
											>
												<Users
													className="w-3.5 h-3.5 mr-1.5"
													aria-hidden="true"
												/>
												Join {session.activeUsers ?? 0}/
												{session.maxUsers ?? "?"}
											</Button>
										)}
									</div>
								</div>
							</div>
						);
					})}
				</div>
			)}

			{tab === "catalog" &&
				catalog.data &&
				(page > 1 || catalog.data.has_more) && (
					<div className="flex items-center justify-center gap-3">
						<Button
							variant="outline"
							size="sm"
							disabled={page === 1 || catalog.isFetching}
							onClick={() => setPage(page - 1)}
							aria-label="Previous page"
						>
							<ChevronLeft className="w-4 h-4" />
						</Button>
						<span className="text-sm text-muted-foreground">Page {page}</span>
						<Button
							variant="outline"
							size="sm"
							disabled={!catalog.data.has_more || catalog.isFetching}
							onClick={() => setPage(page + 1)}
							aria-label="Next page"
						>
							<ChevronRight className="w-4 h-4" />
						</Button>
					</div>
				)}
		</div>
	);
}
