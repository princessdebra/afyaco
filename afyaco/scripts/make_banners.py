"""Turn the supplied member photos into page banners.

The banner's photo slot (.banner.photo .art in styles.css) is a fixed 220px
tall, roughly 2.0-2.8 wide, with object-fit: cover and a left-to-right mask
that is fully transparent at 0%, half at 14% and only fully opaque from 32%.
So whatever lands in the left third of the image is faded into the teal
gradient - the subject has to sit to the RIGHT of that or their face
dissolves. Each entry below is cropped with that in mind; `flip` mirrors a
photo whose subject is on the wrong side.
"""
import os
from PIL import Image, ImageOps

SRC = r"..\Afyaco Member Images"  
DST = r"src\assets\banners"

TARGET_RATIO = 2.4
OUT_WIDTH = 1680

# page banner -> (source file, horizontal anchor, vertical anchor, flip)
PLAN = {
    "dashboard":     ("9 Optimistic Hiker Over Mountain Valleys.png",      "right",  "top",    False),
    "my-health":     ("2 Wellness On Track at Sunrise.png",                "center", "top",    False),
    "appointments":  ("4 Cosy modern living room with woman on phone.png", "left",   "center", False),
    "consultations": ("5 Friendly Telehealth Consultation.png",            "right",  "center", False),
    "prescriptions": ("6 Amoxicillin Pharmacy Still Life.png",             "right",  "center", False),
    "lab-tests":     ("7 Focused Research in a Modern Laboratory.png",     "center", "center", False),
    "dependants":    ("10 Joyful Family Moments in a Cosy Living Room.png", "right", "center", False),
    "claims":        ("8 Smiling Woman Relaxing with Smartphone.png",      "right",  "center", True),
    "find-care":     ("3 Smiling Nurse in a Modern Clinic.png",            "right",  "top",    False),
}


def offset(span: int, keep: int, anchor: str) -> int:
    if keep >= span:
        return 0
    if anchor in ("left", "top"):
        return 0
    if anchor in ("right", "bottom"):
        return span - keep
    return (span - keep) // 2


for name, (src_file, h_anchor, v_anchor, flip) in PLAN.items():
    img = Image.open(os.path.join(SRC, src_file)).convert("RGB")
    if flip:
        img = ImageOps.mirror(img)
    w, h = img.size

    if w / h > TARGET_RATIO:          # too wide - trim the sides
        keep_w, keep_h = int(round(h * TARGET_RATIO)), h
    else:                              # too tall - trim top/bottom
        keep_w, keep_h = w, int(round(w / TARGET_RATIO))

    x = offset(w, keep_w, h_anchor)
    y = offset(h, keep_h, v_anchor)
    img = img.crop((x, y, x + keep_w, y + keep_h))
    img = img.resize((OUT_WIDTH, int(round(OUT_WIDTH * keep_h / keep_w))), Image.LANCZOS)

    out = os.path.join(DST, f"{name}.jpg")
    img.save(out, "JPEG", quality=84, optimize=True, progressive=True)
    print(f"{name:14s} {img.size[0]}x{img.size[1]}  {os.path.getsize(out)//1024:4d} KB  <- {src_file}")
