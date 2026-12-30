# Bloodrusher Bridge

Windows desktop app that connects to a private FirstVDS VPS over SSH and exposes a read-only MCP server to OpenAI through the official Secure MCP Tunnel client.

## Included

- Windows control panel for VPS SSH settings.
- SSH connectivity test.
- Local MCP Streamable HTTP server at http://127.0.0.1:8765/mcp.
- Read-only tools: server_status, service_status, list_project_files, read_project_file.
- Official OpenAI tunnel-client bundled from the latest Windows amd64 release.
- Tunnel ID field and locally protected Runtime API Key entry.
- Runtime API Key is protected with Windows DPAPI and is never written to config.json or Git.

## First-time setup

1. Create a Secure MCP Tunnel in OpenAI Platform and associate it with the target ChatGPT workspace.
2. Create a separate Runtime API Key with Tunnels Read + Use permission. Do not use an Admin API Key.
3. Launch Bloodrusher Bridge.
4. Enter VPS SSH details and the private SSH key path.
5. Confirm the prefilled Tunnel ID matches the ID shown in Platform.
6. Paste the Runtime API Key into the masked field and click Save Settings.
7. Click Test SSH.
8. Click Start Tunnel. This starts the local MCP server and official tunnel-client process.
9. Keep Bloodrusher Bridge running while using the custom MCP server in ChatGPT.

The tunnel client receives CONTROL_PLANE_API_KEY, CONTROL_PLANE_TUNNEL_ID, and MCP_SERVER_URL=http://127.0.0.1:8765/mcp through its process environment. The key is not passed as a command-line argument. Windows DPAPI protects the locally saved copy.

## ChatGPT setup

In ChatGPT's Add custom MCP server flow, choose Tunnel, enter/select the same tunnel ID, configure the authentication method required by the current ChatGPT UI, accept the risk acknowledgement, and create the app. Keep the desktop app and tunnel process running for tool calls.

## Security scope

The MCP tools in this build are read-only. They can inspect server status, systemd service status, and project files. They cannot write files, install software, run arbitrary shell commands, or change services. Add write capabilities only after implementing explicit command allowlists, per-operation confirmation, and audit logging.

Do not share the Runtime API Key, SSH private key, or any secret in chat, screenshots, GitHub, or issue reports. If a key is exposed, revoke it and create a replacement.

## Build

GitHub Actions downloads the official latest Windows amd64 tunnel-client release from openai/tunnel-client, bundles it, and builds BloodrusherBridge.exe.
