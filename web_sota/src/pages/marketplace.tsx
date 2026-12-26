import {
	Box,
	Download,
	ExternalLink,
	ShoppingBag,
	Users,
	Wrench,
} from "lucide-react";

interface AssetSource {
	name: string;
	url: string;
	blurb: string;
}

interface SourceGroup {
	title: string;
	// Icon is a lucide component type
	Icon: typeof Wrench;
	note?: string;
	items: AssetSource[];
}

// Verified 2026-09-20: GitHub entries checked live via the API,
// homepages are the sites' canonical roots (no deep links to rot).
const SOURCE_GROUPS: SourceGroup[] = [
	{
		title: "Tools & mods",
		Icon: Wrench,
		items: [
			{
				name: "ResoniteUnityExporter",
				url: "https://github.com/Phylliida/ResoniteUnityExporter",
				blurb:
					"Community Unity plugin: export avatars or worlds from Unity into Resonite.",
			},
			{
				name: "ResoniteModLoader",
				url: "https://github.com/resonite-modding-group/ResoniteModLoader",
				blurb: "Mod loader using Resonite's built-in plugin system.",
			},
			{
				name: "Resolute",
				url: "https://github.com/Gawdl3y/Resolute",
				blurb: "Mod manager GUI for installing and updating Resonite mods.",
			},
			{
				name: "Unofficial Resonite Docs",
				url: "https://github.com/FlippedCodes/Unofficial-Resonite-Docs",
				blurb: "Community docs: desktop keybinds, ProtoFlux, gameplay guides.",
			},
			{
				name: "Avatar-Toolkit",
				url: "https://github.com/teamneoneko/Avatar-Toolkit",
				blurb: "Blender addon for preparing avatars (archived, still useful).",
			},
		],
	},
	{
		title: "Models & avatars",
		Icon: Box,
		note: "Check each asset's license before uploading — downloadable doesn't mean free to use.",
		items: [
			{
				name: "Booth",
				url: "https://booth.pm",
				blurb:
					"Huge creator market for VRM avatars, outfits, and world assets.",
			},
			{
				name: "VRoid Hub",
				url: "https://hub.vroid.com",
				blurb: "Free VRM avatars to download and wear.",
			},
			{
				name: "poly.pizza",
				url: "https://poly.pizza",
				blurb: "Free low-poly CC0 models, searchable and downloadable.",
			},
			{
				name: "Sketchfab",
				url: "https://sketchfab.com",
				blurb: "Large 3D library; many models offer downloads.",
			},
			{
				name: "Quaternius",
				url: "https://quaternius.com",
				blurb: "Free CC0 stylized game assets.",
			},
			{
				name: "Kenney",
				url: "https://kenney.nl",
				blurb: "Free game assets, a longtime community staple.",
			},
		],
	},
	{
		title: "Community & learning",
		Icon: Users,
		items: [
			{
				name: "Discord",
				url: "https://discord.gg/resonite",
				blurb: "Main community hub with help channels.",
			},
			{
				name: "Wiki",
				url: "https://wiki.resonite.com/Main_Page",
				blurb: "Official wiki: tutorials, components, guides.",
			},
			{
				name: "Steam guides",
				url: "https://steamcommunity.com/app/2519830/guides/",
				blurb: "Player-written setup, avatar, and modding guides.",
			},
			{
				name: "YouTube @resoniteapp",
				url: "https://www.youtube.com/@resoniteapp",
				blurb: "Official channel: trailers, updates, showcases.",
			},
		],
	},
];

export function MarketplacePage() {
	return (
		<div className="space-y-6 page-enter">
			<div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
				<div className="flex items-center gap-3">
					<div className="bg-emerald-500/10 p-2.5 rounded-xl border border-emerald-500/20">
						<ShoppingBag className="w-6 h-6 text-emerald-400" />
					</div>
					<div>
						<h2 className="text-xl font-bold text-white flex items-center gap-2">
							Asset Downloads
						</h2>
						<p className="text-sm text-slate-500">
							Resonite has no official marketplace, so there is no one-click
							catalog. Assets come from community sites, 3D libraries, and
							GitHub tools — collected here with how each one gets into
							Resonite.
						</p>
					</div>
				</div>
			</div>

			{SOURCE_GROUPS.map((group) => (
				<section key={group.title} aria-label={group.title}>
					<div className="flex items-center gap-3 px-1 mb-3">
						<group.Icon className="w-4 h-4 text-emerald-400" />
						<h3 className="text-[10px] font-black uppercase tracking-[0.3em] text-muted-foreground/70">
							{group.title}
						</h3>
						<div className="h-px flex-1 bg-gradient-to-r from-border/50 to-transparent" />
					</div>
					{group.note && (
						<p className="text-[11px] text-amber-300/80 px-1 mb-3">
							{group.note}
						</p>
					)}
					<div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
						{group.items.map((source) => (
							<a
								key={source.url}
								href={source.url}
								target="_blank"
								rel="noreferrer"
								className="group glass-card rounded-2xl border border-white/[0.05] hover:border-emerald-500/30 transition-all p-4 flex items-start gap-3"
							>
								<div className="flex-1 min-w-0">
									<p className="text-sm font-bold text-white group-hover:text-emerald-400 transition-colors">
										{source.name}
									</p>
									<p className="text-xs text-slate-500 mt-1 leading-relaxed">
										{source.blurb}
									</p>
									<p className="text-[10px] text-slate-600 font-mono mt-1.5 truncate">
										{source.url.replace("https://", "")}
									</p>
								</div>
								<ExternalLink className="w-4 h-4 shrink-0 text-slate-600 group-hover:text-emerald-400 transition-colors mt-1" />
							</a>
						))}
					</div>
				</section>
			))}

			<section aria-label="Getting assets into Resonite">
				<div className="flex items-center gap-3 px-1 mb-3">
					<Download className="w-4 h-4 text-emerald-400" />
					<h3 className="text-[10px] font-black uppercase tracking-[0.3em] text-muted-foreground/70">
						Getting it into Resonite
					</h3>
					<div className="h-px flex-1 bg-gradient-to-r from-border/50 to-transparent" />
				</div>
				<div className="grid grid-cols-1 md:grid-cols-3 gap-3">
					{[
						{
							step: "1",
							title: "Download",
							text: "Grab VRM files for avatars, or GLB / GLTF / FBX / OBJ for objects and world props.",
						},
						{
							step: "2",
							title: "Import",
							text: "Avatars go through the in-game Avatar Creator; objects via the Files tab or the Unity exporter linked above.",
						},
						{
							step: "3",
							title: "Save & spawn",
							text: "Save creations to your inventory inside Resonite to spawn them anytime, anywhere.",
						},
					].map((s) => (
						<div
							key={s.step}
							className="glass-card rounded-2xl border border-white/[0.05] p-4 flex gap-3"
						>
							<span className="shrink-0 w-7 h-7 rounded-lg bg-emerald-500/15 border border-emerald-500/30 text-emerald-400 text-sm font-black flex items-center justify-center">
								{s.step}
							</span>
							<div>
								<p className="text-sm font-bold text-white">{s.title}</p>
								<p className="text-xs text-slate-500 mt-1 leading-relaxed">
									{s.text}
								</p>
							</div>
						</div>
					))}
				</div>
				<p className="text-[11px] text-slate-600 px-1 mt-3">
					Step-by-step avatar import:{" "}
					<a
						href="https://steamcommunity.com/sharedfiles/filedetails/?id=3711969917"
						target="_blank"
						rel="noreferrer"
						className="text-emerald-400 hover:underline"
					>
						Jewel&apos;s Steam guide to the Avatar Creator
					</a>
					.
				</p>
			</section>
		</div>
	);
}
