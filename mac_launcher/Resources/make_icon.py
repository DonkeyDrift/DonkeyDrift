#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 AppIcon-source.png 生成 macOS App 图标。

- 圆形 alpha 遮罩（logo 本身是圆形构图，去掉黑色方形底角）；
- 4x 超采样抗锯齿；输出 AppIcon-1024.png，供 build.sh 的
  sips/iconutil 组装 .icns。

用法： python3 make_icon.py
"""
from PIL import Image, ImageDraw

SIZE = 1024
SS = 4  # supersampling

src = Image.open("AppIcon-source.png").convert("RGB")
img = src.resize((SIZE * SS, SIZE * SS), Image.LANCZOS)

mask = Image.new("L", (SIZE * SS, SIZE * SS), 0)
draw = ImageDraw.Draw(mask)
draw.ellipse((0, 0, SIZE * SS - 1, SIZE * SS - 1), fill=255)
mask = mask.resize((SIZE, SIZE), Image.LANCZOS)
img = img.resize((SIZE, SIZE), Image.LANCZOS)

out = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
out.paste(img, (0, 0), mask)
out.save("AppIcon-1024.png")
print("wrote AppIcon-1024.png")
