"""Independent numeric and file contracts; no Torch/dataset or simulator needed."""
import tempfile
from pathlib import Path
import unittest

from Part4_Verification.model.course_integer import direct_conv2d, relu_tensor, pack_lanes, unpack_lanes, read_hex_words, write_hex_words


class CourseIntegerTests(unittest.TestCase):
    def test_padding_edges(self):
        a=[[[1,1],[1,1]]]
        w=[[[[1,1,1],[1,1,1],[1,1,1]]]]
        self.assertEqual(direct_conv2d(a,w,padding=1), [[[4,4],[4,4]]])

    def test_zero_points_use_real_zero_padding(self):
        self.assertEqual(direct_conv2d([[[8]]], [[[[5]]]], padding=1,
            activation_zero_point=5,weight_zero_point=2), [[[0,0,0],[0,9,0],[0,0,0]]])

    def test_dilation_and_negative_relu(self):
        a=[[[1,2,3],[4,5,6],[7,8,9]]]
        w=[[[[-1,-1],[-1,-1]]]]
        result=direct_conv2d(a,w,dilation=2)
        self.assertEqual(result,[[[-20]]])
        self.assertEqual(relu_tensor(result),[[[0]]])

    def test_wide_integer_accumulation(self):
        self.assertEqual(direct_conv2d([[[1<<40]]],[[[[1<<20]]]]),[[[1<<60]]])

    def test_packing_signed_and_unsigned_interpretation(self):
        word=pack_lanes([7,8,15,0,1,2,3,4],4)
        self.assertEqual(word,0x43210f87)
        self.assertEqual(unpack_lanes(word,4,signed=False),[7,8,15,0,1,2,3,4])
        self.assertEqual(unpack_lanes(word,4,signed=True),[7,-8,-1,0,1,2,3,4])
        self.assertEqual(unpack_lanes(pack_lanes([-1,-2147483648,2147483647,0,0,0,0,0],32),32,signed=True)[:3],[-1,-2147483648,2147483647])

    def test_strict_files(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/"input.txt"
            write_hex_words(p,[0,0xffffffff],32)
            self.assertEqual(read_hex_words(p,word_bits=32,count=2),[0,0xffffffff])
            for bad in ["00000000\n", "00000000 00000000\n", "0000000x\n00000000\n",
                        "0000000z\n00000000\n", "000000000\n00000000\n", "00000000\n00000000\n00000000\n"]:
                p.write_text(bad,encoding="ascii")
                with self.assertRaises(ValueError): read_hex_words(p,word_bits=32,count=2)
            with self.assertRaises(ValueError): read_hex_words(Path(temp)/"missing.txt",word_bits=32,count=2)


if __name__ == "__main__":
    unittest.main()
