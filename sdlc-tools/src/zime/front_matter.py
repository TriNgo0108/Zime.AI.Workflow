"""Markdown documents that start with YAML metadata between two '---' lines."""

from typing import NamedTuple

import yaml

from zime.errors import ZimeError

DELIMITER = "---"


class FrontMatterDocument(NamedTuple):
    metadata: dict
    body: str


def split_front_matter(text: str, document_name: str) -> FrontMatterDocument:
    """Separate the metadata from the body. `document_name` is used in refusals."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != DELIMITER:
        raise ZimeError(f"{document_name} must start with YAML front matter between two '---' lines")

    closing_line = next((index for index, line in enumerate(lines[1:], 1) if line.strip() == DELIMITER), None)
    if closing_line is None:
        raise ZimeError(f"{document_name} front matter is not closed with a '---' line")

    try:
        metadata = yaml.safe_load("\n".join(lines[1:closing_line]))
    except yaml.YAMLError as error:
        raise ZimeError(f"{document_name} front matter is not valid YAML: {error}") from error
    if not isinstance(metadata, dict):
        raise ZimeError(f"{document_name} front matter must be a mapping")
    return FrontMatterDocument(metadata, "\n".join(lines[closing_line + 1 :]))
