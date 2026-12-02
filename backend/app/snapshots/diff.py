from dataclasses import dataclass
from io import BytesIO
from typing import Optional, Tuple
from PIL import Image, ImageChops


@dataclass
class VisualDiffResult:
    diff_percentage: float
    changed_pixels: int
    total_pixels: int
    left_size: Tuple[int, int]
    right_size: Tuple[int, int]
    size_changed: bool
    diff_png_bytes: Optional[bytes] = None


def compute_visual_diff(
    left_bytes: bytes,
    right_bytes: bytes,
    generate_image: bool = True,
    channel_threshold: int = 15,
) -> VisualDiffResult:
    """Compare two screenshot byte buffers and optionally render a highlighted diff PNG."""
    left_img = Image.open(BytesIO(left_bytes)).convert("RGB")
    right_img = Image.open(BytesIO(right_bytes)).convert("RGB")

    lw, lh = left_img.size
    rw, rh = right_img.size
    max_w = max(lw, rw)
    max_h = max(lh, rh)

    # Cap extreme canvas dimensions for diff computation to avoid excessive memory usage
    scale = 1.0
    if max_w * max_h > 12_000_000:
        scale = (12_000_000 / float(max_w * max_h)) ** 0.5
        lw = max(1, int(lw * scale))
        lh = max(1, int(lh * scale))
        rw = max(1, int(rw * scale))
        rh = max(1, int(rh * scale))
        left_img = left_img.resize((lw, lh), Image.Resampling.LANCZOS)
        right_img = right_img.resize((rw, rh), Image.Resampling.LANCZOS)
        max_w = max(lw, rw)
        max_h = max(lh, rh)

    if (lw, lh) != (max_w, max_h):
        c_left = Image.new("RGB", (max_w, max_h), (15, 23, 42))
        c_left.paste(left_img, (0, 0))
    else:
        c_left = left_img

    if (rw, rh) != (max_w, max_h):
        c_right = Image.new("RGB", (max_w, max_h), (15, 23, 42))
        c_right.paste(right_img, (0, 0))
    else:
        c_right = right_img

    diff = ImageChops.difference(c_left, c_right)
    r_band, g_band, b_band = diff.split()
    max_delta = ImageChops.lighter(ImageChops.lighter(r_band, g_band), b_band)
    mask = max_delta.point(lambda p: 255 if p > channel_threshold else 0)

    hist = mask.histogram()
    changed_pixels = int(hist[255]) if len(hist) > 255 else 0
    total_pixels = max(1, max_w * max_h)
    diff_pct = round((changed_pixels / total_pixels) * 100.0, 2)

    diff_png_bytes: Optional[bytes] = None
    if generate_image:
        # Dim the new image slightly and paint changed pixels bright rose/magenta
        dimmed = c_right.point(lambda p: int(p * 0.45))
        highlight = Image.new("RGB", (max_w, max_h), (244, 63, 94))
        overlay = Image.composite(highlight, dimmed, mask)
        buf = BytesIO()
        overlay.save(buf, format="PNG", optimize=True)
        diff_png_bytes = buf.getvalue()

    return VisualDiffResult(
        diff_percentage=diff_pct,
        changed_pixels=changed_pixels,
        total_pixels=total_pixels,
        left_size=(left_img.size[0], left_img.size[1]),
        right_size=(right_img.size[0], right_img.size[1]),
        size_changed=(lw != rw or lh != rh),
        diff_png_bytes=diff_png_bytes,
    )
