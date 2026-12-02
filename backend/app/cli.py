"""Developer CLI: run a workflow without the web UI and print its events.

    uv run python -m app.cli review https://github.com/owner/repo/pull/123
    uv run python -m app.cli issue  https://github.com/owner/repo/issues/45 --account me
    uv run python -m app.cli review <url> --provider openrouter --model anthropic/claude-sonnet-5-5

The agent comes from Settings (data.json); --provider/--model override API-key mode
for this run only.
"""

import argparse
import asyncio
import json
import sys

from app.config import get_settings
from app.core.utils import new_id
from app.core.workspace import Workspace
from app.runs.events import Emitter, RunEvent

DIM, BOLD, RESET = "\033[2m", "\033[1m", "\033[0m"
RED, GREEN, CYAN = "\033[31m", "\033[32m", "\033[36m"


class Printer:
    def __init__(self, verbose: bool) -> None:
        self.verbose = verbose
        self.in_text = False

    def _break(self) -> None:
        if self.in_text:
            print()
            self.in_text = False

    async def __call__(self, ev: RunEvent) -> None:
        d = ev.data
        match ev.type:
            case "agent.message":
                print(d["text"], end="", flush=True)
                self.in_text = True
                return
            case "agent.thought":
                if self.verbose:
                    print(f"{DIM}{d['text']}{RESET}", end="", flush=True)
                    self.in_text = True
                return
        self._break()
        match ev.type:
            case "run.started":
                print(f"{BOLD}▶ {d['kind']} {d['url']}{RESET} as {d.get('account') or 'anonymous'}")
            case "step.started":
                print(f"  … {d['label']}")
            case "step.completed":
                extra = json.dumps({k: v for k, v in d.items() if k not in ("step", "label")})
                print(f"  {GREEN}✓{RESET} {d['label']} {DIM}{extra}{RESET}")
            case "step.failed":
                print(f"  {RED}✗ {d['label']}: {d['error']}{RESET}")
            case "notice":
                print(f"  ⚠ {d['text']}")
            case "agent.plan":
                for e in d.get("entries", []):
                    print(f"  {DIM}[{e['status']}] {e['content']}{RESET}")
            case "precheck":
                for w in d.get("warnings", []):
                    print(f"  ⚠ {w}")
            case "tool.call":
                args = json.dumps(d.get("args"), default=str)
                print(f"  {CYAN}→ {d['name']}{RESET} {DIM}{args[:160]}{RESET}")
            case "tool.result":
                mark = f"{GREEN}ok{RESET}" if d.get("ok") else f"{RED}failed{RESET}"
                preview = d.get("preview", "") if self.verbose or not d.get("ok") else ""
                print(f"  {CYAN}←{RESET} {d['name']} {mark} {DIM}{preview[:300]}{RESET}")
            case "run.completed":
                print(f"{BOLD}{GREEN}■ done{RESET}: {d['kind']} draft {d['id']} ({d.get('agent')})")
            case "run.failed":
                print(f"{BOLD}{RED}■ failed{RESET}: {d['error']}")
            case "run.cancelled":
                print(f"{BOLD}■ cancelled{RESET}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__.split("\n")[0])
    p.add_argument("kind", choices=["review", "issue"])
    p.add_argument("url")
    p.add_argument("--account", help="GitHub username (default: active account)")
    p.add_argument("--instructions", help="extra instructions for the agent")
    p.add_argument("--provider", choices=["anthropic", "openai", "openrouter", "google"])
    p.add_argument("--model")
    p.add_argument("-v", "--verbose", action="store_true", help="show thinking and tool output")
    args = p.parse_args(argv)

    get_settings().ensure_dirs()
    ws = Workspace.default()
    account = args.account or ws.store.read().active_account

    runner = None
    if args.provider or args.model:
        from app.agents.base import AgentError
        from app.agents.pydantic_runner import PydanticAIRunner
        from app.agents.registry import build_model

        s = ws.store.get_settings()
        provider, model = args.provider or s.api_provider, args.model or s.api_model
        try:
            runner = PydanticAIRunner(ws, build_model(provider, model), f"api:{provider}:{model}")
        except AgentError as e:
            print(f"{RED}{e}{RESET}", file=sys.stderr)
            return 2

    from app.workflows.issue_workflow import run_issue
    from app.workflows.review_workflow import run_review

    run_id = new_id("run")
    emit = Emitter(run_id, Printer(args.verbose))
    fn = run_review if args.kind == "review" else run_issue
    url_arg = {"pr_url": args.url} if args.kind == "review" else {"issue_url": args.url}
    try:
        entry = asyncio.run(
            fn(
                ws,
                run_id=run_id,
                account=account,
                emit=emit,
                instructions=args.instructions,
                runner=runner,
                **url_arg,
            )
        )
    except KeyboardInterrupt:
        return 130
    except Exception:
        return 1
    print(f"saved: {entry.file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
