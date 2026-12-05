"""The chat's look, compose/librechat-brand/: every colour from brand/, and a base image that cannot move."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOOK = ROOT / "compose" / "librechat-brand"


def test_the_stylesheet_writes_no_colour_of_its_own():
    css = (LOOK / "chat.css").read_text()
    literal = re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(\s*[0-9]", css)
    assert not literal, f"every colour in chat.css comes from brand/tokens.css, not {literal.group()!r}"


def test_every_brand_variable_the_stylesheet_reads_is_in_tokens():
    declared = set(re.findall(r"(--brand-[a-z]+):", (ROOT / "brand" / "tokens.css").read_text()))
    read = set(re.findall(r"var\((--brand-[a-z]+)\)", (LOOK / "chat.css").read_text()))
    assert read and read <= declared, f"not in brand/tokens.css: {sorted(read - declared)}"


def test_the_base_image_is_named_by_digest_and_ours_has_a_name_of_its_own():
    froms = re.findall(r"^FROM\s+(\S+)", (LOOK / "Dockerfile").read_text(), flags=re.MULTILINE)
    assert len(froms) == 1 and re.fullmatch(r"ghcr\.io/danny-avila/librechat@sha256:[0-9a-f]{64}", froms[0]), froms
    override = (ROOT / "compose" / "stack.override.yml").read_text()
    assert "image: librechat-brand:local" in override, "a build under the stack's own tag would replace librechat:latest"
