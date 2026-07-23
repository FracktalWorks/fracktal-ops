
import sys

def resolve(filepath):
    with open(filepath, "r", encoding="utf-8") as f:
        lines = f.readlines()
    
    conflicts = []
    in_conflict = False
    current_conflict = {}
    
    for i, line in enumerate(lines):
        if line.startswith("<<<<<<< "):
            in_conflict = True
            current_conflict = {"start": i, "head": [], "theirs": []}
            current_section = "head"
        elif line.startswith("======="):
            current_section = "theirs"
        elif line.startswith(">>>>>>> "):
            current_conflict["end"] = i
            conflicts.append(current_conflict)
            in_conflict = False
        elif in_conflict:
            current_conflict[current_section].append(line)
            
    if not conflicts:
        print(f"No conflicts in {filepath}")
        return
        
    print(f"Found {len(conflicts)} conflicts in {filepath}")
    for idx, c in enumerate(conflicts):
        print(f"--- Conflict {idx} ---")
        print("HEAD (ours):")
        print("".join(c["head"]).strip())
        print("THEIRS (main):")
        print("".join(c["theirs"]).strip())
        print("--------------------")

for f in sys.argv[1:]:
    resolve(f)
