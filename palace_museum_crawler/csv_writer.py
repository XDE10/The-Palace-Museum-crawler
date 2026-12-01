import csv
import io
from pathlib import Path

from .artifact_types import class_mapping
from .errors import IncompleteCrawlError


_FORMULA_PREFIXES = ('=', '+', '-', '@')


def _sanitize_csv_cell(value):
    """Keep spreadsheet formula syntax inert while preserving ordinary CSV data."""
    if isinstance(value, str) and value.lstrip().startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def append_artifact(output_folder, artifact, max_output_bytes=None):
    for class_name, class_type in class_mapping.items():
        if isinstance(artifact, class_type):
            attributes = list(class_type().info)
            output_path = Path(output_folder) / f'{class_name}.csv'
            output_path.parent.mkdir(parents=True, exist_ok=True)
            write_header = not output_path.exists() or output_path.stat().st_size == 0

            pending_output = io.StringIO(newline='')
            writer = csv.writer(pending_output)
            if write_header:
                writer.writerow(attributes)
            writer.writerow([
                _sanitize_csv_cell(artifact.info.get(attribute, ''))
                for attribute in attributes
            ])
            pending_text = pending_output.getvalue()

            existing_size = output_path.stat().st_size if output_path.exists() else 0
            projected_size = existing_size + len(pending_text.encode('utf-8'))
            if max_output_bytes is not None and projected_size > max_output_bytes:
                raise IncompleteCrawlError(
                    'Incomplete crawl: output byte limit of '
                    f'{max_output_bytes} would be exceeded by {output_path}'
                )

            with output_path.open('a', newline='', encoding='utf-8') as csvfile:
                csvfile.write(pending_text)
            return output_path

    raise ValueError(f'Unsupported artifact type: {type(artifact).__name__}')


def create_csv_files(output_folder, artifact_instances):
    for artifact in artifact_instances:
        append_artifact(output_folder, artifact)
