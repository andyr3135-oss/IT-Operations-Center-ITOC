"""Start ITOC on loopback and print a one-time entry address."""
from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"


def node() -> list[str] | None:
    """A node + npm pair: PATH first, then the one bundled with Data Studio."""
    n = shutil.which("node")
    if n and shutil.which("npm"):
        return [shutil.which("npm")]
    tools = Path.home() / "data-studio/.tools"
    if (tools / "node/bin/node").exists():
        return [str(tools / "node/bin/node"), str(tools / "npm/bin/npm-cli.js")]
    return None


def stale() -> bool:
    out = WEB / "dist/index.html"
    if not out.exists():
        return True
    built = out.stat().st_mtime
    srcs = [*WEB.glob("src/**/*"), *WEB.glob("public/*"), WEB / "index.html", WEB / "package.json"]
    return any(f.is_file() and f.stat().st_mtime > built for f in srcs)


def build() -> None:
    if not stale():
        return
    npm = node()
    if not npm:
        if (WEB / "dist/index.html").exists():
            print("node가 없어 저장소의 빌드 결과(web/dist)를 그대로 씁니다.")
            return
        sys.exit("화면을 빌드하려면 Node.js가 필요합니다.")
    env = {**os.environ, "PATH": f"{Path(npm[0]).parent}:{os.environ.get('PATH', '')}"}
    if not (WEB / "node_modules").exists():
        subprocess.run([*npm, "ci", "--no-audit", "--no-fund", "--ignore-scripts"], cwd=WEB, env=env, check=True)
    subprocess.run([*npm, "run", "build"], cwd=WEB, env=env, check=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="ITOC IT 지원 센터")
    ap.add_argument("--port", type=int, default=int(os.environ.get("ITOC_PORT", 8800)))
    ap.add_argument("--data", help="데이터 디렉터리 (기본 ~/.local/state/itoc)")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--example", action="store_true", help="레벨·배지가 채워진 예시 데이터로 실행 (실제 데이터와 별도 폴더)")
    a = ap.parse_args()
    if a.example and a.data:
        ap.error("--example은 자기 폴더를 쓰므로 --data와 함께 쓸 수 없습니다.")
    if os.geteuid() == 0:
        sys.exit("ITOC는 일반 계정으로 실행합니다.")
    if not a.no_build:
        build()
    import uvicorn

    from itoc.api.app import create_app, data_dir

    token = secrets.token_urlsafe(24)
    data = data_dir().parent / "itoc-example" if a.example else Path(a.data) if a.data else data_dir()
    app = create_app(data, token=token)
    if a.example:
        from itoc.core.seed import showcase
        showcase(app.state.desk)
    print(f"\nITOC 실행 중 · 데이터 {data}")
    print(f"입장 주소: http://127.0.0.1:{a.port}/enter/{token}")
    print("이 주소는 이번 실행에만 쓰입니다. 종료: Ctrl+C\n", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
