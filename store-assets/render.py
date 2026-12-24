"""Draw the store and share pictures with Chrome:  python store-assets/render.py [view ...]"""
import subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
SITE = HERE.parent.parent / "claude-website" / "img"       # only on the author's PC
PICTURES = {"screenshot-1-overview": ("overview", 1280, 800, 1), "screenshot-2-insights": ("insights", 1280, 800, 1),
            "screenshot-3-action": ("action", 1280, 800, 1), "screenshot-4-setup": ("setup", 1280, 800, 1),
            "screenshot-5-alerts": ("alerts", 1280, 800, 1), "promo-small-440x280": ("tile", 440, 280, 1),
            "promo-marquee-1400x560": ("marquee", 1400, 560, 1), "share-1200x630": ("share", 1200, 630, 1),
            SITE / "action.webp": ("scene", 1180, 580, 2), SITE / "share.jpg": ("share", 1200, 630, 1)}

def draw(item):
    name, (view, w, h, scale) = item
    if isinstance(name, Path) and not SITE.is_dir():
        return f"skipped {name.name}, no website folder"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        shot = Path(tmp) / "shot.png"
        subprocess.run([CHROME, "--headless=new", f"--user-data-dir={tmp}/profile", "--hide-scrollbars", f"--force-device-scale-factor={scale}",
                        "--allow-file-access-from-files", f"--window-size={w},{h}", "--virtual-time-budget=3000", f"--screenshot={shot}",
                        f"{(HERE / 'source' / 'images.html').as_uri()}?view={view}&w={w}&h={h}"], check=True, capture_output=True, timeout=50)
        img = Image.open(shot).convert("RGB")       # the store does not accept transparency
        assert img.size == (w * scale, h * scale), (name, img.size)
        if isinstance(name, Path):
            img.save(name, quality=86, method=6) if name.suffix == ".webp" else img.save(name, quality=88, optimize=True)
        else:
            img.save(HERE / f"{name}.png", optimize=True)
        return str(name)

if __name__ == "__main__":
    wanted = [item for item in PICTURES.items() if not sys.argv[1:] or item[1][0] in sys.argv[1:]]
    with ThreadPoolExecutor(5) as pool:
        print(*pool.map(draw, wanted), sep="\n")
