import re
from pathlib import Path

BRAND = Path(__file__).resolve().parent.parent / "brand"
SEAM_6 = {
    "--brand-bg", "--brand-surface", "--brand-text", "--brand-muted", "--brand-border", "--brand-accent",
    "--brand-band", "--brand-good", "--brand-warn", "--brand-bad", "--brand-font", "--brand-radius",
}


def test_tokens_declare_exactly_the_twelve_variables_of_seam_6():
    declared = re.findall(r"^\s*(--brand-[a-z]+):", (BRAND / "tokens.css").read_text(), flags=re.MULTILINE)
    assert sorted(declared) == sorted(SEAM_6), "tokens.css holds the seam's twelve variables, one to a line"


def test_the_font_is_served_from_the_folder_with_its_licence():
    fonts_css = (BRAND / "fonts.css").read_text()
    for url in re.findall(r'url\("([^"]+)"\)', fonts_css):
        assert not url.startswith(("http:", "https:", "//")), "no font from a CDN"
        assert (BRAND / url).is_file(), f"{url} is missing from brand/"
    assert (BRAND / "fonts" / "OFL.txt").is_file()


def test_the_preview_writes_no_colour_of_its_own():
    style = (BRAND / "preview.html").read_text()
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", style), "every colour in the preview comes from tokens.css"
