"""An area coming in does not wait for staging arenas made again, and a big ASTC array is copied on several threads (gpu/vk/upload_tune.h).

The rules are run over made-up cases (tests/upload_tune_test.cpp), and upload_astc_gpu is read for what keeps the copy right: a layer
gathered into the scratch is copied before the next layer takes the scratch, and every thread is done before the staging is flushed."""
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    tex = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    at = tex.index("bool upload_astc_gpu(Texture& tex")
    up = tex[at:tex.index("\n}", at)]
    for part in ("if (nthreads > 1 && from != scratch.data()) pieces.push_back(", "else std::memcpy(s.data + k * tail, from, n);"):
        if part not in up:
            raise SystemExit("FAIL: a layer read from the scratch can be overwritten before it is copied: " + part)
    if not up.index("t.join();") < up.index("flush_mapped_range("):
        raise SystemExit("FAIL: the staging is flushed before the copies are done")
    if "upload_tune::arena_goes(" not in tex:
        raise SystemExit("FAIL: texture_frame does not ask which arenas go")
    with tempfile.TemporaryDirectory() as tmp:
        exe = str(Path(tmp) / "t.exe")
        subprocess.run([os.environ.get("CXX", "g++"), "-std=c++20", "-O1", "-Wall", "-Wextra", str(ROOT / "tests/upload_tune_test.cpp"), "-o", exe],
                       check=True)
        subprocess.run([exe], check=True)
    print("PASS: staging kept for the next area, big copies shared out")


if __name__ == "__main__":
    main()
