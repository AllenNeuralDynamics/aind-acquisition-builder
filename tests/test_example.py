"""Example test module."""

import aind_acquisition_builder


def test_version():
    """Test that version is defined."""
    assert aind_acquisition_builder.__version__ is not None
    assert isinstance(aind_acquisition_builder.__version__, str)
