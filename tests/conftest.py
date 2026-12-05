from pathlib import Path

import pytest

from lendlens.synth import generate


@pytest.fixture(scope="session")
def samples(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("samples")
    generate(out, scans=False)
    return out
