"""Convert the project EER drawing primitives to standalone, editable TikZ."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import build_eer

HEADER = r"""% University Research Laboratory & Equipment Management System
% Kıraç Polatkan, 230303054. Compile with pdfLaTeX.
% Each page is an independent TikZ drawing. Coordinates use a top-left origin.
% Edit directly or regenerate from docs/eer/export_tex.py after model changes.
\RequirePackage{fix-cm}
\documentclass{article}
\usepackage[utf8]{inputenc}
\usepackage[T1]{fontenc}
\usepackage{helvet}
\usepackage[a3paper,landscape,margin=6mm]{geometry}
\usepackage{tikz}
\pagestyle{empty}
\setlength{\parindent}{0pt}
\newcommand{\eerfont}[1]{\sffamily\fontsize{#1pt}{#1pt}\selectfont}
"""
UNIT = 0.72


def num(value):
    return f"{float(value):.3f}".rstrip("0").rstrip(".")


def pt(value):
    return num(float(value) * UNIT)


def point(x, y):
    return f"({num(x)},{num(y)})"


def color(value):
    code = value.lstrip("#")
    return "eer" + (code if len(code) == 6 else "".join(c * 2 for c in code))


def element(node):
    a = node.attrib
    kind = node.tag.split("}")[-1]
    if kind == "text":
        anchor = {"start": "base west", "end": "base east", "middle": "base"}[a.get("text-anchor", "start")]
        style = r"\eerfont{" + pt(a["font-size"]) + "}"
        if a.get("font-weight") == "bold":
            style += r"\bfseries"
        if a.get("font-style") == "italic":
            style += r"\itshape"
        text = node.text.replace("&", r"\&").replace("_", r"\_").replace("→", r"$\rightarrow$")
        text = text.replace("·", r"\textperiodcentered{}").replace("|", r"\textbar{}")
        text = re.sub(r" {2,}", lambda m: r"\ " * len(m[0]), text)
        return (rf"\node[anchor={anchor},text={color(a['fill'])},font={{{style}}}] "
                rf"at {point(a['x'],a['y'])} {{{text}}};")

    if a.get("width") == "100%":
        return ""
    options = []
    if "stroke" in a:
        options.extend(["draw=" + color(a["stroke"]), "line width=" + pt(a.get("stroke-width", 1)) + "pt"])
    if a.get("fill", "none") != "none":
        options.append("fill=" + color(a["fill"]))
    if "fill-opacity" in a:
        options.append("fill opacity=" + a["fill-opacity"])
    if "stroke-dasharray" in a:
        on, off = a["stroke-dasharray"].split()
        options.append(f"dash pattern=on {pt(on)}pt off {pt(off)}pt")

    if kind == "rect":
        if "rx" in a:
            options.append("rounded corners=" + pt(a["rx"]) + "pt")
        path = point(a["x"], a["y"]) + " rectangle ++" + point(a["width"], a["height"])
    elif kind == "line":
        path = point(a["x1"], a["y1"]) + " -- " + point(a["x2"], a["y2"])
    elif kind in ("circle", "ellipse"):
        rx, ry = (a["r"], a["r"]) if kind == "circle" else (a["rx"], a["ry"])
        path = point(a["cx"], a["cy"]) + f" ellipse [x radius={pt(rx)}pt,y radius={pt(ry)}pt]"
    elif kind in ("polygon", "path"):
        spec = a.get("points", a.get("d"))
        points = [point(*pair) for pair in re.findall(r"(-?[\d.]+),(-?[\d.]+)", spec)]
        if "C" in spec:
            path = "{} .. controls {} and {} .. {}".format(*points)
        else:
            path = " -- ".join(points) + (" -- cycle" if kind == "polygon" else "")
    else:
        raise ValueError(kind)
    return r"\path[" + ",".join(options) + "] " + path + ";"


def main():
    build_eer.build()
    pages = [ET.fromstring(page.svg()) for page in build_eer.PAGES]
    colors = {color(v) for pg in pages for node in pg for v in node.attrib.values() if v.startswith("#")}
    lines = [HEADER]
    for c in sorted(colors):
        lines.append(rf"\definecolor{{{c}}}{{HTML}}{{{c[3:].upper()}}}")
    lines.append(r"\begin{document}")
    for i, pg in enumerate(pages):
        if i:
            lines.append(r"\newpage")
        lines.append(f"\n% Page {i+1}: {build_eer.PAGES[i].title}")
        lines.append(r"\noindent\makebox[\linewidth][c]{%")
        lines.append(rf"\begin{{tikzpicture}}[x={UNIT}pt,y=-{UNIT}pt,inner sep=0pt,outer sep=0pt]")
        lines.append(r"\useasboundingbox (0,0) rectangle (1600,1100);")
        lines.extend(element(node) for node in pg)
        lines.append(r"\end{tikzpicture}}\par")
    lines.append(r"\end{document}")
    target = Path(__file__).resolve().parents[1] / "230303054_POLATKAN_EER_v2.tex"
    target.write_text("\n".join(lines) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
