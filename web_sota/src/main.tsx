import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App.tsx";
import { BackendWait } from "./components/backend-wait.tsx";
import { isTauri } from "./lib/api-base.ts";
import "./index.css";

if (isTauri()) {
	// The browser menu ("Open link in new window") means nothing in the app. Text keeps it, for copy and paste.
	document.addEventListener("contextmenu", (e) => {
		const inField = (e.target as Element).closest("input, textarea");
		if (!inField && !window.getSelection()?.toString()) e.preventDefault();
	});
}

const rootElement = document.getElementById("root");
if (!rootElement) {
	throw new Error("Missing #root element");
}
ReactDOM.createRoot(rootElement).render(
	<React.StrictMode>
		<BackendWait>
			<App />
		</BackendWait>
	</React.StrictMode>,
);
