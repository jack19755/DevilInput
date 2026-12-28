# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline fixtures for testing native component fallback with real files."""
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from lexicon import Decoder, Dictionary


ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def isolated_decoder(resource, *, damaged=False):
    """Omit or truncate one component without touching the original assets."""
    with TemporaryDirectory() as folder:
        path = Path(folder)
        if not (ROOT / resource).is_file():
            raise AssertionError(f'The test source is already missing {resource}')
        for asset in ROOT.iterdir():
            if (asset.name != resource and asset.is_file()
                    and asset.suffix in {'.bin', '.nn', '.so', '.json', '.txt', '.sqlite'}):
                (path / asset.name).symlink_to(asset)
        if damaged:
            (path / resource).write_bytes(b'truncated')
        with closing(Dictionary(root=path)) as model, closing(Decoder(model)) as decoder:
            yield model, decoder
