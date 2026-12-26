from pathlib import Path
path = Path(r"E:\Hasib\frame extraction script\webapp\backend\app\main.py")
text = path.read_text(encoding="utf-8")
marker = "    return {\"ok\": True, \"project\": p, \"path\": str(dest), \"name\": dest.name}\n"
assert marker in text
head = text[:text.find(marker)+len(marker)]
print(len(head))
