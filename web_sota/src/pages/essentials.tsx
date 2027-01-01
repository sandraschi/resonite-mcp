import {
	keepPreviousData,
	useMutation,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import {
	ChevronLeft,
	ChevronRight,
	ImageIcon,
	Loader2,
	PackageOpen,
	Search,
	Star,
	UserRoundPlus,
	X,
} from "lucide-react";
import { useState } from "react";
import { cn } from "@/common/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { postJson, requestJson } from "@/lib/worlds";

interface EssentialsItem {
	uri: string;
	name: string;
	author: string | null;
	shared_by: string;
	section: string;
	folder: string[];
	license: string | null;
	why: string | null;
	pick: boolean;
	thumbnail_url: string | null;
}

interface SearchResult {
	items: EssentialsItem[];
	total: number;
	page: number;
	pages: number;
	sections: Record<string, number>;
	folders: Record<string, number>;
	catalog_size: number;
	catalog_as_of: string;
	unreadable_folders: number;
}

interface LineUp {
	status: "idle" | "running" | "done" | "partial" | "error";
	message: string;
}

const MAX_LINE_UP = 12;
const FAVORITES = "Favorites";
/** Shown in this order; anything Resonite adds later comes after. */
const SECTION_ORDER = [
	"Avatars",
	"Assets",
	"Tools",
	"Gadgets",
	"Games",
	"Facets",
	"Examples",
];

/** Named like the query parameters of GET /api/essentials. */
const START = {
	q: "",
	section: "Avatars",
	folder: "",
	sort: "relevance",
	picks_only: false,
	page_size: "24",
};

const SELECT =
	"bg-background border border-border rounded-md h-10 px-3 text-sm text-foreground";

export function EssentialsPage() {
	const queryClient = useQueryClient();
	const [filters, setFilters] = useState(START);
	const [draft, setDraft] = useState("");
	const [page, setPage] = useState(1);
	const [selected, setSelected] = useState<Map<string, string>>(new Map());
	const showFavorites = filters.section === FAVORITES;

	const update = (patch: Partial<typeof START>) => {
		setPage(1);
		setFilters((f) => ({ ...f, ...patch }));
	};

	const catalog = useQuery({
		queryKey: ["essentials", filters, page],
		queryFn: () =>
			requestJson<SearchResult>(
				`/api/essentials?${new URLSearchParams({
					...filters,
					section: showFavorites ? "" : filters.section,
					picks_only: String(filters.picks_only),
					page: String(page),
				})}`,
			),
		placeholderData: keepPreviousData,
		staleTime: 3_600_000,
	});
	const favorites = useQuery({
		queryKey: ["essentials-favorites"],
		queryFn: () =>
			requestJson<{ items: EssentialsItem[] }>("/api/essentials/favorites"),
	});
	const lineUp = useQuery({
		queryKey: ["essentials-line-up"],
		queryFn: () => requestJson<LineUp>("/api/essentials/line-up"),
		refetchInterval: (query) =>
			query.state.data?.status === "running" ? 1000 : false,
	});
	const liningUp = lineUp.data?.status === "running";

	const bringIn = useMutation({
		mutationFn: (item: EssentialsItem) =>
			postJson<{ message: string }>("/api/essentials/bring-in", {
				link: item.uri,
			}),
	});
	const startLineUp = useMutation({
		mutationFn: () =>
			postJson<LineUp>("/api/essentials/line-up", {
				links: [...selected.keys()],
			}),
		onSuccess: (job) => {
			bringIn.reset();
			queryClient.setQueryData(["essentials-line-up"], job);
			queryClient.invalidateQueries({ queryKey: ["essentials-line-up"] });
		},
	});
	const starred = new Set(favorites.data?.items.map((f) => f.uri));
	const toggleFavorite = useMutation({
		mutationFn: (item: EssentialsItem) =>
			starred.has(item.uri)
				? requestJson(
						`/api/essentials/favorites?link=${encodeURIComponent(item.uri)}`,
						{ method: "DELETE" },
					)
				: postJson("/api/essentials/favorites", { link: item.uri }),
		onSettled: () =>
			queryClient.invalidateQueries({ queryKey: ["essentials-favorites"] }),
	});

	const toggleSelected = (item: EssentialsItem) =>
		setSelected((old) => {
			const next = new Map(old);
			if (!next.delete(item.uri)) next.set(item.uri, item.name);
			return next;
		});

	const active = showFavorites ? favorites : catalog;
	const items =
		(showFavorites ? favorites.data?.items : catalog.data?.items) ?? [];
	const counts = catalog.data?.sections ?? {};
	const sections = [
		...SECTION_ORDER,
		...Object.keys(counts).filter((s) => !SECTION_ORDER.includes(s)),
	];
	const error =
		bringIn.error ?? startLineUp.error ?? toggleFavorite.error ?? null;
	const avatarPicks = items.filter((i) => i.pick);

	return (
		<div className="space-y-6">
			<div className="flex items-center gap-4">
				<div className="p-3 bg-indigo-500/10 border border-indigo-500/20 rounded-xl">
					<PackageOpen className="w-7 h-7 text-indigo-400" aria-hidden="true" />
				</div>
				<div>
					<h2 className="text-2xl font-bold text-foreground">Essentials</h2>
					<p className="text-sm text-muted-foreground">
						Resonite's free library of avatars, furniture, tools and gadgets.
						What you bring in appears in front of you, in the world you are in
						at that moment. In someone else's world, they see it too.
					</p>
				</div>
			</div>

			<form
				className="flex gap-3"
				onSubmit={(e) => {
					e.preventDefault();
					// A search looks everywhere; the section buttons show where the hits are.
					update({ q: draft.trim(), section: "", folder: "" });
				}}
			>
				<Input
					type="search"
					value={draft}
					onChange={(e) => {
						setDraft(e.target.value);
						if (!e.target.value) update({ q: "" });
					}}
					aria-label="Search Essentials"
					placeholder="Name, folder or author, e.g. beanbag, telescope, wolf"
					className="flex-1"
				/>
				<Button type="submit">
					<Search className="h-4 w-4 mr-2" aria-hidden="true" />
					Search
				</Button>
			</form>

			<div className="flex flex-wrap gap-2">
				{["", ...sections, FAVORITES].map((id) => {
					const count =
						id === FAVORITES
							? favorites.data?.items.length
							: id && catalog.data
								? (counts[id] ?? 0)
								: undefined;
					return (
						<Button
							key={id}
							size="sm"
							variant={filters.section === id ? "default" : "outline"}
							aria-pressed={filters.section === id}
							onClick={() =>
								update({ section: id, folder: "", picks_only: false })
							}
						>
							{id || "All"}
							{count !== undefined && ` (${count.toLocaleString("en-US")})`}
						</Button>
					);
				})}
			</div>

			{!showFavorites && (
				<div className="flex flex-wrap gap-3 items-center">
					{Object.keys(catalog.data?.folders ?? {}).length > 1 && (
						<select
							value={filters.folder}
							onChange={(e) => update({ folder: e.target.value })}
							aria-label="Filter by folder"
							className={SELECT}
						>
							<option value="">All folders</option>
							{Object.entries(catalog.data?.folders ?? {}).map(([name, n]) => (
								<option key={name} value={name}>
									{name} ({n})
								</option>
							))}
						</select>
					)}
					<select
						value={filters.sort}
						onChange={(e) => update({ sort: e.target.value })}
						aria-label="Sort items"
						className={SELECT}
					>
						<option value="relevance">Best match</option>
						<option value="name">Name</option>
						<option value="updated">Recently updated</option>
					</select>
					<select
						value={filters.page_size}
						onChange={(e) => update({ page_size: e.target.value })}
						aria-label="Items per page"
						className={SELECT}
					>
						<option value="12">12 per page</option>
						<option value="24">24 per page</option>
						<option value="48">48 per page</option>
					</select>
					{filters.section === "Avatars" && (
						<label className="flex items-center gap-2 text-sm text-foreground">
							<input
								type="checkbox"
								checked={filters.picks_only}
								onChange={(e) => update({ picks_only: e.target.checked })}
							/>
							Our picks only
						</label>
					)}
					{filters.q && (
						<Button
							size="sm"
							variant="outline"
							aria-label={`Clear search ${filters.q}`}
							onClick={() => {
								setDraft("");
								update({ q: "" });
							}}
						>
							{filters.q}
							<X className="w-3.5 h-3.5 ml-1.5" aria-hidden="true" />
						</Button>
					)}
					{catalog.data && !catalog.isError && (
						<p role="status" className="text-xs text-muted-foreground">
							{catalog.data.total.toLocaleString("en-US")} of{" "}
							{catalog.data.catalog_size.toLocaleString("en-US")} items, read{" "}
							{new Date(catalog.data.catalog_as_of).toLocaleString()}.
							{catalog.data.unreadable_folders > 0 &&
								` ${catalog.data.unreadable_folders} folder(s) could not be read.`}
						</p>
					)}
				</div>
			)}

			{filters.section === "Avatars" && (
				<section
					aria-label="Line up avatars"
					className="rounded-xl border border-border bg-card/40 p-4 space-y-3"
				>
					<div className="flex flex-wrap items-center gap-3">
						<p className="text-sm text-foreground flex-1 min-w-64">
							Tick avatars to bring in up to {MAX_LINE_UP} at once and stand
							them around you. This needs ResoniteLink: in your own world, open
							Dashboard, Session, Settings, Enable ResoniteLink.
						</p>
						{avatarPicks.length > 0 && (
							<Button
								size="sm"
								variant="outline"
								onClick={() =>
									setSelected(
										new Map(
											avatarPicks
												.slice(0, MAX_LINE_UP)
												.map((i) => [i.uri, i.name]),
										),
									)
								}
							>
								Tick our picks
							</Button>
						)}
						{selected.size > 0 && (
							<Button
								size="sm"
								variant="ghost"
								onClick={() => setSelected(new Map())}
							>
								Untick all
							</Button>
						)}
						<Button
							size="sm"
							disabled={
								selected.size === 0 ||
								selected.size > MAX_LINE_UP ||
								liningUp ||
								startLineUp.isPending
							}
							onClick={() => startLineUp.mutate()}
						>
							<UserRoundPlus className="w-4 h-4 mr-1.5" aria-hidden="true" />
							Line up {selected.size}
						</Button>
					</div>
					{selected.size > 0 && (
						<p className="text-xs text-muted-foreground">
							{[...selected.values()].join(", ")}
							{selected.size > MAX_LINE_UP &&
								`. That is more than ${MAX_LINE_UP}.`}
						</p>
					)}
				</section>
			)}

			{error ? (
				<p role="alert" className="text-sm text-rose-400">
					{error.message}
				</p>
			) : lineUp.data?.status === "error" ? (
				<p role="alert" className="text-sm text-rose-400">
					{lineUp.data.message}
				</p>
			) : (
				(liningUp || bringIn.data || lineUp.data?.message) && (
					<p
						role="status"
						className="text-sm text-amber-300 flex items-center gap-2"
					>
						{liningUp && (
							<Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
						)}
						{(!liningUp && bringIn.data?.message) || lineUp.data?.message}
					</p>
				)
			)}

			{active.isError ? (
				<p role="alert" className="text-sm text-rose-400">
					Could not load this list: {active.error.message}
				</p>
			) : active.isPending ? (
				<div className="text-center my-16 space-y-3" role="status">
					<Loader2
						className="w-8 h-8 animate-spin text-indigo-500 mx-auto"
						aria-hidden="true"
					/>
					<p className="text-sm text-muted-foreground">
						Reading the library. The first time takes about ten seconds.
					</p>
				</div>
			) : items.length === 0 ? (
				<p className="text-sm text-muted-foreground text-center py-16">
					{showFavorites
						? "No favorites yet. Use the star on an item to keep it here."
						: "Nothing matches. Try fewer words or another section."}
				</p>
			) : (
				<div
					className={cn(
						"grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 transition-opacity",
						!showFavorites && catalog.isPlaceholderData && "opacity-50",
					)}
				>
					{items.map((item) => (
						<div
							key={item.uri}
							className={cn(
								"rounded-xl border bg-card/40 overflow-hidden flex flex-col",
								selected.has(item.uri) ? "border-indigo-500" : "border-border",
							)}
						>
							<div className="relative aspect-square bg-slate-900 flex items-center justify-center">
								<ImageIcon
									className="w-8 h-8 text-slate-700"
									aria-hidden="true"
								/>
								{item.thumbnail_url && (
									<img
										src={item.thumbnail_url}
										alt=""
										loading="lazy"
										onError={(e) => {
											e.currentTarget.style.display = "none";
										}}
										className="absolute inset-0 w-full h-full object-contain bg-slate-900"
									/>
								)}
								{filters.section === "Avatars" && (
									<input
										type="checkbox"
										checked={selected.has(item.uri)}
										onChange={() => toggleSelected(item)}
										aria-label={`Select ${item.name} for the line-up`}
										className="absolute top-3 left-3 w-5 h-5"
									/>
								)}
								<button
									type="button"
									onClick={() => toggleFavorite.mutate(item)}
									disabled={!favorites.data || toggleFavorite.isPending}
									aria-pressed={starred.has(item.uri)}
									aria-label={`Favorite ${item.name}`}
									title={
										starred.has(item.uri) ? "Remove favorite" : "Add favorite"
									}
									className="absolute top-2 right-2 p-2 rounded-lg bg-black/60"
								>
									<Star
										className={cn(
											"w-4 h-4",
											starred.has(item.uri)
												? "text-amber-400 fill-amber-400"
												: "text-white",
										)}
									/>
								</button>
							</div>
							<div className="p-3 flex flex-col gap-2 flex-1">
								<div className="flex-1 min-w-0">
									<h3
										className="text-sm font-bold text-foreground line-clamp-2 break-words"
										title={item.name}
									>
										{item.name}
									</h3>
									<p className="text-xs text-muted-foreground mt-1 break-words">
										{item.author
											? `by ${item.author}`
											: [item.section, ...item.folder].join(" > ")}
									</p>
									{item.why && (
										<p className="text-xs text-foreground/80 mt-2">
											{item.why}
										</p>
									)}
									{item.license && (
										<p className="text-xs text-muted-foreground mt-2">
											License: {item.license}
										</p>
									)}
								</div>
								<Button
									size="sm"
									disabled={bringIn.isPending || liningUp}
									onClick={() => bringIn.mutate(item)}
									title="Appears in front of you, in the world you are in now"
								>
									Bring into Resonite
								</Button>
							</div>
						</div>
					))}
				</div>
			)}

			{!showFavorites && catalog.data && catalog.data.pages > 1 && (
				<nav
					aria-label="Essentials pages"
					className="flex items-center justify-center gap-3"
				>
					<Button
						variant="outline"
						size="sm"
						disabled={catalog.isFetching || page <= 1}
						onClick={() => setPage(page - 1)}
						aria-label="Previous page"
					>
						<ChevronLeft className="w-4 h-4" />
					</Button>
					<span className="text-sm text-muted-foreground">
						Page {page} of {catalog.data.pages}
					</span>
					<Button
						variant="outline"
						size="sm"
						disabled={catalog.isFetching || page >= catalog.data.pages}
						onClick={() => setPage(page + 1)}
						aria-label="Next page"
					>
						<ChevronRight className="w-4 h-4" />
					</Button>
				</nav>
			)}
		</div>
	);
}
