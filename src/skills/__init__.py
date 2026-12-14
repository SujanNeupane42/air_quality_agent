from pathlib import Path

SKILLS_DIR = Path(__file__).parent

SKILLS = {}
for path in sorted(SKILLS_DIR.glob("*.md")):
    name = path.stem.split("_", 1)[1]            # "01_data_access" -> "data_access"
    SKILLS[name] = path.read_text()

SKILLS_TEXT = "\n".join(f"### skill: {name}\n{text.strip()}\n" for name, text in SKILLS.items())
