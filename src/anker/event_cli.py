"""Send or inspect local display events from any plugin or script."""
import argparse
import json
import time

from .events import EventStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    send = sub.add_parser("send")
    send.add_argument("--source", required=True)
    send.add_argument("--session", required=True)
    send.add_argument("--kind", required=True, choices=("needs_action", "completed", "notice"))
    send.add_argument("--title", required=True)
    send.add_argument("--id")
    clear = sub.add_parser("resolve")
    clear.add_argument("--source", required=True)
    clear.add_argument("--session", required=True)
    sub.add_parser("status")
    args = parser.parse_args()
    store = EventStore()
    if args.action == "send":
        event_id = args.id or f"{args.source}:{args.session}:{args.kind}:{int(time.time() * 1000)}"
        store.emit(event_id, args.source, args.session, args.kind, args.title)
        print(json.dumps({"id": event_id, "queued": True}))
    elif args.action == "resolve":
        store.resolve(args.source, args.session)
        print(json.dumps({"resolved": args.session}))
    else:
        print(json.dumps(store.active(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
