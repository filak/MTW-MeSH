from collections import defaultdict
from treelib import Tree

tree = Tree()
tree.create_node("ROOT", "ROOT")

# Input paths
paths_raw = [
    "Phenomena and Processes | Physiological Phenomena | Diet, Food, and Nutrition | Beverages | Alcoholic Beverages | Beer",
    "Phenomena and Processes | Physiological Phenomena | Diet, Food, and Nutrition | Beverages | Fermented Beverages | Beer",
    "Phenomena and Processes | Physiological Phenomena | Diet, Food, and Nutrition | Fermented Foods | Fermented Beverages | Beer",
    "Technology, Industry, Agriculture | Food and Beverages | Beverages | Alcoholic Beverages | Beer",
    "Technology, Industry, Agriculture | Food and Beverages | Beverages | Fermented Beverages | Beer",
    "Technology, Industry, Agriculture | Food and Beverages | Fermented Foods | Fermented Beverages | Beer",
    # Extra example to show multiple leaves under same parent
    # "Technology, Industry, Agriculture | Food and Beverages | Beverages | Alcoholic Beverages | Wine"
]

# Split into lists of labels
paths = [[p.strip() for p in row.split("|")] for row in paths_raw]


# --- Build tree ---
def add_path(tree, path):
    parent_id = "ROOT"
    for label in path:
        node_id = f"{parent_id}/{label}"
        if not tree.contains(node_id):
            tree.create_node(label, node_id, parent=parent_id)
        parent_id = node_id


for path in paths:
    add_path(tree, path)

# Optional: show raw tree
tree.show()


# --- Tree helpers ---
def get_children(tree, node_id):
    return [c.identifier for c in tree.children(node_id)]


def is_leaf(tree, node_id):
    return len(tree.children(node_id)) == 0


def node_label(tree, node_id):
    return tree.get_node(node_id).tag


# Leaf collection
def collect_leaves(tree, node_id):
    if is_leaf(tree, node_id):
        return {node_label(tree, node_id)}
    leaves = set()
    for child in get_children(tree, node_id):
        leaves |= collect_leaves(tree, child)
    return leaves


# Child structure signature for grouping
def child_label_signature(tree, node_id):
    return tuple(sorted(node_label(tree, c) for c in get_children(tree, node_id)))


# Group siblings by leaf and structure signature
def group_children(tree, node_id):
    groups = defaultdict(list)
    for child in get_children(tree, node_id):
        key = (
            tuple(sorted(collect_leaves(tree, child))),
            child_label_signature(tree, child),
        )
        groups[key].append(child)
    return groups


# --- Formatter with alphabetical sorting & compressed single-child chains ---
def format_grouped_subtree(tree, node_id, indent=0):
    lines = []
    prefix = "    " * indent

    groups = group_children(tree, node_id)

    for _, nodes in groups.items():
        # Sort nodes alphabetically
        nodes = sorted(nodes, key=lambda n: node_label(tree, n))

        labels = [node_label(tree, n) for n in nodes]
        merged_label = " | ".join(labels)

        sample_node = nodes[0]
        children = get_children(tree, sample_node)

        if children and is_leaf(tree, children[0]):
            # Leaf nodes: merge leaf labels alphabetically
            leaf_labels = sorted(node_label(tree, c) for c in children)
            lines.append(f"{prefix}> {merged_label} > {', '.join(leaf_labels)}")
        else:
            lines.append(f"{prefix}> {merged_label}")
            for n in nodes:
                # Compress single-child chains recursively
                lines.extend(format_grouped_subtree(tree, n, indent + 1))

    return lines


# --- Main display with header compression ---
def tree_to_grouped_display(tree):
    root_children = sorted(
        get_children(tree, "ROOT"), key=lambda n: node_label(tree, n)
    )
    output = []

    for root_node in root_children:
        # Compress linear chains into header line
        path_labels = []
        current = root_node
        while True:
            path_labels.append(node_label(tree, current))
            children = get_children(tree, current)
            if len(children) != 1 or is_leaf(tree, children[0]):
                break
            current = children[0]

        header = " > ".join(path_labels)
        output.append(header)

        output.extend(format_grouped_subtree(tree, current, indent=1))

    return "\n".join(output)


# --- Print final grouped navigation ---
print(tree_to_grouped_display(tree))


def format_grouped_subtree_html_no_leaves(tree, node_id):
    html = []

    groups = group_children(tree, node_id)

    for _, nodes in groups.items():
        # Sort alphabetically
        nodes = sorted(nodes, key=lambda n: node_label(tree, n))
        labels = [node_label(tree, n) for n in nodes]
        merged_label = " | ".join(labels)

        sample_node = nodes[0]
        children = get_children(tree, sample_node)

        # Only recurse if children exist
        # Skip leaves entirely
        children = [c for c in children if not is_leaf(tree, c)]
        if children:
            html.append(f"<li>{merged_label}")
            html.append("<ul>")
            for n in nodes:
                html.extend(format_grouped_subtree_html_no_leaves(tree, n))
            html.append("</ul>")
            html.append("</li>")
        else:
            # Node has no non-leaf children → skip
            continue

    return html


def tree_to_grouped_html_no_leaves(tree):
    html = ["<ul>"]
    root_children = sorted(
        get_children(tree, "ROOT"), key=lambda n: node_label(tree, n)
    )

    for root_node in root_children:
        # Compress single-child chains into header
        path_labels = []
        current = root_node
        while True:
            path_labels.append(node_label(tree, current))
            children = get_children(tree, current)
            # Stop if 0 or >1 children or next child is a leaf
            if len(children) != 1 or is_leaf(tree, children[0]):
                break
            current = children[0]

        header = " > ".join(path_labels)
        html.append(f"<li>{header}")
        html.append("<ul>")
        html.extend(format_grouped_subtree_html_no_leaves(tree, current))
        html.append("</ul>")
        html.append("</li>")

    html.append("</ul>")
    return "\n".join(html)


# html_output = tree_to_grouped_html_no_leaves(tree)
# print(html_output)
