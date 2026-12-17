"""Run the Structured extractor Managed Agent on one input.

Usage:
    python extract.py --schema samples/invoice-schema.json --input samples/invoice-email.txt

The agent and environment are created once with `ant apply` (see README.md).
This script only starts sessions: it reads their IDs from AGENT_ID / ENV_ID,
or from claude-lock.json when those are unset.
"""

import argparse
import json
import os
import pathlib
import sys

import anthropic

ROOT = pathlib.Path(__file__).resolve().parent
AGENT_FILE = "./agents/structured-extractor/agent.md"
ENV_FILE = "./agents/structured-extractor/environment.yaml"
# Workspace slug for the Console link; "default" unless your key is in another workspace.
WORKSPACE = os.environ.get("ANTHROPIC_WORKSPACE_SLUG", "default")
# Spend cap per session in US cents ("500" = $5.00).
BUDGET_CENTS = os.environ.get("EXTRACTOR_BUDGET_CENTS", "500")


def load_ids() -> tuple[str, str]:
    agent_id, env_id = os.environ.get("AGENT_ID"), os.environ.get("ENV_ID")
    if agent_id and env_id:
        return agent_id, env_id
    lock = ROOT / "claude-lock.json"
    if not lock.exists():
        sys.exit("Set AGENT_ID and ENV_ID, or run `ant apply` first to create claude-lock.json.")
    resources = json.loads(lock.read_text())["resources"]
    return resources[AGENT_FILE]["id"], resources[ENV_FILE]["id"]


def build_message(schema: str, text: str) -> str:
    return (
        "Extract the data from the input below into JSON that validates against this schema.\n\n"
        f"<schema>\n{schema}\n</schema>\n\n<input>\n{text}\n</input>"
    )


def run_session(client: anthropic.Anthropic, session_id: str, message: str) -> str:
    """Send the message and return the agent's final text reply."""
    seen: set[str] = set()
    replies: list[str] = []
    sent = False

    def handle(event) -> bool:
        """Process one event; return True when the turn is over."""
        if event.type == "agent.message":
            replies.append("".join(b.text for b in event.content if b.type == "text"))
        elif event.type in ("agent.tool_use", "agent.mcp_tool_use") and event.evaluated_permission == "ask":
            # Nobody is watching this run: deny any call the server could not judge safe.
            client.beta.sessions.events.send(
                session_id=session_id,
                events=[{"type": "user.tool_confirmation", "tool_use_id": event.id, "result": "deny"}],
            )
        elif event.type == "session.error":
            print(f"session error: {event}", file=sys.stderr)
        elif event.type == "session.status_terminated":
            return True
        elif event.type == "session.status_idle":
            if event.stop_reason.type == "budget_reached":
                print("Stopped: the session reached its budget.", file=sys.stderr)
            return event.stop_reason.type != "requires_action"
        return False

    # Reconnect until the turn ends: a stream can drop or close quietly (lossless reconnect pattern).
    while True:
        with client.beta.sessions.events.stream(session_id=session_id) as stream:
            if not sent:
                # Stream first, then send, so no early event is missed.
                client.beta.sessions.events.send(
                    session_id=session_id,
                    events=[{"type": "user.message", "content": [{"type": "text", "text": message}]}],
                )
                sent = True
            else:
                # Catch up on anything emitted while disconnected.
                for event in client.beta.sessions.events.list(session_id=session_id):
                    if not getattr(event, "processed_at", None) or event.id in seen:
                        continue
                    seen.add(event.id)
                    if handle(event):
                        return replies[-1] if replies else ""
            for event in stream:
                event_id = getattr(event, "id", None)
                if event_id is None:
                    continue  # live previews carry no id
                if event_id not in seen:
                    seen.add(event_id)
                    if handle(event):
                        return replies[-1] if replies else ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--schema", required=True, type=pathlib.Path, help="JSON Schema file")
    parser.add_argument("--input", required=True, type=pathlib.Path, help="Unstructured text to extract from")
    parser.add_argument("--out", type=pathlib.Path, help="Write the JSON here instead of stdout")
    args = parser.parse_args()

    schema = args.schema.read_text()
    json.loads(schema)  # fail early on a malformed schema file
    agent_id, env_id = load_ids()

    # ANTHROPIC_API_KEY or an `ant auth login` profile. Claude Code cloud sessions keep
    # ANTHROPIC_API_KEY for themselves, so there the key is stored as MANAGED_AGENT_API_KEY.
    fallback_key = os.environ.get("MANAGED_AGENT_API_KEY")
    if fallback_key and not os.environ.get("ANTHROPIC_API_KEY"):
        client = anthropic.Anthropic(api_key=fallback_key)
    else:
        client = anthropic.Anthropic()
    session = client.beta.sessions.create(
        agent=agent_id,
        environment_id=env_id,
        async_tools={"type": "enabled"},
        budget={"type": "limit", "max_list_cost": {"amount": BUDGET_CENTS, "currency": "USD"}},
        title=f"extract {args.input.name}",
    )
    print(f"Session: https://platform.claude.com/workspaces/{WORKSPACE}/agents/sessions/{session.id}", file=sys.stderr)

    reply = run_session(client, session.id, build_message(schema, args.input.read_text()))
    try:
        result = json.loads(reply)
    except json.JSONDecodeError:
        sys.exit(f"The agent did not return valid JSON:\n{reply}")

    try:
        import jsonschema  # optional: pip install jsonschema
        jsonschema.validate(result, json.loads(schema))
    except ImportError:
        pass
    except jsonschema.ValidationError as err:
        print(f"warning: output does not match the schema: {err.message}", file=sys.stderr)

    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(text + "\n")
    else:
        print(text)


if __name__ == "__main__":
    main()
