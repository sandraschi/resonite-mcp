import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
	plugins: [react()],
	resolve: {
		alias: {
			"@": path.resolve(__dirname, "./src"),
		},
	},
	build: {
		rollupOptions: {
			output: {
				// One single large file kept another fleet app's window from opening.
				manualChunks: (id) =>
					id.includes("node_modules") ? "vendor" : undefined,
			},
		},
	},
	server: {
		allowedHosts: ["goliath"],
		port: 10978,
		strictPort: true,
		host: "127.0.0.1",
		proxy: {
			"/api": {
				target: "http://127.0.0.1:10979",
				changeOrigin: true,
			},
			"/resonite": {
				target: "http://127.0.0.1:10979",
				changeOrigin: true,
			},
			"/rl": {
				target: "http://127.0.0.1:10979",
				changeOrigin: true,
			},
			"/docs": {
				target: "http://127.0.0.1:10979",
				changeOrigin: true,
			},
			"/redoc": {
				target: "http://127.0.0.1:10979",
				changeOrigin: true,
			},
			"/openapi.json": {
				target: "http://127.0.0.1:10979",
				changeOrigin: true,
			},
		},
	},
});
