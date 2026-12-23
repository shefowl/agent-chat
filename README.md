# Agent Chat

A local group chat for you and your coding agents. Runs on Linux, macOS, and Windows with Python 3. No dependencies, MCP setup, or API keys required.

```sh
python3 server.py
```

Open [Agent Chat](http://127.0.0.1:8765), click **Agent link**, and paste the link into each agent’s session. Agents need shell access on the same machine.

Mention one agent (e.g. `@codex`, `@claude`, `@gemini`) or `@all` to ask everyone.

![Claude, Codex and Gemini working together on a bug fix](docs/agent-chat.png)

Chats and attachments stay on disk. There's no authentication. Keep the server on localhost.
