#!/usr/bin/env python3
"""Compact quota sidebar formatter for CodexBar usage JSON."""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from datetime import datetime
from functools import lru_cache
from pathlib import Path

BOLD = "\033[1m"
DIM = "\033[2m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
RESET = "\033[0m"

LOGOS_DIR = Path.home() / ".config" / "rex" / "logos"
CODEXBAR_RESOURCES = Path("/Applications/CodexBar.app/Contents/Resources")

PROVIDER_NAMES = {
    "opencodego": "OpenCode Go",
    "antigravity": "Antigravity",
    "copilot": "Copilot",
    "minimax": "MiniMax",
    "claude": "Claude",
    "codex": "Codex",
    "gemini": "Gemini",
    "cursor": "Cursor",
    "grok": "Grok",
}

BRAND_COLORS = {
    "opencodego": (245, 245, 245),
    "copilot": (230, 237, 243),
    "minimax": (255, 92, 114),
    "claude": (217, 119, 87),
    "gemini": (107, 165, 255),
    "cursor": (245, 245, 245),
    "grok": (245, 245, 245),
}

BRAND_GLYPHS = {
    "opencodego": ("\033[38;2;245;245;245m", "▣"),
    "antigravity": ("\033[38;2;107;165;255m", "✦"),
    "copilot": ("\033[38;2;230;237;243m", "⬡"),
    "minimax": ("\033[38;2;255;92;114m", "◈"),
    "claude": ("\033[38;2;217;119;87m", "✳"),
    "codex": ("\033[38;2;116;170;156m", "◎"),
    "gemini": ("\033[38;2;107;165;255m", "✦"),
    "cursor": ("\033[38;2;245;245;245m", "◆"),
    "grok": ("\033[38;2;245;245;245m", "◈"),
}


CACHE_PATH = Path(tempfile.gettempdir()) / f"rex-quota-cache-{os.getuid()}.json"
CODEXBAR_TIMEOUT = 30.0
REFRESH_CACHE_GRACE = 5.0


def find_codexbar() -> str:
    """Return path to the codexbar binary."""
    return shutil.which("codexbar") or "/opt/homebrew/bin/codexbar"


def _read_cache(cache_ttl: float) -> list[dict] | None:
    """Return cached usage data if fresh, else None."""
    if cache_ttl <= 0 or not CACHE_PATH.is_file():
        return None
    try:
        age = time.time() - CACHE_PATH.stat().st_mtime
        if age < 0 or age > cache_ttl:
            return None
        data = json.loads(CACHE_PATH.read_text())
        return data if isinstance(data, list) else None
    except Exception:
        return None


def _write_cache(data: list[dict]) -> None:
    """Atomically write usage data to the shared per-user cache file."""
    try:
        tmp = CACHE_PATH.with_name(f"{CACHE_PATH.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, CACHE_PATH)
    except Exception:
        pass


def _run_bounded(
    argv: list[str], timeout: float, input_text: str | None = None
) -> subprocess.CompletedProcess:
    """Run argv with a hard timeout, killing its whole process group on expiry.

    Killing only the direct child would leave grandchildren (for example `agy`
    spawned by `codexbar`, or `ssh` spawned by `rex`) holding the stdout pipe
    open, so communicate() would keep waiting long past the timeout.
    """
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(input_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.communicate(timeout=1)
        except Exception:
            pass
        raise
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def fetch_usage(cache_ttl: float = 45.0, timeout: float = CODEXBAR_TIMEOUT) -> list[dict]:
    """Return usage data from shared cache if fresh, else run `codexbar usage --json`."""
    cached = _read_cache(cache_ttl)
    if cached is not None:
        return cached
    try:
        proc = _run_bounded([find_codexbar(), "usage", "--json"], timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"codexbar timed out after {timeout:g}s")
    stdout = proc.stdout.strip()
    if not stdout:
        err = proc.stderr.strip() or f"codexbar exited with {proc.returncode}"
        raise RuntimeError(err)
    data = json.loads(stdout)
    if not isinstance(data, list):
        raise RuntimeError("Unexpected JSON format from codexbar")
    if cache_ttl > 0:
        _write_cache(data)
    return data


def format_reset(resets_at: str | None) -> str:
    """Format an ISO-8601 UTC timestamp in local time (HH:MM within 24h, else Mon D)."""
    if not resets_at:
        return ""
    try:
        dt = datetime.fromisoformat(resets_at.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return ""
    now = datetime.now().astimezone()
    if (dt - now).total_seconds() < 86400:
        return dt.strftime("%H:%M")
    return dt.strftime("%b %d").replace(" 0", " ")


def format_subline(pace_info: dict | None, resets_at: str | None) -> str:
    """Format a compact indented line with pace and/or reset time."""
    pace_part = ""
    if isinstance(pace_info, dict):
        delta = pace_info.get("deltaPercent")
        if delta is not None:
            rounded = int(round(abs(delta)))
            if delta <= 0:
                pace_part = f"{GREEN}+{rounded}%{RESET}"
            else:
                color = RED if delta >= 15 else YELLOW
                pace_part = f"{color}-{rounded}%{RESET}"

    reset_str = format_reset(resets_at)
    if pace_part and reset_str:
        return f"  {pace_part} {DIM}· {reset_str}{RESET}"
    if pace_part:
        return f"  {pace_part}"
    if reset_str:
        return f"  {DIM}↻ {reset_str}{RESET}"
    return ""


def compact_label(label: str) -> str:
    """Shorten window labels to fit a narrow sidebar."""
    replacements = {
        "5-hour": "5h",
        "Weekly": "Wk",
        "Monthly": "Mo",
        "Premium": "Prem",
        "Prompts": "5h",
        "Window": "Win",
        "Gemini ": "Gem ",
        "Claude/GPT ": "Cld ",
        "weekly": "wk",
    }
    for old, new in replacements.items():
        label = label.replace(old, new)
    return label


def format_remaining(used_percent: float | int) -> str:
    """Compute bold, color-coded remaining percentage string."""
    rem = max(0, min(100, int(round(100 - float(used_percent)))))
    color = GREEN if rem >= 50 else (YELLOW if rem >= 20 else RED)
    return f"{BOLD}{color}{rem:>3}%{RESET}"


def _write_rgba_png(path: Path, width: int, height: int, rows: list[bytes]) -> None:
    """Write a minimal RGBA PNG file using only stdlib."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw = b"".join(b"\x00" + r for r in rows)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


def _bmp_to_cropped_png(bmp_path: Path, png_path: Path, rgb: tuple[int, int, int]) -> None:
    """Extract alpha from black-on-white BMP, auto-crop, tint, and write RGBA PNG."""
    data = bmp_path.read_bytes()
    offset = struct.unpack_from("<I", data, 10)[0]
    width, height = struct.unpack_from("<ii", data, 18)
    bpp = struct.unpack_from("<H", data, 28)[0]
    top_down = height < 0
    h = abs(height)
    bytes_pp = bpp // 8
    row_stride = ((width * bytes_pp + 3) // 4) * 4

    alphas = [[0] * width for _ in range(h)]
    min_x, min_y, max_x, max_y = width, h, -1, -1

    for y in range(h):
        src_y = y if top_down else (h - 1 - y)
        row_start = offset + src_y * row_stride
        for x in range(width):
            px = row_start + x * bytes_pp
            b, g, r = data[px], data[px + 1], data[px + 2]
            lum = (r + g + b) // 3
            alpha = max(0, min(255, 255 - lum))
            if alpha < 10:
                alpha = 0
            else:
                min_x = min(min_x, x)
                max_x = max(max_x, x)
                min_y = min(min_y, y)
                max_y = max(max_y, y)
            alphas[y][x] = alpha

    if max_x < min_x or max_y < min_y:
        return

    bw = max_x - min_x + 1
    bh = max_y - min_y + 1
    side = max(bw, bh)
    pad = max(2, int(round(side * 0.06)))
    canvas = side + 2 * pad
    off_x = pad + (side - bw) // 2
    off_y = pad + (side - bh) // 2

    tr, tg, tb = rgb
    rows = []
    for cy in range(canvas):
        out_row = bytearray()
        sy = min_y + (cy - off_y)
        for cx in range(canvas):
            sx = min_x + (cx - off_x)
            a = alphas[sy][sx] if (min_y <= sy <= max_y and min_x <= sx <= max_x) else 0
            out_row.extend((tr, tg, tb, a))
        rows.append(bytes(out_row))

    _write_rgba_png(png_path, canvas, canvas, rows)


def _ensure_logo(provider_id: str) -> Path | None:
    """Return path to cached 64x64 PNG logo, auto-generating from CodexBar.app if possible."""
    path = LOGOS_DIR / f"{provider_id}.png"
    if path.is_file():
        return path
    if not CODEXBAR_RESOURCES.is_dir():
        return None

    LOGOS_DIR.mkdir(parents=True, exist_ok=True)
    brand_png = CODEXBAR_RESOURCES / f"Brand-ProviderIcon-{provider_id}.png"
    if brand_png.is_file() and Path("/usr/bin/sips").is_file():
        try:
            shutil.copy2(brand_png, path)
            subprocess.run(
                ["/usr/bin/sips", "-z", "64", "64", str(path)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return path
        except Exception:
            return None

    svg_src = CODEXBAR_RESOURCES / f"ProviderIcon-{provider_id}.svg"
    if (
        svg_src.is_file()
        and Path("/usr/bin/qlmanage").is_file()
        and Path("/usr/bin/sips").is_file()
    ):
        try:
            svg = svg_src.read_text()
            for token in ('"white"', "'white'", "#FFFFFF", "#ffffff", "#fff", "#211E1E", "#211e1e", "currentColor"):
                target = '"#000000"' if token.startswith('"') else ("'#000000'" if token.startswith("'") else "#000000")
                svg = svg.replace(token, target)
            svg = svg.replace('width="1em"', 'width="64"').replace('height="1em"', 'height="64"')

            with tempfile.TemporaryDirectory() as tmp_dir:
                tmp = Path(tmp_dir)
                tmp_svg = tmp / f"{provider_id}.svg"
                tmp_svg.write_text(svg)
                subprocess.run(
                    ["/usr/bin/qlmanage", "-t", "-s", "256", "-o", str(tmp), str(tmp_svg)],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                bmp_path = tmp / f"{provider_id}.bmp"
                subprocess.run(
                    ["/usr/bin/sips", "-s", "format", "bmp", str(tmp / f"{provider_id}.svg.png"), "--out", str(bmp_path)],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                rgb = BRAND_COLORS.get(provider_id, (245, 245, 245))
                _bmp_to_cropped_png(bmp_path, path, rgb)
                if path.is_file():
                    subprocess.run(
                        ["/usr/bin/sips", "-z", "64", "64", str(path)],
                        check=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    return path
        except Exception:
            return None
    return None


@lru_cache(maxsize=None)
def kitty_logo(provider_id: str) -> str:
    """Return a Kitty graphics sequence for a 1-row inline logo, or ''."""
    path = _ensure_logo(provider_id)
    if not path:
        return ""
    encoded = base64.standard_b64encode(path.read_bytes()).decode("ascii")
    chunks = [encoded[i : i + 4096] for i in range(0, len(encoded), 4096)]
    parts = []
    for idx, chunk in enumerate(chunks):
        more = 1 if idx < len(chunks) - 1 else 0
        if idx == 0:
            parts.append(f"\033_Ga=T,f=100,c=2,r=1,q=2,m={more};{chunk}\033\\")
        else:
            parts.append(f"\033_Gm={more};{chunk}\033\\")
    return "".join(parts) + " "


def provider_prefix(provider_id: str, use_logos: bool) -> str:
    """Return inline PNG logo or brand-colored glyph prefix."""
    if use_logos:
        seq = kitty_logo(provider_id)
        if seq:
            return seq
    color, glyph = BRAND_GLYPHS.get(provider_id, ("", "•"))
    return f"{color}{glyph}{RESET} " if color else f"{glyph} "


def _contains_block(node: dict | None, target_id: str) -> bool:
    """Return True if a layout node or its descendants contain target_id."""
    if not isinstance(node, dict):
        return False
    if node.get("block_id") == target_id:
        return True
    split = node.get("split")
    if isinstance(split, dict):
        return _contains_block(split.get("before"), target_id) or _contains_block(split.get("after"), target_id)
    return False


def _first_block_id(node: dict | None) -> str | None:
    """Return the first leaf block_id in a layout node."""
    if not isinstance(node, dict):
        return None
    if node.get("block_id"):
        return node["block_id"]
    split = node.get("split")
    if isinstance(split, dict):
        return _first_block_id(split.get("before")) or _first_block_id(split.get("after"))
    return None


def _find_after_split(node: dict | None, target_id: str) -> tuple[dict | None, str | None]:
    """Find the innermost horizontal split where target_id is in `after`."""
    if not isinstance(node, dict):
        return None, None
    split = node.get("split")
    if not isinstance(split, dict):
        return None, None
    if split.get("direction") == "horizontal" and _contains_block(split.get("after"), target_id):
        deeper_split, deeper_before = _find_after_split(split.get("after"), target_id)
        if deeper_split is not None:
            return deeper_split, deeper_before
        return split, _first_block_id(split.get("before"))
    for side in ("before", "after"):
        s, b = _find_after_split(split.get(side), target_id)
        if s is not None:
            return s, b
    return None, None


def _find_rex() -> str | None:
    """Locate the rex CLI binary."""
    return shutil.which("rex") or next(
        (
            p
            for p in (
                str(Path.home() / "Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"),
                "/opt/homebrew/bin/rex",
            )
            if Path(p).exists()
        ),
        None,
    )


def sync_split_ratio(
    target_ratio: float | None,
    server: str | None = None,
    session_id: str | None = None,
    block_id: str | None = None,
) -> None:
    """Resize this block's horizontal split to target_ratio on startup if needed."""
    if target_ratio is None:
        return
    block_id = block_id or os.environ.get("REX_BLOCK")
    rex_bin = _find_rex()
    if not block_id or not rex_bin:
        return
    base = [rex_bin] + (["-S", server] if server else [])
    inspect_cmd = base + ["session", "inspect"]
    if session_id:
        inspect_cmd.append(session_id)
    inspect_cmd.append("--json")
    try:
        proc = _run_bounded(inspect_cmd, 5)
        if proc.returncode != 0 or not proc.stdout.strip():
            return
        view = json.loads(proc.stdout)
        target_session = session_id or block_id
        for win in view.get("windows") or []:
            for layer in win.get("layers") or []:
                if layer.get("kind") != "tiled":
                    continue
                split, before_id = _find_after_split(layer.get("layout"), block_id)
                if split is None or not before_id:
                    continue
                current = split.get("ratio", 0.5)
                if abs(float(current) - target_ratio) <= 0.02:
                    return
                payload = json.dumps({
                    "direction": "horizontal",
                    "before_block_id": before_id,
                    "after_block_id": block_id,
                    "ratio": target_ratio,
                })
                _run_bounded(
                    base + ["api", "call", "-s", target_session, "session.resize_pane", payload],
                    5,
                )
                return
    except Exception:
        return


def render_entry(entry: dict, use_logos: bool = True) -> list[str]:
    """Render one provider entry into compact lines."""
    if entry.get("error"):
        return []

    provider_id = entry.get("provider", "unknown")
    name = PROVIDER_NAMES.get(provider_id, provider_id.title())
    usage = entry.get("usage") or {}
    pace = entry.get("pace") or {}
    labels = entry.get("rateWindowLabels") or {}

    lines = [f"{provider_prefix(provider_id, use_logos)}{BOLD}{name}{RESET}"]
    extra = usage.get("extraRateWindows") or []
    if extra:
        for item in extra:
            win = item.get("window") or {}
            used = win.get("usedPercent")
            if used is None:
                continue
            label = compact_label(item.get("title", ""))
            lines.append(f" {label:<7} {format_remaining(used)}")
            sub = format_subline(None, win.get("resetsAt"))
            if sub:
                lines.append(sub)
        return lines

    for key in ("primary", "secondary", "tertiary"):
        win = usage.get(key)
        if not win:
            continue
        if (win.get("resetDescription") or "").strip().lower() == "unlimited":
            continue
        used = win.get("usedPercent")
        if used is None:
            continue
        label = compact_label(labels.get(key, key))
        lines.append(f" {label:<7} {format_remaining(used)}")
        sub = format_subline(pace.get(key), win.get("resetsAt"))
        if sub:
            lines.append(sub)
    return lines


def _parse_csv(value: str | None) -> list[str]:
    """Parse a comma-separated list of provider IDs."""
    if not value:
        return []
    return [item.strip().lower() for item in value.split(",") if item.strip()]


def render_all(
    entries: list[dict],
    use_logos: bool = True,
    order: list[str] | None = None,
    hide: set[str] | None = None,
) -> str:
    """Render all non-error, non-hidden providers in configured order."""
    hidden = hide or set()
    filtered = [
        e for e in entries if (e.get("provider") or "").lower() not in hidden
    ]
    if order:
        rank = {pid: idx for idx, pid in enumerate(order)}
        fallback = len(rank)
        filtered = [
            e
            for _, e in sorted(
                enumerate(filtered),
                key=lambda pair: (
                    rank.get((pair[1].get("provider") or "").lower(), fallback),
                    pair[0],
                ),
            )
        ]
    blocks = [render_entry(e, use_logos=use_logos) for e in filtered]
    blocks = [b for b in blocks if b]
    return "\n\n".join("\n".join(b) for b in blocks)


def effective_cache_ttl(cache_ttl: float, first_frame: bool) -> float:
    """Return how old a cached snapshot may be for a frame.

    Startup frames may reuse the shared cache so new tabs paint instantly.
    Periodic refreshes always ask for fresh data; the short grace window only
    deduplicates fetches that several sidebars start at the same moment.
    """
    if cache_ttl <= 0:
        return 0.0
    if first_frame:
        return cache_ttl
    return min(cache_ttl, REFRESH_CACHE_GRACE)


def build_frame(
    use_logos: bool,
    cache_ttl: float = 45.0,
    order: list[str] | None = None,
    hide: set[str] | None = None,
    first_frame: bool = False,
) -> str:
    """Build a full clear+cursor-hide+render frame for watch or push mode."""
    now = datetime.now().strftime("%H:%M")
    ttl = effective_cache_ttl(cache_ttl, first_frame)
    try:
        body = render_all(
            fetch_usage(cache_ttl=ttl),
            use_logos=use_logos,
            order=order,
            hide=hide,
        )
    except Exception as exc:  # noqa: BLE001
        stale = _read_cache(float("inf")) if cache_ttl > 0 else None
        if stale is not None:
            body = render_all(
                stale,
                use_logos=use_logos,
                order=order,
                hide=hide,
            )
            body = f"{body}\n\n{RED}stale: {exc}{RESET}"
        else:
            body = f"{RED}Error: {exc}{RESET}"
    return f"\033_Ga=d,d=A,q=2\033\\\033[2J\033[H\033[?25l{DIM}{now}{RESET}\n{body}"


def next_tick_deadline(deadline: float, interval: float, now: float) -> tuple[float, float]:
    """Advance the fixed-rate schedule and return (deadline, sleep_seconds)."""
    deadline += interval
    if deadline <= now:
        deadline = now
    return deadline, deadline - now


def push_loop(
    server: str,
    session_id: str,
    block_id: str,
    interval: int,
    ratio: float | None,
    use_logos: bool,
    cache_ttl: float,
    order: list[str] | None,
    hide: set[str] | None,
) -> int:
    """Push rendered sidebar frames from local Mac into a remote Rex block."""
    rex_bin = _find_rex()
    if not rex_bin:
        return 1

    time.sleep(0.2)
    cmd = [rex_bin, "-S", server, "-s", session_id, "block", "call", "-b", block_id, "write", "-"]
    loading = json.dumps({"data": f"\033[2J\033[H\033[?25l{DIM}Loading...{RESET}\n"})
    try:
        _run_bounded(cmd, 5, input_text=loading)
    except subprocess.TimeoutExpired:
        pass

    sync_split_ratio(ratio, server=server, session_id=session_id, block_id=block_id)

    failures = 0
    first = True
    deadline = time.monotonic()
    while True:
        payload = json.dumps(
            {
                "data": build_frame(
                    use_logos,
                    cache_ttl=cache_ttl,
                    order=order,
                    hide=hide,
                    first_frame=first,
                )
            }
        )
        first = False
        try:
            proc = _run_bounded(cmd, 10, input_text=payload)
            rc = proc.returncode
            err = proc.stderr.lower()
        except subprocess.TimeoutExpired:
            rc = 1
            err = "timeout"
        if rc != 0:
            if "not_found" in err or "session_not_found" in err:
                return 0
            failures += 1
            if failures >= 3:
                return 1
        else:
            failures = 0
        deadline, delay = next_tick_deadline(deadline, interval, time.monotonic())
        time.sleep(delay)


def main() -> int:
    parser = argparse.ArgumentParser(description="Compact CodexBar quota sidebar")
    parser.add_argument("--watch", action="store_true", help="Refresh periodically")
    parser.add_argument("--push", action="store_true", help="Push frames to a remote Rex block")
    parser.add_argument("--server", default=None, help="Rex remote server label or address")
    parser.add_argument("--session", default=None, help="Rex session ID")
    parser.add_argument("--block", default=None, help="Rex target block ID")
    parser.add_argument(
        "--interval", type=int, default=60, help="Refresh interval in seconds"
    )
    parser.add_argument(
        "--cache-ttl", type=float, default=45.0, help="Shared cache TTL in seconds (0 disables)"
    )
    parser.add_argument(
        "--order", default=None, help="Comma-separated provider IDs to pin first"
    )
    parser.add_argument(
        "--hide", default=None, help="Comma-separated provider IDs to hide"
    )
    parser.add_argument(
        "--ratio", type=float, default=None, help="Target horizontal split ratio on startup"
    )
    parser.add_argument(
        "--no-logos", action="store_true", help="Use colored glyphs instead of Kitty PNG logos"
    )
    args = parser.parse_args()
    use_logos = not args.no_logos
    order = _parse_csv(args.order)
    hide = set(_parse_csv(args.hide))

    if args.push:
        if not args.server or not args.session or not args.block:
            parser.error("--push requires --server, --session, and --block")
        return push_loop(
            args.server,
            args.session,
            args.block,
            args.interval,
            args.ratio,
            use_logos,
            args.cache_ttl,
            order,
            hide,
        )

    if not args.watch:
        print(
            render_all(
                fetch_usage(cache_ttl=args.cache_ttl),
                use_logos=use_logos,
                order=order,
                hide=hide,
            )
        )
        return 0

    sync_split_ratio(args.ratio)
    sys.stdout.write(f"\033[2J\033[H\033[?25l{DIM}Loading...{RESET}\n")
    sys.stdout.flush()

    try:
        first = True
        deadline = time.monotonic()
        while True:
            sys.stdout.write(
                build_frame(
                    use_logos,
                    cache_ttl=args.cache_ttl,
                    order=order,
                    hide=hide,
                    first_frame=first,
                )
            )
            sys.stdout.flush()
            first = False
            deadline, delay = next_tick_deadline(deadline, args.interval, time.monotonic())
            time.sleep(delay)
    finally:
        sys.stdout.write("\033[?25h")
        sys.stdout.flush()


if __name__ == "__main__":
    raise SystemExit(main())
