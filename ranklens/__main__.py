"""Command line entry point: ``python -m ranklens``."""

from __future__ import annotations

import argparse
import sys
import threading
import webbrowser
from dataclasses import replace

from . import __version__
from .config import Config
from .server import make_server


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("端口必须是 1–65535 的整数") from exc
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("端口必须是 1–65535 的整数")
    return port


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ranklens",
        description="RankLens — 本地 SEO / GEO 内容审计与 30 天行动计划（仅绑定 127.0.0.1）",
    )
    parser.add_argument("--version", action="version", version=f"RankLens {__version__}")
    parser.add_argument("--port", type=_port, default=None, help="本地端口（默认 8765，也可用 RANKLENS_PORT）")
    parser.add_argument("--open", action="store_true", help="启动后用默认浏览器打开界面")
    parser.add_argument(
        "--allow-private-network-for-tests",
        action="store_true",
        help="仅限自动化测试：允许抓取回环/私有地址。切勿对不受信任的用户开启。",
    )
    args = parser.parse_args(argv)
    config = Config.from_env()
    changes: dict = {}
    if args.port is not None:
        changes["port"] = args.port
    if args.allow_private_network_for_tests:
        changes["allow_private_network_for_tests"] = True
    if changes:
        config = replace(config, **changes)
    try:
        server = make_server(config)
    except OSError as exc:
        print(
            f"无法启动 RankLens：127.0.0.1:{config.port} 可能已被占用，或系统拒绝了监听。\n"
            f"请换一个端口，例如：python -m ranklens --port {config.port + 1}\n详情：{exc}",
            file=sys.stderr,
        )
        return 1
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    print("RankLens 已启动")
    print(f"  打开界面：{url}")
    print("  所有数据只在本机处理；按 Ctrl+C 停止。")
    if config.allow_private_network_for_tests:
        print(
            "  ⚠ 测试模式：允许抓取私有/回环地址。仅可用于本机自动化测试，切勿让不受信任的用户访问此实例。",
            file=sys.stderr,
        )
    if args.open:
        timer = threading.Timer(0.45, webbrowser.open, args=(url,))
        timer.daemon = True
        timer.start()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\n已停止 RankLens。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
