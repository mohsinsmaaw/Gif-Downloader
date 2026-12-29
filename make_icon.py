"""Generate a crisp multi-size Windows .ico icon for Twitter GIF Downloader."""

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


def create_icon(output_path: Path) -> None:
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded square gradient background (deep slate blue -> Twitter sky blue)
    mask = Image.new("L", (size, size), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle((16, 16, size - 16, size - 16), radius=104, fill=255)

    grad = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    for y in range(size):
        t = y / (size - 1)
        r = int(20 + (29 - 20) * t)
        g = int(120 + (161 - 120) * t)
        b = int(218 + (242 - 218) * t)
        ImageDraw.Draw(grad).line([(0, y), (size, y)], fill=(r, g, b, 255))

    # Subtle glossy diagonal highlight
    highlight = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    hd = ImageDraw.Draw(highlight)
    hd.ellipse((-80, -140, size + 80, size // 2 + 40), fill=(255, 255, 255, 38))
    grad = Image.alpha_composite(grad, highlight)
    img.paste(grad, (0, 0), mask)

    # Soft inner border
    draw.rounded_rectangle(
        (16, 16, size - 16, size - 16),
        radius=104,
        outline=(255, 255, 255, 65),
        width=6,
    )

    # Download arrow (top-center)
    white = (255, 255, 255, 255)
    draw.rounded_rectangle((224, 98, 288, 224), radius=18, fill=white)
    draw.polygon([(164, 198), (348, 198), (256, 294)], fill=white)

    # Pill badge for "GIF"
    draw.rounded_rectangle((96, 326, 416, 434), radius=34, fill=(11, 24, 42, 210))
    draw.rounded_rectangle((96, 326, 416, 434), radius=34, outline=(255, 255, 255, 90), width=4)

    font = None
    for candidate in ("seguisb.ttf", "segoeuib.ttf", "arialbd.ttf", "arial.ttf"):
        try:
            font = ImageFont.truetype(candidate, 74)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()

    text = "GIF"
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (size - tw) / 2 - bbox[0]
    ty = 380 - th / 2 - bbox[1]
    draw.text((tx, ty), text, font=font, fill=white)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(
        output_path,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    # Also save a crisp PNG copy for optional GUI header badge
    png_path = output_path.with_suffix(".png")
    img.resize((128, 128), Image.Resampling.LANCZOS).save(png_path, format="PNG")
    print(f"Created {output_path} and {png_path}")


if __name__ == "__main__":
    create_icon(Path(__file__).parent / "assets" / "icon.ico")
