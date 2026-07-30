import re

log = """[2026-07-29 06:38:36.770] [error] Trying to retrieve setting with no value given: roofing_layer_count"""
match = re.search(r"Trying to retrieve setting with no value given: (\w+)", log)
print(match.group(1))
