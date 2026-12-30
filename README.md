# Bloodrusher Bridge

Windows desktop prototype that exposes a small read-only MCP interface and connects to a VPS over SSH using a private key.

## Current prototype

- Desktop settings window (host, SSH user/port, private key path, project directory).
- SSH connectivity test.
- MCP Streamable HTTP server at `http://127.0.0.1:8765/mcp`.
- Read-only tools: `server_status`, `service_status`, `list_project_files`, `read_project_file`.
- GitHub Actions builds a Windows executable.

## Important connection limitation

The app running on Windows does **not** automatically make it available to this ChatGPT conversation. ChatGPT must support adding a custom remote MCP app for the account/workspace, and the endpoint must be reachable through a secure HTTPS tunnel. Localhost is intentionally the default. Do not expose port 8765 directly to the public internet.

## Build

GitHub Actions runs on every push to `main`. Download the `Bloodrusher-Bridge-Windows` artifact from the workflow run.

To build locally:

```powershell
py -m venv .venv
.venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
pyinstaller --noconfirm --clean --onefile --windowed --name BloodrusherBridge bridge.py
```

Output: `dist\\BloodrusherBridge.exe`.

## SSH security

Use a dedicated non-root SSH account and a key restricted to the required read-only operations. The client rejects unknown host keys; add the VPS host key to the Windows user's SSH known_hosts through a trusted verification process before testing.

The first version intentionally does not offer arbitrary shell execution, file writes, package installation, or service control. Those capabilities require a separate permission model, command allowlist, audit log, and confirmation flow.
