import shutil
import tempfile
import unittest

from donkeycar.parts.tub_v2 import Tub
from donkeycar.pipeline.types import TubRecord, Collator
from donkeycar.config import Config


class TestTub(unittest.TestCase):
    _path = None
    delete_indexes = [3, 8]

    @classmethod
    def setUpClass(cls) -> None:
        cls._path = tempfile.mkdtemp()
        inputs = ['input']
        types = ['int']
        cls.tub = Tub(cls._path, inputs, types)

    def test_basic_tub_operations(self):
        entries = list(self.tub)
        self.assertEqual(len(entries), 0)
        write_count = 14

        records = [{'input': i} for i in range(write_count)]
        for record in records:
            self.tub.write_record(record)

        for index in self.delete_indexes:
            self.tub.delete_records(index)

        count = 0
        for record in self.tub:
            print(f'Record {record}')
            count += 1

        self.assertEqual(count, (write_count - len(self.delete_indexes)))
        self.assertEqual(len(self.tub),
                         (write_count - len(self.delete_indexes)))

    def test_sequence(self):
        cfg = Config()
        records = [TubRecord(cfg, self.tub.base_path, underlying) for
                   underlying in self.tub]
        for seq_len in (2, 3, 4, 5):
            seq = Collator(seq_len, records)
            for l in seq:
                print(l)
                assert len(l) == seq_len, 'Sequence has wrong length'
                assert not any((r.underlying['_index'] == del_idx for del_idx in
                                self.delete_indexes for r in l)), \
                    'Deleted index found'
                it1 = iter(l)
                it2 = iter(l)
                next(it2)
                assert all((Collator.is_continuous(rec_1, rec_2)
                            for rec_1, rec_2 in zip(it1, it2))), \
                    'Non continuous records found'

    def test_delete_all_records_len(self):
        """Deleting all records should make len(tub) return 0, not raise
        TypeError: 'len()' should return >= 0."""
        path = tempfile.mkdtemp()
        try:
            tub = Tub(path, ['input'], ['int'])
            for i in range(5):
                tub.write_record({'input': i})
            tub.delete_records(list(range(5)))
            self.assertEqual(len(tub), 0)
            tub.close()
        finally:
            shutil.rmtree(path)

    def test_delete_last_n_records(self):
        start_len = len(self.tub)
        self.tub.delete_last_n_records(2)
        self.assertEqual(start_len - 2, len(self.tub),
                         "error in deleting 2 last records")
        self.tub.delete_last_n_records(3)
        self.assertEqual(start_len - 5, len(self.tub),
                         "error in deleting 3 last records")

    def test_gray16_png_write(self):
        """16 位灰度图必须真正落盘为 PNG（修复前 ext= 参数名不符直接 TypeError）。"""
        import os

        import numpy as np
        from PIL import Image

        path = tempfile.mkdtemp()
        try:
            tub = Tub(path, ['img'], ['gray16_array'])
            img = np.arange(24, dtype=np.uint16).reshape((4, 6))
            tub.write_record({'img': img})
            records = list(tub)
            assert len(records) == 1
            name = records[0]['img']
            image_path = os.path.join(tub.images_base_path, name)
            assert os.path.exists(image_path)
            with Image.open(image_path) as saved:
                assert saved.size == (6, 4)
                assert np.asarray(saved).dtype == np.uint16
            tub.close()
        finally:
            shutil.rmtree(path)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._path)


if __name__ == '__main__':
    unittest.main()
