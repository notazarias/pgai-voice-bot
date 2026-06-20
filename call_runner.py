"""
CLI to place one outbound call to the PGAI test line for a given scenario.

Usage:
    python call_runner.py --scenario simple_schedule
    python call_runner.py --list                  # show all scenario ids
    python call_runner.py --scenario reschedule --to +18054398008

Requires server.py to already be running (locally) and exposed via ngrok,
with PUBLIC_BASE_URL in your .env pointed at the current ngrok URL.
"""

import argparse
import os
import sys
import time

from dotenv import load_dotenv
from twilio.rest import Client

from caller_bot.persona import list_scenarios

load_dotenv()


def main():
    parser = argparse.ArgumentParser(description="Place a test call to the PGAI agent.")
    parser.add_argument("--scenario", help="Scenario id to run (see --list)")
    parser.add_argument("--list", action="store_true", help="List available scenario ids and exit")
    parser.add_argument(
        "--to",
        default=os.environ.get("PGAI_TEST_NUMBER", "+18054398008"),
        help="Number to call (defaults to the PGAI test line; do not change for real submissions)",
    )
    args = parser.parse_args()

    if args.list:
        for sid in list_scenarios():
            print(sid)
        return

    if not args.scenario:
        print("Error: --scenario is required (use --list to see options)", file=sys.stderr)
        sys.exit(1)

    if args.scenario not in list_scenarios():
        print(f"Error: unknown scenario '{args.scenario}'. Use --list to see options.", file=sys.stderr)
        sys.exit(1)

    account_sid = os.environ["TWILIO_ACCOUNT_SID"]
    auth_token = os.environ["TWILIO_AUTH_TOKEN"]
    from_number = os.environ["TWILIO_FROM_NUMBER"]
    public_base_url = os.environ["PUBLIC_BASE_URL"]

    client = Client(account_sid, auth_token)

    # Twilio gives us the Call SID immediately from create(). We register
    # the scenario for this call_sid against the server's in-memory map via
    # POST /register-scenario, so that when Twilio's /twiml webhook fires
    # moments later (with the same CallSid), the server knows which persona
    # to load. /twiml retries briefly if this hasn't landed yet, to avoid
    # a race condition.
    import httpx

    print(f"Placing call to {args.to} for scenario '{args.scenario}'...")

    call = client.calls.create(
        to=args.to,
        from_=from_number,
        url=f"{public_base_url}/twiml",
        method="POST",
    )
    call_sid = call.sid
    print(f"Call SID: {call_sid}")

    try:
        httpx.post(
            f"{public_base_url}/register-scenario",
            json={"call_sid": call_sid, "scenario_id": args.scenario},
            timeout=5.0,
        )
    except Exception as e:
        print(f"Warning: failed to register scenario with server: {e}", file=sys.stderr)
        print("The /twiml handler will retry briefly, then fall back to a default scenario.", file=sys.stderr)

    print("Call placed. Watch the server logs for live conversation output.")
    print("The call will run until the scenario completes or hits its turn limit.")


if __name__ == "__main__":
    main()
