"""Email simulator (design §8.8): plays the pricing team, shippers, and other senders.

    uv run python -m scripts.simulator list
    uv run python -m scripts.simulator run pricing/with_reference            # latest RFP awaiting pricing
    uv run python -m scripts.simulator run shipper/accept --rfp RFP-7K2M     # a specific RFP
    uv run python -m scripts.simulator run suites/several_rfps
    uv run python -m scripts.simulator run other/marketing --via inject       # no mailbox needed
    uv run python -m scripts.simulator run pricing/missing_lane --dry-run     # print, don't send

Pricing replies are sent from the pricing mailbox (servers picked from its address) when
PRICING_EMAIL_PASSWORD is set (--via auto or --via email), otherwise they are
injected through the backend's POST /dev/inject-email. Shipper and other senders are always injected:
the app discovers shippers from its inbox, so there are no shipper accounts in .env. To test a real
shipper over real email, email the app inbox from any account you own. The backend must be running, since
placeholders are filled from its data.
"""

import argparse
import sys

from scripts.simulator import attachments, context, transport
from scripts.simulator.scenario import Scenario, all_scenarios, render, suites


def build_message(sc: Scenario, ctx: context.AppContext, api: context.Api, via: str) -> transport.Message:
    values = ctx.values()
    if via == "inject":
        # Shipper replies must come from the address the RFP came from, or the reference won't count (D10).
        addr = (
            ctx.shipper_address
            if (sc.sender == "shipper" and sc.needs == "proposal")
            else transport.default_address(sc.sender, api, sc.unknown_address, sc.colleague_address)
        )
    else:
        addr = transport.account(sc.sender)[0]
    if not addr:
        raise RuntimeError(f"No sender address for '{sc.sender}'; set it in .env or use --via inject.")
    att = attachments.build(sc.attachment, ctx) if sc.attachment else None
    return transport.Message(sc.sender, addr, render(sc.subject, values), render(sc.body, values), att, sc.auth)


def run_one(sc: Scenario, args, api: context.Api) -> None:
    via = args.via
    if via == "email" and sc.sender not in transport.MAILBOX_ROLES:
        raise RuntimeError(
            f"'{sc.name}' plays a {sc.sender}, which has no mailbox in .env; it can only be injected. "
            "To test a real shipper over real email, email the app inbox from your own account."
        )
    ctx = context.load(api, sc.needs, args.rfp)
    if via == "auto":
        via = "email" if transport.mailbox_ready(sc.sender) else "inject"
    m = build_message(sc, ctx, api, via)
    print(f"\n== {sc.name} ({via}) — {sc.description}")
    print(f"From: {m.from_address or sc.sender}\nSubject: {m.subject}")
    if m.attachment:
        print(f"Attachment: {m.attachment[0]} ({len(m.attachment[2]):,} bytes)")
    print(m.body)
    if via == "email" and sc.auth:
        print("Note: SPF/DKIM/DMARC results can't be faked through a real mailbox; use --via inject for this scenario.")
    if args.dry_run:
        print("(dry run: not sent)")
        return
    mid = transport.send_email(m) if via == "email" else transport.send_inject(m, api)
    print(f"Sent: {mid}")
    if via == "email":
        print(f"The app picks it up on its next poll (every {transport.get_settings().email_poll_seconds}s).")


def main() -> int:
    p = argparse.ArgumentParser(prog="simulator", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list scenarios and suites")
    r = sub.add_parser("run", help="send one or more scenarios or suites")
    r.add_argument("names", nargs="+")
    r.add_argument("--rfp", help="RFP reference to use (default: the latest in the right status)")
    r.add_argument("--via", choices=["auto", "email", "inject"], default="auto")
    r.add_argument("--api", default="http://localhost:8000")
    r.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    scenarios, suite_map = all_scenarios(), suites()
    if args.cmd == "list":
        for group in ("pricing", "shipper", "other"):
            print(f"\n{group}:")
            for name, sc in scenarios.items():
                if name.startswith(group + "/"):
                    print(f"  {name:<36} {sc.description}")
        print("\nsuites:")
        for name, items in suite_map.items():
            print(f"  {name:<36} {', '.join(items)}")
        return 0

    names: list[str] = []
    for n in args.names:
        names += suite_map.get(n, [n])
    unknown = [n for n in names if n not in scenarios]
    if unknown:
        print(f"Unknown scenario(s): {', '.join(unknown)}. Run 'list' to see them.")
        return 2
    api = context.Api(args.api)
    try:
        for n in names:
            run_one(scenarios[n], args, api)
    except (context.ContextError, RuntimeError, KeyError, ValueError) as e:
        print(f"\nStopped: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
