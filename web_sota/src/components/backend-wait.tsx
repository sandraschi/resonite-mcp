import { Loader2 } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { apiUrl, isTauri } from "@/lib/api-base";

const SLOW_AFTER_S = 60;

/** The installed app opens its window before its backend answers (the first start
 * unpacks it, which takes a while). Pages that load once would stay empty, so they
 * are not shown before the backend is there. Browser tabs skip this. */
export function BackendWait({ children }: { children: ReactNode }) {
	const [ready, setReady] = useState(!isTauri());
	const [seconds, setSeconds] = useState(0);

	useEffect(() => {
		if (ready) return;
		const look = async () => {
			try {
				const r = await fetch(apiUrl("/health"), {
					signal: AbortSignal.timeout(3000),
				});
				if (r.ok) setReady(true);
			} catch {
				// Not listening yet.
			}
		};
		void look();
		const timer = setInterval(() => {
			setSeconds((s) => s + 1);
			void look();
		}, 1000);
		return () => clearInterval(timer);
	}, [ready]);

	if (ready) return <>{children}</>;

	const slow = seconds > SLOW_AFTER_S;
	return (
		<div className="flex min-h-screen flex-col items-center justify-center gap-4 p-6 text-center">
			<Loader2 className="h-8 w-8 animate-spin text-indigo-500" />
			<p className="text-sm font-bold text-foreground">
				{slow ? "This takes longer than usual" : "Starting Resonite MCP..."}
			</p>
			<p className="max-w-md text-sm text-muted-foreground">
				{slow
					? "The backend does not answer yet. Its log is backend-spawn.log in %LOCALAPPDATA%\\com.sandraschi.resonite-mcp\\logs."
					: "The first start can take up to a minute."}
			</p>
			{slow && (
				<Button
					variant="outline"
					size="sm"
					onClick={async () => {
						setSeconds(0);
						const { invoke } = await import("@tauri-apps/api/core");
						await invoke("start_backend").catch(console.error);
					}}
				>
					Start the backend again
				</Button>
			)}
		</div>
	);
}
