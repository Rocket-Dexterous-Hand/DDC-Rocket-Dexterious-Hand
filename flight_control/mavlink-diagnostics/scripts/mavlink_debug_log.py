#!/usr/bin/env python3
import argparse
import datetime
import json
import os


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hypothesis", required=True)
    parser.add_argument("--action", required=True)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--next", required=True)
    parser.add_argument("--log", default="generated/mavlink-debug-log.jsonl")
    args = parser.parse_args()
    os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
    cycle = 1
    if os.path.exists(args.log):
        with open(args.log) as source:
            cycle = sum(1 for _ in source) + 1
    record = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "cycle": cycle,
        "hypothesis": args.hypothesis,
        "action": args.action,
        "evidence": args.evidence,
        "result": args.result,
        "next": args.next,
    }
    with open(args.log, "a") as output:
        output.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps(record, ensure_ascii=False))


if __name__ == "__main__":
    main()
