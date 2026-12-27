"""Render the project mo.svg colors and glyph as an embedded Windows icon."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import sys

target=Path(sys.argv[1])
target.parent.mkdir(parents=True, exist_ok=True)
img=Image.new("RGBA",(512,512))
draw=ImageDraw.Draw(img)
draw.rounded_rectangle((8,8,503,503),radius=120,fill="#a53320")
font=ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",352,index=2)
l,t,r,b=draw.textbbox((0,0),"魔",font=font)
draw.text((256-(r+l)//2,256-(b+t)//2),"魔",font=font,fill="#fff9e8")
img.save(target,sizes=[(n,n) for n in (16,20,24,32,40,48,64,128,256)])
