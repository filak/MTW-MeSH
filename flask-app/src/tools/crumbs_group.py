from collections import defaultdict
import json

# Input paths
paths = [
    "Phenomena and Processes | Physiological Phenomena | Diet, Food, and Nutrition | Beverages | Alcoholic Beverages | Beer",
    "Phenomena and Processes | Physiological Phenomena | Diet, Food, and Nutrition | Beverages | Fermented Beverages | Beer",
    "Phenomena and Processes | Physiological Phenomena | Diet, Food, and Nutrition | Fermented Foods | Fermented Beverages | Beer",
    "Technology, Industry, Agriculture | Food and Beverages | Beverages | Alcoholic Beverages | Beer",
    "Technology, Industry, Agriculture | Food and Beverages | Beverages | Fermented Beverages | Beer",
    "Technology, Industry, Agriculture | Food and Beverages | Fermented Foods | Fermented Beverages | Beer",
    # Extra example to show multiple leaves under same parent
    "Technology, Industry, Agriculture | Food and Beverages | Beverages | Alcoholic Beverages | Wine",
]


# Helper: nested defaultdict
def tree():
    return defaultdict(tree)


root = tree()

# Build hierarchy
for path in paths:
    parts = [p.strip() for p in path.split("|")]
    node = root

    # Traverse all parts except the last two
    for part in parts[:-2]:
        node = node[part]

    parent_key = parts[-2]
    leaf_value = parts[-1]

    # If parent doesn't exist, create as list
    if parent_key not in node:
        node[parent_key] = []

    # Append leaf if not already there
    if leaf_value not in node[parent_key]:
        node[parent_key].append(leaf_value)


# Convert nested defaultdict to normal dict recursively
def dictify(d):
    if isinstance(d, defaultdict):
        return {k: dictify(v) for k, v in d.items()}
    return d


hierarchy = dictify(root)

# Print nicely
print(json.dumps(hierarchy, indent=2))


def dict_to_final_compact(d, html=False):
    lines = []

    def recurse(node, path_prefix=">", html=False):
        line_break = "\n"
        if html:
            path_prefix = "&gt;"
            line_break = "<br>\n"

        # Separate dict children and leaf lists
        dict_children = {k: v for k, v in node.items() if isinstance(v, dict)}
        leaf_children = {k: v for k, v in node.items() if isinstance(v, list)}

        # First, if we have leaves under this level without further dicts
        leaf_lines = []
        for leaf_key, leaf_values in leaf_children.items():
            leaf_lines.append(f"{leaf_key} {path_prefix} {', '.join(leaf_values)}")

        # For dict children, recurse and merge if needed
        dict_lines = []
        for k, v in dict_children.items():
            sublines = recurse(v, html=html)
            for line in sublines:
                dict_lines.append(f"{k} {path_prefix} {line}")

        # Combine leaf lines and dict lines at this level
        combined_lines = leaf_lines + dict_lines

        if combined_lines:
            result_line = line_break.join(combined_lines)
            return [result_line]
        else:
            return []

    # Top-level iteration
    for top_key, top_val in d.items():
        child_lines = recurse(top_val, html=html)
        if child_lines:
            lines.append(f"--{top_key} > {child_lines[0]}")
        else:
            lines.append(f"---{top_key}")

    return lines


# Usage
final_lines = dict_to_final_compact(hierarchy, html=True)
print("\n".join(final_lines))
