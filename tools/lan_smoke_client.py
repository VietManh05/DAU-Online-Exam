"""Probe the DAU TCP server from a client machine on the same LAN."""

from __future__ import annotations

import argparse
import sys

from client.socket_client import SocketClient


def main() -> int:
    parser = argparse.ArgumentParser(description="Kiểm tra kết nối TCP tới DAU Exam Server qua LAN")
    parser.add_argument("host", help="IPv4 LAN của máy Server, ví dụ 192.168.1.20")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    client = SocketClient()
    try:
        info = client.connect(args.host, args.port, timeout=5.0)
        print(
            f"PASS: kết nối TCP tới {args.host}:{args.port}; "
            f"server_ip={info.get('server_ip', 'unknown')}; "
            f"server_time={info.get('server_time', 'unknown')}"
        )
        return 0
    except Exception as exc:
        print(f"FAIL: không kết nối được {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 1
    finally:
        client.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
