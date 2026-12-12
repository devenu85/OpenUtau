# openutau-mcp

Model Context Protocol (MCP) server for **`devenu85/OpenUtau`** — enables AI agents (Antigravity, Claude Code, Cursor, etc.) to inspect, validate, install DiffSinger voicebanks, author `.ustx` vocal projects (including built-in Sanskrit/Awadhi/Hindi 52-phoneme G2P), control the live OpenUtau GUI via its local HTTP bridge (`http://127.0.0.1:42420`), and render vocal stems headlessly (`OpenUtau.exe --cli render`) into standard `48 kHz / 24-bit PCM_24` WAVs.

## Setup (`mcp_config.json`)

Replace `<PATH_TO_OPENUTAU_REPO>` with your local clone path:

```json
"openutau-mcp": {
  "command": "uv",
  "args": [
    "--directory",
    "<PATH_TO_OPENUTAU_REPO>/mcp_server",
    "run",
    "server.py"
  ]
}
```

## Tools
- `openutau_status` — Installation, DataPath, live bridge health, installed singers & vocoders
- `list_singers` / `list_vocoders` / `reload_singers`
- `validate_voicebank` (`auto_fix=True` repairs missing `dsdur/dsdict.yaml`, `dspitch/dsdict.yaml`, and double-nested folders)
- `install_voicebank` (cleanly unpacks `.zip` / folders + bundled `.oudep` vocoders)
- `phonemize_sanskrit` (52-phoneme `SphereVani-SA` Devanagari G2P)
- `create_ustx_project` / `text_to_ustx_sanskrit` / `inspect_ustx`
- `open_in_openutau` / `render_ustx` (live bridge or headless `--cli render`, optional SphereAudio `48 kHz / 24-bit PCM_24`)
- `get_openutau_logs`
