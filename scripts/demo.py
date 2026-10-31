"""Run the real Linux engine with synthetic input; never opens an audio device."""
import argparse
import asyncio
from pathlib import Path
import tempfile
from aiohttp import web
from studio.config import Config
from studio.web import create_app


async def run(args):
    drive = Path(args.drive).absolute()
    drive.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="xr18-demo-") as runtime:
        cfg = Config(drive=drive, require_mount=False, socket=str(Path(runtime)/"engine.sock"),
                     routing_backup=Path(runtime)/"routing-backup.json",
                     engine=str(Path(args.engine).absolute()), host="127.0.0.1", port=args.port)
        process = await asyncio.create_subprocess_exec(cfg.engine,"--socket",cfg.socket,"--simulate")
        runner = None
        try:
            for _ in range(100):
                if Path(cfg.socket).exists():
                    break
                if process.returncode is not None:
                    raise RuntimeError("Simulated engine failed")
                await asyncio.sleep(.05)
            runner = web.AppRunner(create_app(cfg))
            await runner.setup()
            await web.TCPSite(runner,cfg.host,cfg.port).start()
            print(f"SIMULATED AUDIO: http://localhost:{cfg.port} · drive: {drive}", flush=True)
            await asyncio.Event().wait()
        finally:
            if runner:
                await runner.cleanup()
            if process.returncode is None:
                process.terminate()
                await process.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--drive", default=str(Path(tempfile.gettempdir()) / "xr18-demo-drive"))
    parser.add_argument("--engine", default="build/xr18-engine")
    parser.add_argument("--port", type=int, default=8080)
    try:
        asyncio.run(run(parser.parse_args()))
    except KeyboardInterrupt:
        pass

