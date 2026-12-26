import { useQuery } from "@tanstack/react-query";
import { Globe, RefreshCw, Settings as SettingsIcon, Zap } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
	Card,
	CardContent,
	CardDescription,
	CardHeader,
	CardTitle,
} from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { apiUrl } from "@/lib/api-base";

interface Health {
	status: string;
	version: string;
	port: number;
	uptime_seconds: number;
}

type Providers = Record<"ollama" | "lm_studio", { name: string }[]>;

async function getJson<T>(path: string): Promise<T> {
	const r = await fetch(apiUrl(path));
	if (!r.ok) throw new Error(`HTTP ${r.status}`);
	return r.json();
}

function BackendCard() {
	const { data, error, isFetching, refetch } = useQuery({
		queryKey: ["settings-health"],
		queryFn: () => getJson<Health>("/api/v1/health"),
		retry: false,
	});
	const rows = data
		? [
				["Version", data.version],
				["Port", String(data.port)],
				["Uptime", `${Math.floor(data.uptime_seconds / 60)} min`],
			]
		: [];

	return (
		<Card className="border-border/50 bg-card/30 backdrop-blur-md glass overflow-hidden border-t-indigo-500/30">
			<CardHeader className="border-b border-border/50">
				<div className="flex items-center gap-3">
					<div className="p-2 rounded-lg bg-indigo-500/10">
						<Globe className="h-4 w-4 text-indigo-400" />
					</div>
					<div>
						<CardTitle className="text-sm font-bold text-foreground">
							Backend
						</CardTitle>
						<CardDescription className="text-xs text-muted-foreground">
							{data
								? "Reachable"
								: error
									? `Not reachable: ${error.message}`
									: "Checking..."}
						</CardDescription>
					</div>
				</div>
			</CardHeader>
			<CardContent className="p-6 space-y-4">
				<dl className="space-y-2 text-sm">
					{rows.map(([label, value]) => (
						<div key={label} className="flex justify-between">
							<dt className="text-muted-foreground">{label}</dt>
							<dd className="font-mono text-foreground">{value}</dd>
						</div>
					))}
				</dl>
				<Button
					variant="outline"
					onClick={() => refetch()}
					disabled={isFetching}
					className="w-full"
				>
					<RefreshCw
						className={`h-3.5 w-3.5 mr-2 ${isFetching ? "animate-spin" : ""}`}
					/>
					Test connection
				</Button>
				<p className="text-xs text-muted-foreground">
					Ports, log folder and cloud login come from environment variables and
					need a backend restart. docs/ONBOARDING.md lists them.
				</p>
			</CardContent>
		</Card>
	);
}

function LLMSettings() {
	const [saved, setSaved] = useState(
		() => localStorage.getItem("llm_model") || "",
	);
	const { data, error, isLoading } = useQuery({
		queryKey: ["llm-providers"],
		queryFn: () => getJson<Providers>("/api/llm/providers"),
		retry: false,
	});
	const models = data?.ollama ?? [];
	// Same rule as the Chat page: a saved model that is gone falls back to the first.
	const selected = models.some((m) => m.name === saved)
		? saved
		: (models[0]?.name ?? "");

	return (
		<Card className="border-border/50 bg-card/30 backdrop-blur-md glass overflow-hidden border-t-indigo-500/30">
			<CardHeader className="border-b border-border/50">
				<div className="flex items-center gap-3">
					<div className="p-2 rounded-lg bg-indigo-500/10">
						<Zap className="h-4 w-4 text-indigo-400" />
					</div>
					<div>
						<CardTitle className="text-sm font-bold text-foreground">
							Local LLM
						</CardTitle>
						<CardDescription className="text-xs text-muted-foreground">
							Model used by the Chat page
						</CardDescription>
					</div>
				</div>
			</CardHeader>
			<CardContent className="p-6 space-y-3">
				<Label htmlFor="llm-model">Ollama model</Label>
				{models.length > 0 ? (
					<select
						id="llm-model"
						className="w-full bg-muted/30 border border-border/50 text-foreground rounded-xl h-11 px-4 text-sm"
						value={selected}
						onChange={(e) => {
							setSaved(e.target.value);
							localStorage.setItem("llm_model", e.target.value);
						}}
					>
						{models.map((m) => (
							<option key={m.name} value={m.name}>
								{m.name}
							</option>
						))}
					</select>
				) : (
					<p role="status" className="text-sm text-amber-300">
						{isLoading
							? "Looking for models..."
							: error
								? `Could not list models: ${error.message}`
								: "No Ollama models found. Start Ollama and pull a model."}
					</p>
				)}
				<p className="text-xs text-muted-foreground">
					{`LM Studio: ${data?.lm_studio.length ?? 0} model(s) found. Chat only supports Ollama for now.`}
				</p>
			</CardContent>
		</Card>
	);
}

export function Settings() {
	return (
		<div className="space-y-10 animate-in fade-in slide-in-from-bottom-4 duration-700">
			<div className="pb-2 border-b border-border/30">
				<h2 className="text-3xl font-extrabold tracking-tight text-foreground">
					Settings
				</h2>
				<p className="text-muted-foreground mt-1 flex items-center gap-2">
					<SettingsIcon className="h-3 w-3 text-indigo-400" />
					Backend status and local LLM
				</p>
			</div>
			<div className="grid gap-8 lg:grid-cols-2">
				<BackendCard />
				<LLMSettings />
			</div>
		</div>
	);
}
