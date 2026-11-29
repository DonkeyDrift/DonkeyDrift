import numpy as np

from donkeycar.parts.datastore import TubWriter as LegacyTubWriter
from donkeycar.parts.tub_v2 import Tub
from scripts.convert_to_tub_v2 import convert_to_tub_v2


def test_convert_legacy_tub_preserves_metadata_and_records(tmp_path):
    legacy_path = tmp_path / "legacy"
    output_path = tmp_path / "converted"
    legacy = LegacyTubWriter(
        str(legacy_path),
        inputs=["user/angle", "cam/image_array"],
        types=["float", "image_array"],
        user_meta=["session:test-session"],
    )
    legacy.run(0.25, np.zeros((2, 2, 3), dtype=np.uint8))

    convert_to_tub_v2(str(legacy_path), str(output_path))

    converted = Tub(str(output_path), read_only=True)
    try:
        assert converted.manifest.metadata["session"] == "test-session"
        assert len(converted) == 1
    finally:
        converted.close()
