#!/usr/bin/env python3
"""Convert the LaTeX book to Markdown pages for the Zensical website.

Creates one folder per chapter, with an index page (the chapter text before
its first section plus links to its sections), and one Markdown page per
section. Writes the navigation, in book order, into zensical.toml, so that
a reader can read the whole book by going to the next page.

Requires pandoc. To show the TikZ figures, also requires pdflatex
(with TikZ, tkz-graph and standalone) and pdftocairo (from poppler-utils):
without these, a TikZ figure is replaced by a link to the PDF.

Usage, from the repository root:

    python3 scripts/convert_tex_to_markdown.py
"""

import os
import re
import hashlib
import shutil
import subprocess
import sys
import tempfile

repository_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tex_folder = os.path.join(repository_root, "boost_graph_cookbook_1")
main_tex_filename = os.path.join(tex_folder, "boost_graph_cookbook_1.tex")
bibliography_filename = os.path.join(tex_folder, "boost_graph_cookbook_1.bib")
book_folder = os.path.join(repository_root, "docs", "book")
images_folder = os.path.join(book_folder, "images")
zensical_toml_filename = os.path.join(repository_root, "zensical.toml")
pdf_url = (
    "https://github.com/richelbilderbeek/boost_graph_cookbook_1"
    "/blob/main/boost_graph_cookbook_1.pdf"
)
# The LaTeX preamble needed to compile the TikZ figures of the book on their own
tikz_preamble = r"""\documentclass[border=4pt]{standalone}
\usepackage[utf8]{inputenc}
\usepackage[T1]{fontenc}
\usepackage{amsfonts}
\usepackage{bm}
\usepackage{tikz}
\usepackage{tkz-graph}
\usetikzlibrary{arrows,automata}
\begin{document}
"""
nav_start_marker = "# Start of book navigation, created by scripts/convert_tex_to_markdown.py"
nav_end_marker = "# End of book navigation"


def find_matching_brace(text, open_brace_index):
    """Get the index of the '}' matching the '{' at open_brace_index."""
    depth = 0
    for index in range(open_brace_index, len(text)):
        character = text[index]
        if character == "\\":
            continue
        if character == "{" and (index == 0 or text[index - 1] != "\\"):
            depth += 1
        elif character == "}" and text[index - 1] != "\\":
            depth -= 1
            if depth == 0:
                return index
    raise ValueError("No matching brace found")


def find_matching_bracket(text, open_bracket_index):
    """Get the index of the ']' matching the '[' at open_bracket_index."""
    depth = 0
    for index in range(open_bracket_index, len(text)):
        if text[index] == "[":
            depth += 1
        elif text[index] == "]":
            depth -= 1
            if depth == 0:
                return index
    raise ValueError("No matching bracket found")


def remove_comments(text):
    """Remove LaTeX comments, keeping escaped percentage signs."""
    lines = []
    for line in text.split("\n"):
        line = re.sub(r"(?<!\\)%.*$", "", line)
        lines.append(line)
    return "\n".join(lines)


def remove_command_with_argument(text, command_name):
    """Remove all '\\command_name{...}', e.g. index entries."""
    pattern = "\\" + command_name + "{"
    while True:
        start_index = text.find(pattern)
        if start_index == -1:
            return text
        end_index = find_matching_brace(text, start_index + len(pattern) - 1)
        text = text[:start_index] + text[end_index + 1:]


def get_included_chapter_filenames():
    """Get the chapter filenames in the order of the book."""
    main_text = remove_comments(open(main_tex_filename, encoding="utf-8").read())
    names = re.findall(r"\\include\{([^}]+)\}", main_text)
    return [os.path.join(tex_folder, name + ".tex") for name in names]


def get_command_arguments(text, command_name):
    """Get (start_index, end_index, argument) for each '\\command_name{...}'."""
    results = []
    for match in re.finditer(r"\\" + command_name + r"\*?\s*\{", text):
        open_brace_index = match.end() - 1
        close_brace_index = find_matching_brace(text, open_brace_index)
        argument = text[open_brace_index + 1:close_brace_index]
        results.append((match.start(), close_brace_index + 1, argument))
    return results


def latex_title_to_plain_text(title):
    """Convert a LaTeX title to plain text, e.g. for links and filenames."""
    title = title.replace("$\\triangle$", "\u25b3")
    title = re.sub(r"\\verb(.)(.*?)\1", r"\2", title)
    title = re.sub(r"\\[a-zA-Z]+\{([^}]*)\}", r"\1", title)
    title = title.replace("\\_", "_").replace("\\&", "&").replace("\\#", "#")
    title = title.replace("$", "").replace("{", "").replace("}", "")
    return " ".join(title.split())


def title_to_slug(title):
    """Convert a title to something usable in a filename."""
    slug = title.replace("\u25b3", "").lower()
    slug = re.sub(r"[^a-z0-9]+", "_", slug).strip("_")
    return slug[:60].rstrip("_")


def split_chapter(chapter_filename, chapter_number):
    """Split a chapter in its introduction and its sections."""
    text = remove_comments(open(chapter_filename, encoding="utf-8").read())
    chapters = get_command_arguments(text, "chapter")
    assert len(chapters) == 1, chapter_filename
    _, chapter_end_index, chapter_title = chapters[0]
    text = text[chapter_end_index:]
    sections = get_command_arguments(text, "section")
    chapter_plain_title = latex_title_to_plain_text(chapter_title)
    chapter_folder_name = f"{chapter_number:02d}_{title_to_slug(chapter_plain_title)}"
    chapter = {
        "title": chapter_plain_title,
        "folder_name": chapter_folder_name,
        "introduction": text[:sections[0][0]] if sections else text,
        "sections": [],
    }
    for section_index, (start_index, end_index, section_title) in enumerate(sections):
        if section_index + 1 < len(sections):
            next_start_index = sections[section_index + 1][0]
        else:
            next_start_index = len(text)
        section_plain_title = latex_title_to_plain_text(section_title)
        section_number = section_index + 1
        chapter["sections"].append({
            "title": section_plain_title,
            "filename": f"{section_number:02d}_{title_to_slug(section_plain_title)}.md",
            "content": text[end_index:next_start_index],
        })
    return chapter


def get_caption_near_label(text, label_start_index):
    """Get the caption of the figure or table a label belongs to, if any."""
    environment_start = max(
        text.rfind("\\begin{figure", 0, label_start_index),
        text.rfind("\\begin{table", 0, label_start_index),
        text.rfind("\\begin{sidewaysfigure", 0, label_start_index),
    )
    if environment_start == -1:
        return None
    captions = get_command_arguments(text[environment_start:label_start_index + 1], "caption")
    if not captions:
        return None
    return latex_title_to_plain_text(captions[-1][2])


def collect_labels(chapters):
    """Map each LaTeX label to the page it is on and a text to link with."""
    labels = {}
    for chapter in chapters:
        chapter_page = f"{chapter['folder_name']}/index.md"
        pages = [(chapter_page, chapter["title"], chapter["introduction"])]
        for section in chapter["sections"]:
            section_page = f"{chapter['folder_name']}/{section['filename']}"
            pages.append((section_page, section["title"], section["content"]))
        for page, page_title, text in pages:
            for match in re.finditer(r"\\label\{([^}]+)\}", text):
                caption = get_caption_near_label(text, match.start())
                labels[match.group(1)] = (page, caption or page_title)
            for start_index, end_index, _ in get_lstinputlistings(text):
                options = text[start_index:end_index]
                label_match = re.search(r"label\s*=\s*([^,\]\s]+)", options)
                if label_match:
                    labels[label_match.group(1)] = (
                        page, get_listing_caption(options) or page_title
                    )
    return labels


def get_lstinputlistings(text):
    """Get (start_index, end_index, filename) for each '\\lstinputlisting'."""
    results = []
    for match in re.finditer(r"\\lstinputlisting\s*", text):
        index = match.end()
        if index < len(text) and text[index] == "[":
            index = find_matching_bracket(text, index) + 1
        while text[index].isspace():
            index += 1
        close_brace_index = find_matching_brace(text, index)
        results.append((match.start(), close_brace_index + 1,
                        text[index + 1:close_brace_index].strip()))
    return results


def get_listing_caption(options):
    """Get the caption from the options of a '\\lstinputlisting'."""
    caption_match = re.search(r"caption\s*=\s*(\{[^}]*\}|[^,\]]+)", options)
    if not caption_match:
        return None
    return latex_title_to_plain_text(caption_match.group(1).strip().strip("{}"))


def can_create_tikz_images():
    """Are the programs present to convert TikZ figures to images?"""
    return shutil.which("pdflatex") is not None and shutil.which("pdftocairo") is not None


def create_tikz_image(tikz_code):
    """Compile a TikZ figure to an SVG image in the images folder.

    Returns the image filename, or None if this failed.
    """
    code_hash = hashlib.sha1(tikz_code.encode("utf-8")).hexdigest()[:12]
    image_filename = f"tikz_figure_{code_hash}.svg"
    image_path = os.path.join(images_folder, image_filename)
    if os.path.exists(image_path):
        return image_filename
    with tempfile.TemporaryDirectory() as temporary_folder:
        tex_filename = os.path.join(temporary_folder, "figure.tex")
        with open(tex_filename, "w", encoding="utf-8") as file:
            file.write(tikz_preamble + tikz_code + "\n\\end{document}\n")
        result = subprocess.run(
            ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "figure.tex"],
            cwd=temporary_folder, capture_output=True, text=True,
        )
        if result.returncode != 0:
            print(f"Warning: cannot compile TikZ figure:\n{tikz_code}\n{result.stdout[-2000:]}",
                  file=sys.stderr)
            return None
        subprocess.run(
            ["pdftocairo", "-svg", os.path.join(temporary_folder, "figure.pdf"), image_path],
            check=True,
        )
    return image_filename


def relative_link(from_page, to_page):
    """Get a relative link from one Markdown page to another."""
    return os.path.relpath(to_page, os.path.dirname(from_page)).replace(os.sep, "/")


def convert_latex_to_markdown(latex, page, labels):
    """Convert a part of the book from LaTeX to Markdown."""
    code_listings = []

    def replace_listing(start_index, end_index, filename):
        options = latex[start_index:end_index]
        listing_filename = os.path.join(tex_folder, filename)
        code = open(listing_filename, encoding="utf-8").read().rstrip("\n")
        caption = get_listing_caption(options)
        code_listings.append((caption, code))
        return f"\n\nCODELISTINGPLACEHOLDER{len(code_listings) - 1}\n\n"

    for start_index, end_index, filename in reversed(get_lstinputlistings(latex)):
        latex = latex[:start_index] + replace_listing(start_index, end_index, filename) + latex[end_index:]

    # Figures drawn in TikZ are compiled to SVG images, as the PDF has them
    def replace_tikz(match):
        image_filename = create_tikz_image(match.group(0)) if can_create_tikz_images() else None
        if image_filename is None:
            return "\\emph{This figure is only shown in the \\href{" + pdf_url + "}{PDF}.}"
        return "\\includegraphics{BOOKIMAGE:" + image_filename + "}"

    latex = re.sub(
        r"\\begin\{tikzpicture\}.*?\\end\{tikzpicture\}",
        replace_tikz,
        latex,
        flags=re.DOTALL,
    )

    # Copy images and point to the copies
    def replace_image(match):
        image_filename = match.group(2)
        if image_filename.startswith("BOOKIMAGE:"):
            # Already in the images folder, e.g. a compiled TikZ figure
            image_filename = image_filename[len("BOOKIMAGE:"):]
        else:
            shutil.copy(os.path.join(tex_folder, image_filename), images_folder)
        image_path = relative_link(page, "images/" + os.path.basename(image_filename))
        return "\\includegraphics{" + image_path + "}"

    latex = re.sub(r"\\includegraphics\s*(\[[^\]]*\])?\s*\{([^}]+)\}", replace_image, latex)

    # References become links to the page the label is on
    def replace_reference(match):
        label = match.group(1)
        if label not in labels:
            print(f"Warning: unknown label '{label}' on page '{page}'", file=sys.stderr)
            return "?"
        target_page, link_text = labels[label]
        link_text = link_text.replace("&", "\\&").replace("#", "\\#").replace("_", "\\_")
        return "\\href{" + relative_link(page, target_page) + "}{" + link_text + "}"

    latex = re.sub(r"\\(?:ref|autoref|pageref)\{([^}]+)\}", replace_reference, latex)

    latex = remove_command_with_argument(latex, "index")
    # Removing index entries can leave a space before a comma or full stop
    latex = re.sub(r"[ \t]+([,.])(?=\s)", r"\1", latex)
    latex = remove_command_with_argument(latex, "label")
    latex = latex.replace("$\\triangle$", "\u25b3")

    result = subprocess.run(
        [
            "pandoc",
            "--from", "latex",
            "--to", "gfm+tex_math_dollars",
            "--wrap", "none",
            "--citeproc",
            "--bibliography", bibliography_filename,
            "--metadata", "reference-section-title=References",
        ],
        input=latex,
        capture_output=True,
        text=True,
        check=True,
    )
    markdown = result.stdout

    for listing_index, (caption, code) in enumerate(code_listings):
        title = f' title="{caption}"' if caption else ""
        code_block = f"```cpp{title}\n{code}\n```"
        markdown = markdown.replace(f"CODELISTINGPLACEHOLDER{listing_index}", code_block)
    return markdown.strip() + "\n"


def write_page(page, title, markdown):
    """Write a Markdown page in the book folder."""
    filename = os.path.join(book_folder, page)
    os.makedirs(os.path.dirname(filename), exist_ok=True)
    with open(filename, "w", encoding="utf-8") as file:
        file.write("<!-- Created by scripts/convert_tex_to_markdown.py, do not edit -->\n\n")
        file.write(f"# {title}\n\n{markdown}")


def toml_string(text):
    """Quote a string for TOML."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_navigation(chapters):
    """Write the navigation of the book into zensical.toml."""
    lines = ["  " + nav_start_marker]
    for chapter in chapters:
        lines.append(f"  {{ {toml_string(chapter['title'])} = [")
        lines.append(f'    "book/{chapter["folder_name"]}/index.md",')
        for section in chapter["sections"]:
            path = f"book/{chapter['folder_name']}/{section['filename']}"
            lines.append(f"    {{ {toml_string(section['title'])} = \"{path}\" }},")
        lines.append("  ] },")
    lines.append("  " + nav_end_marker)
    navigation = "\n".join(lines)

    text = open(zensical_toml_filename, encoding="utf-8").read()
    pattern = re.compile(
        r"  " + re.escape(nav_start_marker) + r".*?  " + re.escape(nav_end_marker),
        flags=re.DOTALL,
    )
    if not pattern.search(text):
        raise ValueError(
            "zensical.toml needs these two lines in its 'nav':\n"
            f"  {nav_start_marker}\n  {nav_end_marker}"
        )
    text = pattern.sub(lambda _: navigation, text)
    with open(zensical_toml_filename, "w", encoding="utf-8") as file:
        file.write(text)


def main():
    if shutil.which("pandoc") is None:
        sys.exit("Error: pandoc is needed, see https://pandoc.org/installing.html")
    if not can_create_tikz_images():
        print("Warning: pdflatex or pdftocairo not found: TikZ figures will link to the PDF",
              file=sys.stderr)
    shutil.rmtree(book_folder, ignore_errors=True)
    os.makedirs(images_folder)

    chapters = [
        split_chapter(filename, chapter_number)
        for chapter_number, filename in enumerate(get_included_chapter_filenames(), start=1)
    ]
    labels = collect_labels(chapters)

    for chapter in chapters:
        chapter_page = f"{chapter['folder_name']}/index.md"
        markdown = convert_latex_to_markdown(chapter["introduction"], chapter_page, labels)
        if chapter["sections"]:
            markdown += "\n## Sections\n\n"
            for section in chapter["sections"]:
                markdown += f"- [{section['title']}]({section['filename']})\n"
        write_page(chapter_page, chapter["title"], markdown)
        for section in chapter["sections"]:
            section_page = f"{chapter['folder_name']}/{section['filename']}"
            markdown = convert_latex_to_markdown(section["content"], section_page, labels)
            write_page(section_page, section["title"], markdown)
        print(f"Converted chapter '{chapter['title']}' ({len(chapter['sections'])} sections)")

    write_navigation(chapters)


if __name__ == "__main__":
    main()
