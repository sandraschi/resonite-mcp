import { useQuery } from "@tanstack/react-query";
import {
	Activity,
	Archive,
	ChevronDown,
	ChevronLeft,
	ChevronRight,
	Cloud,
	Code2,
	Compass,
	Cpu,
	FlaskConical,
	Gamepad2,
	Globe2,
	Grid,
	Hammer,
	HelpCircle,
	Image,
	Inbox,
	LayoutDashboard,
	Link2,
	MessageCircle,
	Navigation,
	Package,
	PackageOpen,
	Radio,
	Rocket,
	Rss,
	ScrollText,
	Search,
	Settings,
	Share2,
	ShoppingBag,
	Terminal,
	TreePine,
	User,
	Users,
	Wrench,
} from "lucide-react";
import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { cn } from "@/common/utils";
import { apiUrl } from "@/lib/api-base";

interface SidebarProps {
	collapsed: boolean;
	onToggle: () => void;
}

const navItems = [
	{ href: "/", label: "Dashboard", icon: LayoutDashboard, section: "main" },
	{ href: "/inbox", label: "Inbox", icon: Inbox, section: "main" },
	{ href: "/search", label: "Semantic Search", icon: Search, section: "main" },
	{ href: "/status", label: "Status", icon: Activity, section: "main" },
	{ href: "/gallery", label: "Gallery", icon: Image, section: "main" },
	{ href: "/worlds", label: "Worlds", icon: Compass, section: "world" },
	{
		href: "/essentials",
		label: "Essentials",
		icon: PackageOpen,
		section: "world",
	},
	{ href: "/sessions", label: "Sessions", icon: Globe2, section: "world" },
	{ href: "/world", label: "World", icon: TreePine, section: "world" },
	{
		href: "/world-builder",
		label: "World Builder",
		icon: Hammer,
		section: "world",
	},
	{
		href: "/spawned",
		label: "Spawned",
		icon: Rocket,
		section: "world",
	},
	{ href: "/io", label: "IO & Assets", icon: Package, section: "world" },
	{ href: "/inventory", label: "Inventory", icon: Archive, section: "world" },
	{ href: "/map", label: "Map", icon: Navigation, section: "world" },
	{
		href: "/marketplace",
		label: "Asset Downloads",
		icon: ShoppingBag,
		section: "world",
	},
	{ href: "/avatar", label: "Avatar", icon: User, section: "identity" },
	{ href: "/control", label: "Control", icon: Gamepad2, section: "identity" },
	{ href: "/osc", label: "OSC Control", icon: Radio, section: "systems" },
	{
		href: "/scripting",
		label: "ProtoFlux Notes",
		icon: Terminal,
		section: "systems",
	},
	{
		href: "/integrations",
		label: "Integrations",
		icon: Share2,
		section: "systems",
	},
	{ href: "/rest-api", label: "Cloud API", icon: Cloud, section: "systems" },
	{ href: "/protoflux", label: "ProtoFlux", icon: Cpu, section: "systems" },
	{
		href: "/resonite-link",
		label: "ResoniteLink",
		icon: Link2,
		section: "systems",
	},
	{ href: "/contacts", label: "Contacts", icon: Users, section: "social" },
	{ href: "/chat", label: "Chat", icon: MessageCircle, section: "social" },
	{ href: "/apps", label: "App Hub", icon: Grid, section: "social" },
	{
		href: "/agent-tools",
		label: "Agent Lab",
		icon: FlaskConical,
		section: "dev",
	},
	{ href: "/tools", label: "Dev Tools", icon: Wrench, section: "dev" },
	{ href: "/api-docs", label: "API Docs", icon: Code2, section: "dev" },
	{ href: "/help", label: "Reference", icon: HelpCircle, section: "dev" },
	{ href: "/settings", label: "Settings", icon: Settings, section: "dev" },
	{ href: "/logs", label: "Logs", icon: ScrollText, section: "dev" },
];

const sections: Record<string, string> = {
	main: "Overview",
	world: "World",
	identity: "Identity",
	systems: "Systems",
	social: "Social",
	dev: "Meta",
};

export function Sidebar({ collapsed, onToggle }: SidebarProps) {
	const location = useLocation();

	// App Hub lists the other apps of a development PC. Without any, there is nothing to open.
	const { data: hasFleet } = useQuery({
		queryKey: ["has-fleet"],
		queryFn: async () => {
			const r = await fetch(apiUrl("/api/apps"));
			if (!r.ok) throw new Error(`HTTP ${r.status}`);
			return (await r.json()).apps.length > 0;
		},
		staleTime: Number.POSITIVE_INFINITY,
	});

	// Group by section
	const grouped: Record<string, typeof navItems> = {};
	for (const item of navItems) {
		if (item.href === "/apps" && !hasFleet) continue;
		if (!grouped[item.section]) grouped[item.section] = [];
		grouped[item.section].push(item);
	}

	// All open at the start: a page in a closed section is a page nobody finds.
	const [expandedSections, setExpandedSections] = useState<
		Record<string, boolean>
	>(() => Object.fromEntries(Object.keys(sections).map((s) => [s, true])));

	const toggleSection = (sectionId: string) => {
		setExpandedSections((prev) => ({
			...prev,
			[sectionId]: !prev[sectionId],
		}));
	};

	return (
		<aside
			className={cn(
				"relative flex flex-col border-r border-border bg-background/60 backdrop-blur-xl transition-all duration-300 ease-in-out flex-shrink-0",
				collapsed ? "w-16" : "w-60",
			)}
			aria-label="Main navigation"
		>
			{/* Brand + collapse toggle (toggle lives at the top per fleet standard) */}
			<div className="flex h-16 items-center border-b border-border px-4 gap-2.5">
				<Rss
					className="h-6 w-6 text-indigo-400 flex-shrink-0"
					aria-hidden="true"
				/>
				{!collapsed && (
					<span className="animate-in fade-in duration-300 font-semibold text-foreground text-sm leading-tight flex-1">
						Resonite
						<br />
						<span className="text-xs text-indigo-400 font-normal tracking-wider">
							MCP
						</span>
					</span>
				)}
				<button
					onClick={onToggle}
					aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
					title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
					className="flex items-center justify-center rounded-lg p-1.5 text-muted-foreground hover:bg-muted/50 hover:text-foreground transition-all duration-300 flex-shrink-0"
				>
					{collapsed ? (
						<ChevronRight className="h-4 w-4" aria-hidden="true" />
					) : (
						<ChevronLeft className="h-4 w-4" aria-hidden="true" />
					)}
				</button>
			</div>

			{/* Nav */}
			<nav
				className="flex-1 overflow-y-auto py-3 space-y-4 px-2"
				aria-label="Site navigation"
			>
				{Object.entries(grouped).map(([sec, items]) => {
					const isExpanded = expandedSections[sec] || collapsed;

					return (
						<div key={sec} className="space-y-0.5">
							{!collapsed && (
								<button
									onClick={() => toggleSection(sec)}
									className="w-full flex items-center justify-between px-3 pb-1.5 pt-1 text-xs font-bold text-muted-foreground uppercase tracking-[0.2em] opacity-80 hover:opacity-100 hover:text-white transition-all duration-200 text-left"
								>
									<span>{sections[sec]}</span>
									<ChevronDown
										className={cn(
											"h-3.5 w-3.5 transition-transform duration-200",
											expandedSections[sec] ? "rotate-0" : "-rotate-90",
										)}
									/>
								</button>
							)}
							{isExpanded && (
								<div className="space-y-0.5 animate-in fade-in slide-in-from-top-1 duration-200">
									{items.map((item) => {
										const active = location.pathname === item.href;
										const Icon = item.icon;
										return (
											<Link
												key={item.href}
												to={item.href}
												title={collapsed ? item.label : undefined}
												aria-current={active ? "page" : undefined}
												className={cn(
													"group relative flex items-center rounded-lg px-3 py-2 text-sm font-medium transition-all duration-300",
													active
														? "bg-indigo-500/15 text-indigo-300 border border-indigo-500/30"
														: "text-muted-foreground hover:bg-white/[0.03] hover:text-foreground",
													collapsed ? "justify-center" : "gap-3",
												)}
											>
												<Icon
													className={cn(
														"h-4.5 w-4.5 flex-shrink-0 transition-transform duration-300 group-hover:scale-110",
														active && "text-indigo-400",
													)}
													aria-hidden="true"
												/>
												{!collapsed && <span>{item.label}</span>}
												{/* Collapsed tooltip */}
												{collapsed && (
													<span className="absolute left-full ml-2 hidden rounded-md bg-background border border-border px-2 py-1 text-xs text-foreground group-hover:block z-50 whitespace-nowrap shadow-2xl glass animate-in fade-in slide-in-from-left-1">
														{item.label}
													</span>
												)}
											</Link>
										);
									})}
								</div>
							)}
						</div>
					);
				})}
			</nav>
		</aside>
	);
}
