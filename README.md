# claude-managed-agent

A **Structured extractor** built on [Claude Managed Agents](https://platform.claude.com/docs) (beta):
give it unstructured text (emails, logs, transcripts, scraped HTML) and a JSON Schema, and it
returns one JSON object that validates against the schema.

Anthropic runs the agent loop and a sandboxed container for each session. Sessions are billed
for runtime on top of tokens, and their history is kept until you delete it.

## Layout

```
agents/structured-extractor/
  agent.md           # agent config (frontmatter) + system prompt (body)
  environment.yaml   # sandbox: limited networking, package managers only
extract.py           # runtime: one session per extraction
samples/             # an example schema and input
claude-lock.json     # written by `ant apply` - commit it, it holds the resource IDs
```

| Setting | Value |
|---|---|
| Model | `claude-opus-5-5`, effort `low` |
| Tools | built-in toolset (bash, read, write, edit, glob, grep); web search and web fetch **off** |
| Tool policy | `auto`: the server runs calls it judges safe, denies risky ones; `extract.py` denies any it can't judge |
| Network | `limited`: no outside hosts; pip/npm reachable |
| Credentials | none (no MCP servers) |
| Budget | $5 per session (`EXTRACTOR_BUDGET_CENTS`) |

## Setup (once)

1. Install the `ant` CLI (2.18.0 or later), e.g. `brew install anthropics/tap/ant`.
2. Sign in: `ant auth login` (or set `ANTHROPIC_API_KEY`). Check `ant auth status` shows the workspace you expect.

   In a Claude Code cloud session, store the key as the environment variable `MANAGED_AGENT_API_KEY`
   (`ANTHROPIC_API_KEY` is reserved there). `extract.py` reads it automatically; for `ant`, run
   `export ANTHROPIC_API_KEY="$MANAGED_AGENT_API_KEY"` first.
3. Create the agent and environment:

```bash
ant apply --dry-run -v agents/structured-extractor/agent.md agents/structured-extractor/environment.yaml
```

```bash
ant apply agents/structured-extractor/agent.md agents/structured-extractor/environment.yaml
```

4. Commit `claude-lock.json`. Without it the next `ant apply` creates duplicates.

To change the agent, edit `agent.md` and run `ant apply` again; that publishes a new agent version.

## Run

```bash
pip install -r requirements.txt
```

```bash
python extract.py --schema samples/invoice-schema.json --input samples/invoice-email.txt
```

The script prints a Console link to watch the session live (set `ANTHROPIC_WORKSPACE_SLUG` if your
key is not in the Default workspace), then prints the JSON. It reads the agent and environment IDs
from `AGENT_ID` / `ENV_ID` or from `claude-lock.json`.
