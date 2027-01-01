# Installation

## Windows app (recommended)

1. Download `resonite-mcp-{version}-setup.exe` from [Releases](https://github.com/sandraschi/resonite-mcp/releases).
   The installer comes with version 1.3.0 and later; older releases have only the Claude Desktop bundle.
2. Run it. It is not signed, so Windows may show "Windows protected your PC": click **More info**, then **Run anyway**.
   It installs for your user account only and needs no administrator rights.
3. Start **Resonite MCP** from the Start menu. The first start can take up to a minute.

You need neither Python nor Node. What it does need:

- **Resonite** itself, from Steam. Most pages that change your world also need ResoniteLink, which you switch on in the
  session settings.
- **WebView2**, which is part of Windows 11 and most Windows 10 PCs. If the window does not open, install the
  [WebView2 runtime](https://developer.microsoft.com/microsoft-edge/webview2/).

Searching the bundled guides (the Semantic Search page) does not work in the installed app; its search engine is too large for an
installer. It works when you [run from source](docs/DEVELOPMENT.md#run-from-source).

### Do I need to log in?

Usually not. Searching worlds, Essentials and public sessions uses public lists, and everything that acts in Resonite goes
through the Resonite on your PC, where you are already logged in.

Only contacts, messages, cloud records and cloud variables need a separate cloud login. How it works, and what to know
before you use it: [docs/ONBOARDING.md](docs/ONBOARDING.md#do-i-need-to-log-in).

**Update:** run the newer installer over the old one. **Remove:** Windows Settings > Apps > Resonite MCP.
Your favorites, history and depots are in `%LOCALAPPDATA%\com.sandraschi.resonite-mcp\data`.

---

## Claude Desktop

Download `resonite-mcp-{version}.mcpb` from [Releases](https://github.com/sandraschi/resonite-mcp/releases) and open it, or run:

```powershell
irm https://github.com/sandraschi/resonite-mcp/releases/latest/download/install.ps1 | iex
```

## Other AI clients

With the Windows app installed, add this to the client's MCP configuration (put your Windows user name in the path):

```json
"mcpServers": {
  "resonite-mcp": {
    "command": "C:/Users/YOUR-NAME/AppData/Local/Resonite MCP/resources/resonite-mcp-backend.exe",
    "args": ["--stdio"]
  }
}
```

The app does not have to be open for that.

---

## Run from source

For development, or on macOS and Linux: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#run-from-source).

---

## Troubleshooting

| Issue | Fix |
|---|---|
| The app stays on "Starting Resonite MCP..." | After a minute it offers to start the backend again. Its log is `%LOCALAPPDATA%\com.sandraschi.resonite-mcp\logs\backend-spawn.log` |
| A page says "Resonite Not Running" | Start Resonite; the page checks again by itself |
| Windows Firewall asks about `resonite-mcp-backend` | While Resonite runs, the app listens for ResoniteLink sessions on your network. Allow it for private networks, or cancel and type the port on the ResoniteLink page yourself |
| Contacts says "Authentication required" | That page needs the optional cloud login: [Do I need to log in?](docs/ONBOARDING.md#do-i-need-to-log-in) |
| The Chat page finds no models | Start [Ollama](https://ollama.com) with at least one model installed |
| Something else | [Open a GitHub issue](https://github.com/sandraschi/resonite-mcp/issues) |

---

*See the main [README](README.md) for feature overview and documentation.*
