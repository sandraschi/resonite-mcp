import { FileText, Loader2, Search as SearchIcon } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiUrl } from "@/lib/api-base";

interface SearchResult {
	text: string;
	title: string;
	filename: string;
	score: number;
}

export function SearchPage() {
	const [query, setQuery] = useState("");
	const [results, setResults] = useState<SearchResult[] | null>(null);
	const [error, setError] = useState<string | null>(null);
	const [loading, setLoading] = useState(false);

	const handleSearch = async (e: React.FormEvent) => {
		e.preventDefault();
		if (!query.trim()) return;

		setLoading(true);
		setError(null);
		setResults(null);
		try {
			const response = await fetch(
				apiUrl(`/api/search?q=${encodeURIComponent(query)}`),
			);
			const data = await response.json().catch(() => null);
			if (!response.ok)
				throw new Error(data?.detail || `Search failed (${response.status})`);
			setResults(data.results);
		} catch (e) {
			setError(e instanceof Error ? e.message : "Search failed");
		} finally {
			setLoading(false);
		}
	};

	return (
		<div className="space-y-8 animate-in fade-in slide-in-from-bottom-4 duration-700">
			<div className="max-w-2xl">
				<h2 className="text-3xl font-extrabold tracking-tight text-foreground">
					Semantic <span className="text-indigo-400">Search</span>
				</h2>
				<p className="text-muted-foreground mt-2">
					Search this project's bundled guides in natural language. The first
					search loads the language model and can take a while.
				</p>
			</div>

			<Card className="border-border bg-card/40 backdrop-blur-md glass">
				<CardContent className="pt-6">
					<form onSubmit={handleSearch} className="flex gap-3">
						<div className="relative flex-1">
							<SearchIcon className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
							<Input
								value={query}
								onChange={(e) => setQuery(e.target.value)}
								placeholder="e.g. How do I create a ProtoFlux script for avatar tracking?"
								className="pl-10 bg-background/50 border-indigo-500/20 focus:border-indigo-500/50 transition-all"
							/>
						</div>
						<Button
							type="submit"
							disabled={loading}
							className="bg-indigo-600 hover:bg-indigo-500 text-white gap-2"
						>
							{loading ? (
								<Loader2 className="h-4 w-4 animate-spin" />
							) : (
								<SearchIcon className="h-4 w-4" />
							)}
							Search
						</Button>
					</form>
				</CardContent>
			</Card>

			<div className="space-y-4">
				{error && (
					<p role="alert" className="text-sm text-rose-400">
						{error}
					</p>
				)}
				{results && results.length > 0
					? results.map((result) => (
							<Card
								key={`${result.filename}-${result.text}`}
								className="border-border bg-card/20 hover:bg-card/40 transition-all duration-300 group"
							>
								<CardHeader className="pb-2">
									<div className="flex items-center justify-between">
										<div className="flex items-center gap-2">
											<FileText className="h-4 w-4 text-indigo-400" />
											<CardTitle className="text-sm font-bold text-foreground">
												{result.title}
											</CardTitle>
										</div>
										<span className="text-[10px] font-mono text-muted-foreground uppercase bg-muted px-2 py-0.5 rounded">
											Distance {result.score.toFixed(2)} (lower is closer)
										</span>
									</div>
								</CardHeader>
								<CardContent>
									<p className="text-sm text-muted-foreground whitespace-pre-wrap leading-relaxed">
										{result.text}
									</p>
									<div className="mt-4 flex items-center justify-between text-[10px] font-bold uppercase tracking-wider">
										<span className="text-indigo-400/70">
											{result.filename}
										</span>
									</div>
								</CardContent>
							</Card>
						))
					: results && (
							<div className="text-center py-12 text-muted-foreground">
								<p className="italic">No matching guide found.</p>
							</div>
						)}
			</div>
		</div>
	);
}
