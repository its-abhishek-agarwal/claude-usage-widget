"""Draw the store and share pictures with Chrome:  python store-assets/render.py"""
import subprocess, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PICTURES = {"screenshot-1-overview": ("overview", 1280, 800), "screenshot-2-insights": ("insights", 1280, 800),
            "screenshot-3-pill": ("pill", 1280, 800), "screenshot-4-setup": ("setup", 1280, 800),
            "promo-small-440x280": ("tile", 440, 280), "promo-marquee-1400x560": ("marquee", 1400, 560),
            "share-1200x630": ("share", 1200, 630)}

def draw(item):
    name, (view, w, h) = item
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        shot = Path(tmp) / "shot.png"
        subprocess.run([CHROME, "--headless=new", f"--user-data-dir={tmp}/profile", "--hide-scrollbars", "--force-device-scale-factor=1",
                        "--allow-file-access-from-files", f"--window-size={w},{h}", "--virtual-time-budget=3000", f"--screenshot={shot}",
                        f"{(HERE / 'source' / 'images.html').as_uri()}?view={view}"], check=True, capture_output=True, timeout=50)
        img = Image.open(shot).convert("RGB")       # the store does not accept transparency
        assert img.size == (w, h), (name, img.size)
        img.save(HERE / f"{name}.png", optimize=True)
        return name

if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool:
        print(*pool.map(draw, PICTURES.items()), sep="\n")
