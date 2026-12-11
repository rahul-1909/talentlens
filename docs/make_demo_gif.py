"""Turn the showcase frames (docs/images/demo/*.png) into docs/images/demo.gif.

Needs ffmpeg on PATH. Each frame is held for the time below, scaled to 960 px wide, with a
palette generated from the frames so text stays sharp.
"""

import shutil
import subprocess
import sys
from pathlib import Path

HOLD = {
    "login": 1.5,
    "new-job": 2.0,
    "requirements": 3.0,
    "upload": 2.0,
    "ranking": 4.0,
    "candidate": 4.0,
    "flagged": 3.5,
    "shortlisted": 3.0,
    "audit": 3.0,
}
DIR = Path(__file__).parent / "images"


def main() -> None:
    frames = sorted((DIR / "demo").glob("*.png"))
    ffmpeg = shutil.which("ffmpeg")
    if not frames or not ffmpeg:
        sys.exit("need frames in docs/images/demo and ffmpeg on PATH")
    concat = DIR / "demo" / "frames.txt"
    lines = []
    for f in frames:
        lines += [f"file '{f.name}'", f"duration {HOLD.get(f.stem.split('-', 1)[1], 2.0)}"]
    lines.append(f"file '{frames[-1].name}'")  # ffmpeg ignores the last duration otherwise
    concat.write_text("\n".join(lines) + "\n", encoding="utf-8")
    graph = (
        "scale=960:-1:flags=lanczos,split[a][b];"
        "[a]palettegen=max_colors=128:stats_mode=full[p];[b][p]paletteuse=dither=none"
    )
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat),
            "-vf",
            graph,
            "-r",
            "10",
            str(DIR / "demo.gif"),
        ],
        check=True,
    )
    concat.unlink()
    print(f"{DIR / 'demo.gif'}: {(DIR / 'demo.gif').stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
